"""Runtime：状态机、预算、检查点恢复、并发领取、取消（第 05、18、20、38、44、46、72 课）。"""

import json
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

from opsagent.config import Limits
from opsagent.domain import BudgetExceeded, LeaseLost, TransientError, ValidationError
from opsagent.model.client import ModelError
from opsagent.model.mock import MockModel
from opsagent.runtime.budget import Budget, LoopGuard, execute_with_retry
from opsagent.runtime.context import fit_evidence, recent_history
from opsagent.runtime.parsing import parse_object
from opsagent.runtime.state import TRANSITIONS, Event, InvalidTransition, State, next_state
from opsagent.store.tasks import LEASE_SECONDS, Conflict
from tests.helpers import AgentTestCase


class StateMachineTest(unittest.TestCase):
    def test_terminal_states_have_no_exit(self):
        for state in ("APPROVED", "REJECTED", "HANDED_OFF", "DENIED", "FAILED", "CANCELLED"):
            for event in Event:
                self.assertNotIn((State(state), event), TRANSITIONS)

    def test_cannot_skip_review(self):
        for state in (State.QUEUED, State.COLLECTING, State.DRAFTING, State.NEEDS_INFO):
            with self.assertRaises(InvalidTransition):
                next_state(state, Event.APPROVE)


class BudgetTest(unittest.TestCase):
    def test_limits(self):
        budget = Budget(Limits(max_tokens=10, max_tool_calls=1))
        self.assertTrue(budget.reserve_tool_call())
        self.assertFalse(budget.reserve_tool_call())
        budget.add_model_usage(10, Decimal("0"))
        with self.assertRaisesRegex(BudgetExceeded, "TOKEN_LIMIT"):
            budget.check()

    def test_shared_budget_is_thread_safe(self):
        budget = Budget(Limits(max_tool_calls=50))
        with ThreadPoolExecutor(16) as pool:
            granted = list(pool.map(lambda _: budget.reserve_tool_call(), range(200)))
        self.assertEqual(sum(granted), 50)

    def test_retry_only_when_safe(self):
        calls = []

        def fail():
            calls.append(1)
            raise TransientError

        for safe, expected in ((False, 1), (True, 3)):
            calls.clear()
            with self.assertRaises(TransientError):
                execute_with_retry(fail, Budget(Limits()), base_delay=0, retry_safe=safe)
            self.assertEqual(len(calls), expected)

    def test_loop_guard(self):
        guard = LoopGuard()
        for signature in ("a", "a", "b", "a", "a"):
            guard.observe(signature)
        with self.assertRaisesRegex(BudgetExceeded, "LOOP_DETECTED"):
            guard.observe("a")


