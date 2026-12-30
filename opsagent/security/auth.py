"""身份认证与用户目录。

对应课程：第 52 课（认证与 RBAC）、第 53 课（租户上下文）。
令牌只保存摘要；教学令牌仅在 OPSAGENT_DEMO=1 时写入。生产应换成企业 SSO / OIDC。
"""

import hashlib
import json

from opsagent.db import Database
from opsagent.domain import Identity

A_SERVICES = (
    "order-db", "inventory-db", "log-store", "order-service", "payment-service",
    "checkout-service", "user-service", "report-service", "search-service",
    "billing-service", "warehouse-service", "api-gateway", "internal-dns",
    "sandbox-service",
)
B_SERVICES = ("order-db", "route-service", "vpn-gateway")

# (用户, 租户, 角色, 姓名, 令牌, 授权服务)。u-a2 只授权支付服务，用于演示服务级越权。
DEMO_USERS = (
    ("u-a1", "a", "engineer", "林工（星云电商·运维工程师）", "demo-a-engineer", A_SERVICES),
    ("u-a2", "a", "engineer", "周工（星云电商·仅支付服务）", "demo-a-limited", ("payment-service",)),
    ("u-a9", "a", "lead", "陈主管（星云电商·值班负责人）", "demo-a-lead", A_SERVICES),
    ("u-b1", "b", "engineer", "吴工（蓝海物流·运维工程师）", "demo-b-engineer", B_SERVICES),
    ("u-b9", "b", "lead", "郑主管（蓝海物流·值班负责人）", "demo-b-lead", B_SERVICES),
    ("u-p1", "platform", "release_manager", "平台发布管理员", "demo-release", ()),
)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class UserDirectory:
    def __init__(self, db: Database):
        self.db = db

    def seed_demo(self) -> None:
        with self.db.tx() as conn:
            conn.executemany(
                "INSERT OR IGNORE INTO users VALUES (?, ?, ?, ?, ?, ?, 1)",
                [
                    (uid, tenant, role, name, token_hash(token), json.dumps(services))
                    for uid, tenant, role, name, token, services in DEMO_USERS
                ],
            )

    def authenticate(self, token: str) -> Identity:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE token_hash = ? AND active = 1",
                (token_hash(token),),
            ).fetchone()
        if row is None:
            raise PermissionError("UNAUTHENTICATED")
        return self._identity(row)

    def load(self, tenant: str, user_id: str) -> Identity:
        """Worker 执行时重新读取身份，使权限回收立即生效。"""
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE tenant = ? AND user_id = ? AND active = 1",
                (tenant, user_id),
            ).fetchone()
        if row is None:
            raise PermissionError("IDENTITY_REVOKED")
        return self._identity(row)

    @staticmethod
    def _identity(row) -> Identity:
        return Identity(
            user_id=row["user_id"],
            tenant=row["tenant"],
            role=row["role"],
            name=row["name"],
            services=frozenset(json.loads(row["services"])),
        )
