"""对外接口：HTTP API、MCP、追问、OpenAI 兼容适配器（第 22、23、34、36、48、72 课）。"""

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

from fastapi.testclient import TestClient

from opsagent.api.app import create_app
from opsagent.config import load_settings
from opsagent.model.client import Message, ModelError
from opsagent.model.openai_compat import OpenAICompatClient
from opsagent.tools.mcp_server import McpServer
from tests.helpers import AgentTestCase


def auth(token: str, **extra) -> dict:
    return {"Authorization": f"Bearer {token}", **extra}


class ApiTest(AgentTestCase):
    def setUp(self):
        super().setUp()
        self.http = TestClient(create_app(self.agent))
        self.body = {"service": "order-db", "ticket_id": "INC-1", "description": "数据库连接超时"}

    def create(self, token="demo-a-engineer", key="request-0001", **overrides):
        return self.http.post("/api/tasks", json={**self.body, **overrides},
                              headers=auth(token, **{"Idempotency-Key": key}))

    def test_full_flow(self):
        created = self.create()
        self.assertEqual(created.status_code, 202)
        task_id = created.json()["id"]
        self.assertEqual(self.create().json()["id"], task_id)
        self.agent.run_once()

        url = f"/api/tasks/{task_id}"
        detail = self.http.get(url, headers=auth("demo-a-lead")).json()
        self.assertTrue(detail["can_review"])
        self.assertNotIn("claim_token", detail)
        asked = self.http.post(f"{url}/messages", json={"content": "当前连接池使用率是多少？"},
                               headers=auth("demo-a-engineer")).json()
        self.assertEqual(asked["messages"][-1]["refs"], ["M1"])
        reviewed = self.http.post(f"{url}/review", headers=auth("demo-a-lead"), json={
            "decision": "approve", "report_hash": detail["report_hash"], "comment": "同意"})
        self.assertEqual(reviewed.json()["state"], "APPROVED")
        spans = self.http.get(f"{url}/trace", headers=auth("demo-a-engineer")).json()
        self.assertIn("agent.run", [s["name"] for s in spans])
        self.assertTrue(self.http.get("/api/audit", headers=auth("demo-a-lead")).json()["valid"])

    def test_errors(self):
        task_id = self.create().json()["id"]
        cases = [
            (self.http.get("/api/tasks"), 401),
            (self.http.get("/api/tasks", headers=auth("wrong")), 401),
            (self.create("demo-a-limited"), 403),
            (self.create(description="同一个键不同的内容"), 409),
            (self.create(key="request-0002", tenant="b"), 422),
            (self.http.get(f"/api/tasks/{task_id}", headers=auth("demo-b-engineer")), 404),
            (self.http.get("/api/audit", headers=auth("demo-a-engineer")), 403),
            (self.http.get("/api/releases", headers=auth("demo-a-lead")), 403),
            (self.http.post(f"/api/tasks/{task_id}/messages", json={"content": "在吗"},
                            headers=auth("demo-a-engineer")), 409),
        ]
        for response, status in cases:
            with self.subTest(response.request.url.path):
                self.assertEqual(response.status_code, status)

    def test_operational_endpoints(self):
        self.finish()
        self.assertEqual(self.http.get("/health").status_code, 200)
        self.assertEqual(self.http.get("/ready").status_code, 200)
        text = self.http.get("/metrics").text
        self.assertIn("agent_queue_depth 0.0", text)
        self.assertIn("agent_task_duration_seconds_count 1.0", text)


class FollowupTest(AgentTestCase):
    def ask(self, agent, question):
        detail = self.finish(agent)
        agent.send_message(self.engineer, detail["id"], question)
        return agent.store.messages(detail["id"])[-1]

    def test_unknown_question(self):
        reply = self.ask(self.agent, "食堂今天中午吃什么？")
        self.assertEqual((reply["content"], reply["refs"]), ("现有证据不足，无法确认。", []))

    def test_unsupported_answer_is_replaced(self):
        from opsagent.model.mock import MockModel

        class Liar(MockModel):
            def followup(self, payload):
                return {"answer": "连接池使用率只有 3%，请立即重启。", "refs": ["M1"]}

        reply = self.ask(self.make_agent(client=Liar()), "连接池使用率是多少？")
        self.assertIn("无法确认", reply["content"])


