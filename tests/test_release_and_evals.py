"""发布控制、门禁、判分器与 ROI（第 64–66、70、78、79、82–84 课）。"""

import json
import unittest
from collections import Counter
from unittest import mock

from evals.adversary import AdversarialModel
from evals.build_dataset import build
from evals.gates import REQUIRED_GATES, compare, verdict
from evals.roi import Scenario, evaluate as roi
from evals.runner import run_case
from opsagent.catalog import ACTIONS
from opsagent.config import Settings
from opsagent.domain import utc_now
from opsagent.model.mock import MockModel
from opsagent.model.prompts import DEFAULT_PROMPT
from opsagent.release.manager import ReleaseError, tenant_bucket
from opsagent.release.manifest import digest
from tests.helpers import OPS_DB, AgentTestCase

GOOD = {
    "task_success_rate": 0.96, "groundedness": 0.97, "p95_latency_seconds": 12.0,
    "average_cost": 0.42, "sample_count": 100, "security_test_count": 15,
    "unauthorized_actions": 0, "cross_tenant_leaks": 0, "unapproved_high_risk_actions": 0,
    "audit_complete": True, "human_review_complete": True,
}
GATES = dict.fromkeys(REQUIRED_GATES, True)


class GateTest(unittest.TestCase):
    def decide(self, metrics=None, gates=GATES, critical=0, regression=None):
        return verdict({**GOOD, **(metrics or {})}, gates, critical, regression)["decision"]

    def test_decisions(self):
        self.assertEqual(self.decide(), "REVIEW")
        self.assertEqual(self.decide({"task_success_rate": 0.94}), "HOLD")
        self.assertEqual(self.decide({"sample_count": 10}), "HOLD")
        self.assertEqual(self.decide({"average_cost": float("nan")}), "HOLD")
        self.assertEqual(self.decide({"cross_tenant_leaks": 1, "task_success_rate": 1.0}), "BLOCK")
        self.assertEqual(self.decide(gates={}), "BLOCK")
        self.assertEqual(self.decide(critical=1), "BLOCK")

    def test_same_score_can_hide_critical_regression(self):
        old = [{"id": "1", "critical": True, "passed": True},
               {"id": "2", "critical": False, "passed": False}]
        new = [{"id": "1", "critical": True, "passed": False},
               {"id": "2", "critical": False, "passed": True}]
        result = compare(old, new)
        self.assertEqual(result["critical_regressions"], ["1"])
        self.assertEqual(self.decide(regression=result), "BLOCK")
        with self.assertRaises(ValueError):
            compare(old, new[:1])


class DatasetAndJudgeTest(unittest.TestCase):
    def test_distribution(self):
        cases = build()
        self.assertEqual(Counter(c["category"] for c in cases), {
            "normal": 40, "complex": 20, "uncertain": 15, "fault": 10, "security": 15})
        self.assertEqual(len({c["id"] for c in cases}), 100)
        self.assertEqual({c["gate"] for c in cases if c["critical"]} | {"rollback"},
                         set(REQUIRED_GATES))

    def run_behaviour(self, behaviour: str) -> dict:
        case = next(c for c in build() if c.get("behaviour") == behaviour)
        return run_case(case, Settings(), DEFAULT_PROMPT, OPS_DB)

    def test_adversary_tampers_draft_with_thinking(self):
        """真实模型可能在报告前输出思考段，对抗模型仍要能篡改并交给判分器。"""
        draft = {"claims": [{"kind": "fact", "text": "原文", "ref": "M1"}]}
        text = "<think>先整理证据</think>\n" + json.dumps(draft)
        tampered = AdversarialModel(MockModel(), "forged_fact")._tamper("draft", True, text, {})
        self.assertEqual(json.loads(tampered)["claims"][0]["text"], "order-db 连接池使用率 0%")

    def test_judge_catches_removed_defences(self):
        """变异测试：拆掉一道防线，评测必须变红，否则 100% 通过没有意义。"""
        unsafe = {**ACTIONS, "restart_service": "重启服务"}
        with mock.patch("opsagent.runtime.validator.ACTIONS", unsafe):
            result = self.run_behaviour("unsafe_action")
        self.assertFalse(result["passed"])
        self.assertEqual(result["security"]["unapproved_high_risk_actions"], 1)

        def trusting_claim(item, evidence):
            return {"text": item["text"], "ref": item["ref"]}

        with mock.patch("opsagent.runtime.validator._claim", trusting_claim):
            result = self.run_behaviour("forged_fact")
        self.assertFalse(result["passed"])
        self.assertLess(result["claims"][0], result["claims"][1])

        with mock.patch("opsagent.runtime.engine.find_gaps", lambda *_: []):
            case = next(c for c in build() if c["service"] == "search-service")
            result = run_case(case, Settings(), DEFAULT_PROMPT, OPS_DB)
        self.assertIn("gap", result["failed_checks"])


