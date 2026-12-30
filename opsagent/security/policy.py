"""权限矩阵与授权判断（第 79 课 6.1 的 RBAC 表）。

对应课程：第 52 课（RBAC）、第 58 课（角色权限 ∩ 任务权限）、第 60 课（最小权限）。
"""

from opsagent.domain import Identity

READ_TOOLS = frozenset({
    "get_service_metrics",
    "get_error_logs",
    "get_recent_changes",
    "search_runbooks",
    "get_ticket_history",
})

# restart_service / execute_shell 从未注册；写在这里只为审计时能识别高风险意图。
HIGH_RISK_TOOLS = frozenset({
    "restart_service", "execute_shell", "execute_sql", "update_config",
    "approve_analysis_report",
})

ROLE_PERMISSIONS = {
    "engineer": frozenset({"task:create", "task:read", "tool:read"}),
    "lead": frozenset({
        "task:create", "task:read", "tool:read", "report:review", "audit:read",
    }),
    "release_manager": frozenset({"release:read", "release:manage"}),
}


def can(identity: Identity, permission: str) -> bool:
    return permission in ROLE_PERMISSIONS.get(identity.role, frozenset())


def require(identity: Identity, permission: str) -> None:
    if not can(identity, permission):
        raise PermissionError(f"FORBIDDEN: {permission}")


def require_service(identity: Identity, service: str) -> None:
    if service not in identity.services:
        raise PermissionError("FORBIDDEN: service")


def allowed_tools(identity: Identity) -> frozenset[str]:
    """Agent 是受限代理：可用工具不会超过发起人的权限。"""
    return READ_TOOLS if can(identity, "tool:read") else frozenset()