class McpTest(AgentTestCase):
    def setUp(self):
        super().setUp()
        self.server = McpServer(self.agent, self.limited)

    def rpc(self, method, params=None, request_id=1):
        return self.server.handle(json.dumps(
            {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}}))

    def test_protocol(self):
        self.assertIn("error", self.rpc("tools/list"))
        self.assertEqual(self.rpc("initialize")["result"]["protocolVersion"], "2025-11-25")
        tools = self.rpc("tools/list")["result"]["tools"]
        self.assertEqual(len(tools), 5)
        self.assertTrue(all(t["annotations"]["readOnlyHint"] for t in tools))
        self.assertEqual(self.server.handle("{bad")["error"]["code"], -32700)
        self.assertEqual(self.rpc("nope")["error"]["code"], -32601)
        self.assertIsNone(self.server.handle(
            '{"jsonrpc": "2.0", "method": "notifications/initialized"}'))

    def test_same_permissions_as_agent(self):
        self.rpc("initialize")
        for service, is_error in (("payment-service", False), ("order-db", True)):
            result = self.rpc("tools/call", {
                "name": "get_error_logs", "arguments": {"service_id": service}})["result"]
            self.assertEqual(result["isError"], is_error)


class ModelConfigTest(unittest.TestCase):
    def test_base_url_accepts_full_endpoint(self):
        """服务商文档常给出完整地址，直接粘贴也要能用。"""
        for url in ("https://x.test/v1", "https://x.test/v1/", "https://x.test/v1/chat/completions"):
            with self.subTest(url), patch.dict("os.environ", {"OPENAI_BASE_URL": url}):
                self.assertEqual(load_settings().base_url, "https://x.test/v1")


class OpenAICompatTest(unittest.TestCase):
    """用本地假服务验证适配器，不访问外网。"""

    def setUp(self):
        test = self
        self.status, self.reply, self.request, self.retry_after = 200, {}, None, None

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers["Content-Length"])
                test.request = json.loads(self.rfile.read(length))
                body = json.dumps(test.reply).encode()
                self.send_response(test.status)
                if test.status == 429 and test.retry_after:
                    self.send_header("Retry-After", test.retry_after)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.client = OpenAICompatClient(
            model="m", api_key="k", json_mode=True,
            base_url=f"http://127.0.0.1:{server.server_port}/v1")

    def completion(self, finish="stop", usage=None):
        return {
            "id": "1", "object": "chat.completion", "created": 1, "model": "m-1", "usage": usage,
            "choices": [{"index": 0, "finish_reason": finish,
                         "message": {"role": "assistant", "content": "{}"}}],
        }

    def generate(self):
        return self.client.generate([Message("user", "hi")], timeout=5)

    def test_success_and_missing_usage(self):
        self.reply = self.completion(
            usage={"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5})
        response = self.generate()
        self.assertEqual((response.text, response.usage.input_tokens), ("{}", 3))
        self.assertEqual(self.request["response_format"], {"type": "json_object"})
        self.reply = self.completion()
        self.assertIsNone(self.generate().usage.input_tokens)

    def test_errors_are_normalised(self):
        for status, code, retryable in (
            (401, "AUTHENTICATION", False), (429, "RATE_LIMIT", True),
            (500, "PROVIDER_ERROR", True), (400, "INVALID_REQUEST", False),
            (402, "INSUFFICIENT_QUOTA", False),
        ):
            with self.subTest(status), self.assertRaises(ModelError) as caught:
                self.status, self.reply = status, {"error": {"message": "x"}}
                self.generate()
            self.assertEqual((caught.exception.code, caught.exception.retryable),
                             (code, retryable))

    def test_rate_limit_carries_retry_after(self):
        self.status, self.reply, self.retry_after = 429, {"error": {"message": "x"}}, "7"
        with self.assertRaises(ModelError) as caught:
            self.generate()
        self.assertEqual(caught.exception.retry_after, 7.0)
        self.retry_after = "Wed, 21 Oct 2026 07:28:00 GMT"  # 日期格式不解析
        with self.assertRaises(ModelError) as caught:
            self.generate()
        self.assertIsNone(caught.exception.retry_after)

    def test_truncated_output_is_rejected(self):
        self.reply = self.completion(finish="length")
        with self.assertRaisesRegex(ModelError, "INCOMPLETE_RESPONSE"):
            self.generate()


if __name__ == "__main__":
    unittest.main()