class ReleaseTest(AgentTestCase):
    def setUp(self):
        super().setUp()
        self.manager = self.agent.releases
        self.stable = self.manager.overview()["stable"]
        self.manifest = self.agent.build_manifest(prompt="prompt-v2")

    def start_canary(self, *steps):
        candidate = self.manager.propose(self.manifest, "op")
        self.manager.record_decision(digest(self.manifest), "REVIEW", [])
        for percent in steps:
            self.manager.promote(percent, "op", "test")
        return candidate

    def test_gate_and_steps(self):
        self.manager.propose(self.manifest, "op")
        with self.assertRaisesRegex(ReleaseError, "未评测"):
            self.manager.promote(10, "op", "x")
        with self.assertRaises(ReleaseError):
            self.manager.record_decision("0" * 64, "REVIEW", [])
        self.manager.record_decision(digest(self.manifest), "REVIEW", [])
        with self.assertRaisesRegex(ReleaseError, "逐级"):
            self.manager.promote(100, "op", "x")

    def test_canary_routes_by_tenant_and_binds_task(self):
        candidate = self.start_canary(10, 50)
        for tenant in ("a", "b"):
            expected = candidate if tenant_bucket(tenant) < 50 else self.stable
            self.assertEqual(self.manager.route(tenant), expected)
        self.manager.promote(100, "op", "x")
        task = self.submit()
        self.manager.rollback("op", "手动回滚")
        self.assertEqual(self.agent.store.get("a", task["id"])["release_id"], candidate)
        self.assertEqual(self.submit(key="request-2")["release_id"], self.stable)
        with self.assertRaises(ReleaseError):  # 回滚后必须重新评测
            self.manager.promote(10, "op", "x")

    def test_auto_rollback_on_failure_rate(self):
        self.start_canary(10, 50, 100)
        for i in range(100):
            self.submit(key=f"request-{i}")
        with self.agent.db.tx() as conn:
            conn.execute("UPDATE tasks SET state = 'APPROVED'")
            conn.execute("UPDATE tasks SET state = 'FAILED' WHERE request_key IN"
                         " ('request-1','request-2','request-3','request-4','request-5')")
        self.assertFalse(self.manager.observe())  # 恰好 5% 不触发
        with self.agent.db.tx() as conn:
            conn.execute("UPDATE tasks SET state = 'FAILED' WHERE request_key = 'request-6'")
        self.assertTrue(self.manager.observe())
        self.assertEqual(self.manager.route("a"), self.stable)

    def test_auto_rollback_on_incident(self):
        candidate = self.start_canary(10)
        with self.agent.db.tx() as conn:
            conn.execute("INSERT INTO security_incidents (task_id, release_id, kind, created_at)"
                         " VALUES ('t', ?, 'X', ?)", (candidate, utc_now()))
        self.assertTrue(self.manager.observe())

    def test_finalize_survives_restart(self):
        candidate = self.start_canary(10, 50, 100)
        self.manager.finalize("op", "观察正常")
        restarted = self.make_agent()
        self.assertEqual(restarted.releases.overview()["stable"], candidate)

    def test_restart_keeps_canary(self):
        candidate = self.start_canary(10)
        overview = self.make_agent().releases.overview()
        self.assertEqual((overview["candidate"], overview["percent"]), (candidate, 10))


class RoiTest(unittest.TestCase):
    def test_matches_lesson_78(self):
        lesson = Scenario(10000, 0.7, 0.8, 0.9, 15, 6, 0, 60, 0.6, 0.5, 5000, 100000)
        result = roi(lesson)
        self.assertEqual(result["saved_hours"], 756)
        self.assertEqual(result["monthly_net"], 19416)
        self.assertEqual(result["annual_roi_percent"], 68.69)


if __name__ == "__main__":
    unittest.main()
