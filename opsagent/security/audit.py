"""哈希链审计日志：任何一条被改动或删除，verify() 都会失败。

对应课程：第 55 课。append 接收调用方的连接，保证审计与业务变更同事务提交。
审计只记录“谁在什么时候对什么做了什么”，不记录工单正文与模型输出。
"""

import hashlib
import json

from opsagent.db import Database
from opsagent.domain import utc_now

GENESIS = "0" * 64
OUTCOMES = frozenset({"allowed", "denied", "failed"})


def _digest(prev: str, event: str) -> str:
    return hashlib.sha256(f"{prev}\n{event}".encode("utf-8")).hexdigest()


def append(conn, *, tenant, actor, trace, action, resource, outcome, detail="") -> None:
    if outcome not in OUTCOMES:
        raise ValueError("invalid outcome")
    event = json.dumps(
        {
            "time": utc_now(), "tenant": tenant, "actor": actor, "trace": trace,
            "action": action, "resource": resource, "outcome": outcome,
            "detail": detail,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    row = conn.execute("SELECT hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
    prev = row["hash"] if row else GENESIS
    conn.execute(
        "INSERT INTO audit (tenant, event, hash) VALUES (?, ?, ?)",
        (tenant, event, _digest(prev, event)),
    )


class AuditLog:
    def __init__(self, db: Database):
        self.db = db

    def record(self, **fields) -> None:
        with self.db.tx() as conn:
            append(conn, **fields)

    def verify(self) -> bool:
        prev = GENESIS
        with self.db.read() as conn:
            for row in conn.execute("SELECT event, hash FROM audit ORDER BY id"):
                if _digest(prev, row["event"]) != row["hash"]:
                    return False
                prev = row["hash"]
        return True

    def list(self, tenant: str, limit: int = 200) -> list[dict]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT id, event FROM audit WHERE tenant = ? ORDER BY id DESC LIMIT ?",
                (tenant, limit),
            ).fetchall()
        return [{"id": row["id"], **json.loads(row["event"])} for row in rows]
