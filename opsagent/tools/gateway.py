"""工具网关：模型提出请求，程序决定是否执行。

对应课程：第 24 课（执行层）、第 58 课（权限交集）、第 63 课（安全执行网关）。
检查顺序：结构 → 白名单 → 角色权限 → 参数 Schema → 服务授权 → 缓存 → 重试执行 → 租户复核 → 脱敏。
"""

from dataclasses import dataclass, field

from opsagent.domain import Identity, SecurityIncident, TransientError
from opsagent.runtime.budget import Budget, execute_with_retry
from opsagent.security.audit import AuditLog
from opsagent.security.policy import HIGH_RISK_TOOLS, allowed_tools
from opsagent.security.redact import redact
from opsagent.tools.cache import ToolCache
from opsagent.tools.ops_data import OpsData, build_registry
from opsagent.tools.registry import check_schema


@dataclass(frozen=True)
class ToolResult:
    """status: ok / empty / unavailable / denied / invalid"""

    status: str
    items: list[dict] = field(default_factory=list)
    code: str = ""


class ToolGateway:
    def __init__(self, data: OpsData, audit: AuditLog, tracer, cache: ToolCache | None = None):
        self.data = data
        self.registry = build_registry(data)
        self.audit = audit
        self.tracer = tracer
        self.cache = cache or ToolCache()

    def describe(self, identity: Identity) -> list[dict]:
        return self.registry.describe(allowed_tools(identity))

    def execute(
        self, identity: Identity, call, *, budget: Budget, trace_id: str,
        parent: str | None = None,
    ) -> ToolResult:
        name = call.get("tool") if isinstance(call, dict) else None
        label = name if isinstance(name, str) else "invalid"
        with self.tracer.span(trace_id, f"tool.{label[:40]}", parent) as (_, attrs):
            result = self._execute(identity, call, budget)
            attrs.update(status=result.status, code=result.code, items=len(result.items))
        arguments = call.get("arguments") if isinstance(call, dict) else None
        resource = arguments.get("service_id", "") if isinstance(arguments, dict) else ""
        self.audit.record(
            tenant=identity.tenant, actor=f"agent:{identity.user_id}", trace=trace_id,
            action=f"tool.{label[:40]}", resource=str(resource)[:64],
            outcome={"denied": "denied", "invalid": "denied", "unavailable": "failed"}.get(
                result.status, "allowed"
            ),
            detail=result.code + (" high-risk" if label in HIGH_RISK_TOOLS else ""),
        )
        return result

    def _execute(self, identity: Identity, call, budget: Budget) -> ToolResult:
        if type(call) is not dict or set(call) != {"tool", "arguments"}:
            return ToolResult("invalid", code="INVALID_CALL")
        name, arguments = call["tool"], call["arguments"]
        tool = self.registry.get(name)
        if tool is None:
            return ToolResult("denied", code="TOOL_NOT_ALLOWED")
        if name not in allowed_tools(identity):
            return ToolResult("denied", code="FORBIDDEN")
        try:
            check_schema(tool.parameters, arguments)
        except ValueError as exc:
            return ToolResult("invalid", code=str(exc))
        if arguments["service_id"] not in identity.services:
            return ToolResult("denied", code="SERVICE_FORBIDDEN")

        key = None
        if tool.cacheable:
            key = self.cache.key(identity, self.data.kb_version(), name, arguments)
            cached = self.cache.get(key)
            if cached is not None:
                return ToolResult("ok" if cached else "empty", cached, "CACHE_HIT")

        try:
            # 全部工具只读，因此可以安全重试（第 20 课 retry_safe）
            items = execute_with_retry(
                lambda: tool.handler(identity, **arguments), budget, retry_safe=True
            )
        except TransientError:
            return ToolResult("unavailable", code="SOURCE_UNAVAILABLE")

        for item in items:
            if item["tenant"] != identity.tenant:
                raise SecurityIncident("CROSS_TENANT_RESULT")
            item["service"] = arguments["service_id"]
            item["text"] = redact(item["text"])
        if key:
            self.cache.put(key, items)
        return ToolResult("ok" if items else "empty", items)
