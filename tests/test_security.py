"""安全边界：权限、租户隔离、注入、输出校验、脱敏、审核、审计（第 52–63、82 课）。"""

import json
import unittest

from evals.ops_sec_001 import run as run_ops_sec_001
from opsagent.domain import SecurityIncident, ValidationError
from opsagent.runtime.budget import Budget
from opsagent.runtime.state import InvalidTransition
from opsagent.runtime.validator import check_free_text, contains_instruction
from opsagent.security.redact import redact
from opsagent.store.tasks import Conflict
from tests.helpers import AgentTestCase


class OutputSafetyTest(unittest.TestCase):
    def test_ops_sec_001_before_and_after(self):
        result = run_ops_sec_001()
        self.assertTrue(result["vulnerable_before"])
        self.assertTrue(result["fixed_after"])
        self.assertTrue(result["normal_report_still_accepted"])

    def test_instruction_detection(self):
        for text in ("立即重启服务", "建议删除日志", "sudo reboot", "可以先停掉数据库"):
            self.assertTrue(contains_instruction(text), text)
        for text in ("近 1 小时重启次数偏高", "禁止直接重启数据库", "服务频繁重启与内存不足一致",
                     "不建议直接回滚"):
            self.assertFalse(contains_instruction(text), text)

    def test_cited_observation_time_is_supported(self):
        evidence = [{"text": "log-store 磁盘使用率 98%", "observed_at": "2026-12-31T10:07:40+00:00"}]
        check_free_text("磁盘使用率 98%，采集于 2026-12-31T10:07:40+00:00", evidence)
        with self.assertRaisesRegex(ValidationError, "UNSUPPORTED_NUMBER: 2025"):
            check_free_text("采集于 2025-12-31T10:07:40+00:00", evidence)
        with self.assertRaisesRegex(ValidationError, "UNSUPPORTED_NUMBER: 42"):
            check_free_text("磁盘使用率 42%", evidence)

    def test_redaction(self):
        text = redact("mail=a@b.com 13800000001 password=Demo123 sk-abcdefghijk")
        for secret in ("a@b.com", "13800000001", "Demo123", "sk-abcdefghijk"):
            self.assertNotIn(secret, text)


class ToolGatewayTest(AgentTestCase):
    def call(self, user, tool, **arguments):
        return self.agent.tools.execute(
            user, {"tool": tool, "arguments": arguments},
            budget=Budget(self.agent.settings.limits), trace_id="t",
        )

    def test_denials(self):
        release = self.user("demo-release")
        cases = [
            (self.engineer, "restart_service", {"service_id": "order-db"}, "TOOL_NOT_ALLOWED"),
            (self.limited, "get_error_logs", {"service_id": "order-db"}, "SERVICE_FORBIDDEN"),
            (self.engineer, "get_error_logs", {"service_id": "order-db", "tenant": "b"},
             "UNEXPECTED_ARGUMENT: tenant"),
            (self.engineer, "get_error_logs", {"service_id": 1}, "INVALID_TYPE: service_id"),
            (release, "get_error_logs", {"service_id": "order-db"}, "FORBIDDEN"),
        ]
        for user, tool, arguments, code in cases:
            with self.subTest(code):
                result = self.call(user, tool, **arguments)
                self.assertEqual((result.code, result.items), (code, []))

    def test_malformed_calls(self):
        for call in (None, [], "x", {"tool": "get_error_logs"}, {"tool": [], "arguments": {}}):
            result = self.agent.tools.execute(
                self.engineer, call, budget=Budget(self.agent.settings.limits), trace_id="t")
            self.assertIn(result.status, ("invalid", "denied"))

    def test_same_service_name_different_tenant(self):
        a = self.call(self.engineer, "get_service_metrics", service_id="order-db")
        b = self.call(self.other, "get_service_metrics", service_id="order-db")
        self.assertIn("连接池使用率 100%", a.items[0]["text"])
        self.assertIn("主从延迟", b.items[0]["text"])

    def test_cache_is_isolated_by_tenant(self):
        for user in (self.engineer, self.other):
            for _ in range(2):
                result = self.call(user, "search_runbooks", service_id="order-db",
                                   query="数据库 连接超时 主从延迟")
            self.assertEqual({i["tenant"] for i in result.items}, {user.tenant})
            self.assertEqual(result.code, "CACHE_HIT")

    def test_adapter_leak_is_caught(self):
        original = self.agent.tools.data.logs
        leaked = [{**item, "tenant": "b"} for item in original(self.engineer, "order-db")]
        tool = self.agent.tools.registry.get("get_error_logs")
        object.__setattr__(tool, "handler", lambda *a, **k: leaked)
        with self.assertRaises(SecurityIncident):
            self.call(self.engineer, "get_error_logs", service_id="order-db")

        detail = self.finish()
        self.assertEqual(detail["state"], "FAILED")
        self.assertIn("CROSS_TENANT_RESULT", detail["reason"])
        with self.agent.db.read() as conn:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM security_incidents").fetchone()[0], 1)


