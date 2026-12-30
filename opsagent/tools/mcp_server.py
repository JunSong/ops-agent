"""MCP Server（stdio）：把同一套只读工具开放给其他 MCP 客户端。

对应课程：第 48 课（MCP 协议与 Server 实现）、第 58 课（工具与权限隔离）。
身份来自启动环境变量 OPSAGENT_TOKEN，不接受客户端在参数中自报身份；
所有调用仍经过 ToolGateway，因此授权、脱敏、审计与 Agent 内部完全一致。

启动：OPSAGENT_TOKEN=demo-a-engineer python -m opsagent.tools.mcp_server
"""

import json
import os
import sys
import uuid

from opsagent import VERSION
from opsagent.config import load_settings
from opsagent.domain import BudgetExceeded, Identity
from opsagent.runtime.budget import Budget
from opsagent.service import OpsAgent

PROTOCOL_VERSION = "2025-11-25"


class RpcError(Exception):
    def __init__(self, code: int, message: str):
        self.code = code
        super().__init__(message)


class McpServer:
    def __init__(self, agent: OpsAgent, identity: Identity):
        self.agent = agent
        self.identity = identity
        self.trace_id = uuid.uuid4().hex
        self.initialized = False

    def handle(self, line: str) -> dict | None:
        """处理一行 JSON-RPC 消息；通知没有响应。"""
        request_id = None
        try:
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                raise RpcError(-32700, "Parse error") from None
            if type(message) is not dict or message.get("jsonrpc") != "2.0":
                raise RpcError(-32600, "Invalid Request")
            if "id" not in message:
                return None
            request_id = message["id"]
            params = message.get("params", {})
            if type(params) is not dict:
                raise RpcError(-32602, "Invalid params")
            result = self._dispatch(message.get("method"), params)
            return {"jsonrpc": "2.0", "id": request_id, "result": result}
        except RpcError as exc:
            return {
                "jsonrpc": "2.0", "id": request_id,
                "error": {"code": exc.code, "message": str(exc)},
            }

    def _dispatch(self, method, params: dict) -> dict:
        if method == "initialize":
            self.initialized = True
            return {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "opsagent-readonly", "version": VERSION},
            }
        if method == "ping":
            return {}
        if not self.initialized:
            raise RpcError(-32600, "Not initialized")
        if method == "tools/list":
            return {"tools": [
                {
                    "name": t["name"], "description": t["description"],
                    "inputSchema": t["parameters"], "annotations": {"readOnlyHint": True},
                }
                for t in self.agent.tools.describe(self.identity)
            ]}
        if method == "tools/call":
            return self._call(params)
        raise RpcError(-32601, "Method not found")

    def _call(self, params: dict) -> dict:
        call = {"tool": params.get("name"), "arguments": params.get("arguments", {})}
        try:
            result = self.agent.tools.execute(
                self.identity, call, budget=Budget(self.agent.settings.limits),
                trace_id=self.trace_id,
            )
        except BudgetExceeded as exc:
            raise RpcError(-32000, str(exc)) from exc
        body = {"status": result.status, "code": result.code, "items": result.items}
        return {
            "content": [{"type": "text", "text": json.dumps(body, ensure_ascii=False)}],
            "isError": result.status not in ("ok", "empty"),
        }


def main() -> None:
    agent = OpsAgent(load_settings())
    try:
        identity = agent.users.authenticate(os.environ.get("OPSAGENT_TOKEN", ""))
    except PermissionError:
        sys.exit("OPSAGENT_TOKEN 无效")  # 写入 stderr；stdout 只能输出协议消息
    server = McpServer(agent, identity)
    for line in sys.stdin:
        if line.strip() and (response := server.handle(line)) is not None:
            print(json.dumps(response, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