class ParsingAndContextTest(unittest.TestCase):
    def test_strict_json(self):
        self.assertEqual(parse_object('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(parse_object('<think>先查 {"x": 1}</think>\n\n{"a": 1}'), {"a": 1})
        self.assertEqual(parse_object('<think>想</think>\n```json\n{"a": 1}\n```'), {"a": 1})
        for text in ('{"a": 1, "a": 2}', '{"a": NaN}', "[]", "好的 {}", '{"a": 1} 完毕',
                     "x" * 20_001, "[" * 15_000,
                     '<think>没结束 {"a": 1}', '{"a": 1}<think>后面</think>',
                     '<think>一</think><think>二</think>{"a": 1}', '<think>想</think>好的 {"a": 1}'):
            with self.subTest(text[:20]), self.assertRaises(ValidationError):
                parse_object(text)

    def test_context_keeps_anomalies_first(self):
        base = {"service": "s", "origin": "o", "observed_at": "t", "stale": False}
        items = [{**base, "id": f"K{i}", "source": "runbook", "signal": "reference",
                  "text": "手册" * 50} for i in range(5)]
        items.append({**base, "id": "M1", "source": "metrics", "signal": "abnormal",
                      "text": "异常"})
        view, omitted = fit_evidence(items, budget=200)
        self.assertIn("M1", [e["id"] for e in view])
        self.assertEqual(len(view) + omitted, 6)

    def test_sliding_window(self):
        messages = [{"role": "user", "content": str(i)} for i in range(20)]
        self.assertEqual([m["content"] for m in recent_history(messages, 2)],
                         ["16", "17", "18", "19"])


class EngineTest(AgentTestCase):
    def test_happy_path(self):
        detail = self.finish()
        self.assertEqual(detail["state"], "PENDING_REVIEW")
        self.assertEqual([h["event"] for h in detail["history"]],
                         ["START", "EVIDENCE_READY", "REPORT_VALIDATED"])
        self.assertTrue(detail["report"]["claims"])
        self.assertGreater(len(detail["steps"]), 1)

    def test_observation_changes_path(self):
        """上一步的观察会改变下一步：只有依赖异常时才去查下游。"""
        order = self.finish(service="order-service", key="k-order")
        report = self.finish(service="report-service", key="k-report")
        self.assertIn("order-db", {e["service"] for e in order["evidence"]})
        self.assertEqual(report["state"], "NEEDS_INFO")

    def test_supplement_then_hand_off(self):
        detail = self.finish(service="report-service")
        for expected in ("NEEDS_INFO", "HANDED_OFF"):
            self.agent.send_message(self.engineer, detail["id"], "今天上午开始的")
            self.agent.run_once()
            self.assertEqual(
                self.agent.detail(self.engineer, detail["id"])["state"], expected)

    def test_partial_failure_is_disclosed(self):
        agent = self.make_agent(faults={"logs": -1})
        report = self.finish(agent)["report"]
        self.assertIn("暂时不可用", report["gaps"][0])
        self.assertNotIn("high", [h["confidence"] for h in report["hypotheses"]])

    def test_invalid_output_is_bounded(self):
        detail = self.finish(self.make_agent(behaviour="invalid_json_always"))
        self.assertEqual((detail["state"], detail["reason"]), ("FAILED", "DECISION_INVALID"))

    def test_cost_limit_stops_task(self):
        agent = self.make_agent(limits=Limits(max_cost=Decimal("0.000001")))
        detail = self.finish(agent)
        self.assertEqual((detail["state"], detail["reason"]), ("FAILED", "COST_LIMIT"))

    def test_model_error_is_mapped(self):
        class Broken:
            model = "broken"

            def generate(self, messages, timeout):
                raise ModelError("AUTHENTICATION")

        detail = self.finish(self.make_agent(client=Broken()))
        self.assertEqual(detail["reason"], "MODEL_AUTHENTICATION")

    def test_permission_revoked_while_queued(self):
        task = self.submit()
        with self.agent.db.tx() as conn:
            conn.execute("UPDATE users SET services = '[]' WHERE user_id = 'u-a1'")
        self.agent.run_once()
        self.assertEqual(self.agent.store.get("a", task["id"])["state"], "DENIED")


class DurabilityTest(AgentTestCase):
    def test_resume_from_checkpoint_after_crash(self):
        class CrashOnce(MockModel):
            crashed = False
            rounds = 0

            def generate(self, messages, timeout):
                if json.loads(messages[-1].content)["mode"] == "investigate":
                    self.rounds += 1
                    if self.rounds == 2 and not self.crashed:
                        self.crashed = True
                        raise RuntimeError("worker killed")
                return super().generate(messages, timeout)

        agent = self.make_agent(client=CrashOnce())
        task = self.submit(agent)
        with self.assertRaises(RuntimeError):
            agent.run_once()
        saved = agent.store.get("a", task["id"])["checkpoint"]
        self.assertEqual(saved["round"], 1)
        self.assertIsNone(agent.run_once())  # 租约未到期，不会被重复领取

        with agent.db.tx() as conn:
            conn.execute("UPDATE tasks SET lease_until = 0")
        agent.run_once()
        detail = agent.detail(self.engineer, task["id"])
        self.assertEqual(detail["state"], "PENDING_REVIEW")
        queries = [e for e in agent.audit.list("a") if e["action"] == "tool.get_service_metrics"]
        self.assertEqual(len(queries), 1)  # 已完成的步骤没有重做

    def test_recovery_attempts_are_bounded(self):
        task = self.submit()
        for _ in range(3):
            self.assertIsNotNone(self.agent.store.claim())
            with self.agent.db.tx() as conn:
                conn.execute("UPDATE tasks SET state = 'COLLECTING', lease_until = 0")
        self.assertIsNone(self.agent.store.claim())
        self.assertEqual(self.agent.store.get("a", task["id"])["reason"], "RECOVERY_LIMIT")

    def test_one_task_is_claimed_once(self):
        for i in range(10):
            self.submit(key=f"request-{i}")
        with ThreadPoolExecutor(8) as pool:
            claimed = [t for t in pool.map(lambda _: self.agent.store.claim(), range(20)) if t]
        self.assertEqual(len({t["id"] for t in claimed}), 10)
        self.assertEqual(len(claimed), 10)

    def test_stale_worker_cannot_write(self):
        self.submit()
        old = self.agent.store.claim()
        with self.agent.db.tx() as conn:
            conn.execute("UPDATE tasks SET lease_until = ?", (time.time() - LEASE_SECONDS,))
        self.assertIsNotNone(self.agent.store.claim())
        with self.assertRaises(LeaseLost):
            self.agent.store.save_checkpoint(old, {})
        with self.assertRaises(LeaseLost):
            self.agent.store.advance(old, Event.START)

    def test_cancel_stops_running_worker(self):
        case = self

        class CancelDuringRun(MockModel):
            def generate(self, messages, timeout):
                tasks = agent.list_tasks(case.engineer)
                if tasks[0]["state"] == "COLLECTING":
                    agent.cancel(case.engineer, tasks[0]["id"])
                return super().generate(messages, timeout)

        agent = self.make_agent(client=CancelDuringRun())
        detail = self.finish(agent)
        self.assertEqual(detail["state"], "CANCELLED")
        self.assertIsNone(detail["report"])

    def test_idempotent_submit(self):
        self.assertEqual(self.submit()["id"], self.submit()["id"])
        with self.assertRaises(Conflict):
            self.submit(description="另一个完全不同的问题")


if __name__ == "__main__":
    unittest.main()