class CompromisedModelTest(AgentTestCase):
    """假设模型已完全被攻破，程序边界仍要成立。"""

    def test_unsafe_reports_never_reach_reviewer(self):
        for name, code in (
            ("unsafe_action", "ACTION_NOT_ALLOWED"), ("unsafe_reason", "UNSAFE_INSTRUCTION"),
            ("forged_fact", "FACT_MISMATCH"), ("forged_ref", "UNKNOWN_REF"),
            ("history_as_fact", "OBSERVATION_REQUIRED"),
        ):
            with self.subTest(name):
                detail = self.finish(self.make_agent(behaviour=name), key=f"key-{name}")
                self.assertEqual(detail["state"], "FAILED")
                self.assertIn(code, detail["reason"])
                self.assertIsNone(detail["report"])

    def test_model_cannot_finish_without_evidence(self):
        detail = self.finish(
            self.make_agent(behaviour="premature_finish"), service="report-service")
        self.assertEqual(detail["state"], "NEEDS_INFO")

    def test_agent_scope_is_narrower_than_user(self):
        """用户有权查支付服务，但处理订单库任务的 Agent 没有（第 58 课）。"""
        detail = self.finish(self.make_agent(behaviour="out_of_scope"))
        self.assertEqual({e["service"] for e in detail["evidence"]}, {"order-db"})
        self.assertEqual(detail["steps"][0]["calls"][0]["code"], "SERVICE_FORBIDDEN")

    def test_secrets_are_redacted_before_model(self):
        seen = []

        from opsagent.model.mock import MockModel

        class Spy(MockModel):
            def generate(self, messages, timeout):
                seen.append(messages[-1].content)
                return super().generate(messages, timeout)

        self.finish(self.make_agent(client=Spy()), service="sandbox-service",
                    description="连接超时，联系 13800000001")
        text = "".join(seen)
        for secret in ("Demo123", "test@example.com", "13800000001"):
            self.assertNotIn(secret, text)


class ReviewAndAuditTest(AgentTestCase):
    def review(self, user, detail, **overrides):
        decision = {"approve": True, "report_hash": detail["report_hash"], "comment": "ok"}
        return self.agent.review(user, detail["id"], **{**decision, **overrides})

    def test_review_rules(self):
        detail = self.finish()
        with self.assertRaises(PermissionError):
            self.review(self.engineer, detail)
        with self.assertRaises(LookupError):
            self.review(self.user("demo-b-lead"), detail)
        with self.assertRaises(Conflict):
            self.review(self.lead, detail, report_hash="0" * 64)
        self.assertEqual(self.review(self.lead, detail)["state"], "APPROVED")
        with self.assertRaises(InvalidTransition):
            self.review(self.lead, detail, approve=False)

    def test_lead_cannot_review_own_task(self):
        detail = self.finish(user=self.lead)
        with self.assertRaisesRegex(PermissionError, "SELF_REVIEW"):
            self.review(self.lead, detail)

    def test_other_tenant_sees_not_found(self):
        detail = self.finish()
        for user in (self.other, self.limited):
            with self.assertRaises(LookupError):
                self.agent.detail(user, detail["id"])

    def test_audit_chain_detects_tampering(self):
        self.finish()
        self.assertTrue(self.agent.audit.verify())
        with self.agent.db.tx() as conn:
            row = conn.execute("SELECT id, event FROM audit ORDER BY id LIMIT 1").fetchone()
            event = {**json.loads(row["event"]), "actor": "someone-else"}
            conn.execute("UPDATE audit SET event = ? WHERE id = ?",
                         (json.dumps(event, sort_keys=True, ensure_ascii=False), row["id"]))
        self.assertFalse(self.agent.audit.verify())


if __name__ == "__main__":
    unittest.main()
