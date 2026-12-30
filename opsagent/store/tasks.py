"""任务存储与持久化队列。

对应课程：第 37 课（持久化记忆）、第 41/54 课（审核约束）、第 46 课（检查点）、
第 72 课（租约、领取令牌、幂等提交）。
队列与业务数据在同一个库，一次事务即可写完，因此不需要第 73 课的 Outbox。
"""

import json
import time
import uuid

from opsagent.db import Database
from opsagent.domain import Identity, LeaseLost, utc_now
from opsagent.runtime.state import Event, State, next_state
from opsagent.security import audit

LEASE_SECONDS = 180
MAX_ATTEMPTS = 3
# 刚被领取的任务仍处于 QUEUED，因此三种状态都必须检查租约，否则会被重复领取
CLAIMABLE = (
    "state IN ('QUEUED', 'COLLECTING', 'DRAFTING')"
    " AND (lease_until IS NULL OR lease_until <= ?)"
)


class Conflict(Exception):
    """请求与当前状态冲突。"""


class TaskStore:
    def __init__(self, db: Database):
        self.db = db

    # ---- 创建与查询 ----

    def create(
        self, identity: Identity, *, service: str, ticket_id: str, description: str,
        request_key: str, release_id: str,
    ) -> dict:
        now = utc_now()
        with self.db.tx() as conn:
            row = conn.execute(
                "SELECT * FROM tasks WHERE tenant = ? AND owner = ? AND request_key = ?",
                (identity.tenant, identity.user_id, request_key),
            ).fetchone()
            if row:
                same = (row["service"], row["ticket_id"], row["description"])
                if same != (service, ticket_id, description):
                    raise Conflict("相同请求标识不能对应不同任务")
                return _task(row)
            task_id, trace_id = uuid.uuid4().hex, uuid.uuid4().hex
            conn.execute(
                "INSERT INTO tasks (id, tenant, owner, service, ticket_id, description,"
                " request_key, state, release_id, trace_id, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    task_id, identity.tenant, identity.user_id, service, ticket_id,
                    description, request_key, State.QUEUED.value, release_id, trace_id,
                    now, now,
                ),
            )
            audit.append(
                conn, tenant=identity.tenant, actor=identity.user_id, trace=trace_id,
                action="task.create", resource=task_id, outcome="allowed",
            )
            return _task(self._row(conn, task_id))

    def get(self, tenant: str, task_id: str) -> dict:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT * FROM tasks WHERE tenant = ? AND id = ?", (tenant, task_id)
            ).fetchone()
        if row is None:
            raise LookupError("TASK_NOT_FOUND")
        return _task(row)

    def list_tasks(self, tenant: str, services: frozenset[str], limit: int = 100) -> list[dict]:
        marks = ", ".join("?" * len(services)) or "NULL"
        with self.db.read() as conn:
            rows = conn.execute(
                f"SELECT * FROM tasks WHERE tenant = ? AND service IN ({marks})"
                " ORDER BY created_at DESC LIMIT ?",
                (tenant, *sorted(services), limit),
            ).fetchall()
        return [_task(row) for row in rows]

    def history(self, task_id: str) -> list[dict]:
        with self.db.read() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT old_state, event, new_state, actor, version, created_at"
                " FROM task_history WHERE task_id = ? ORDER BY id", (task_id,)
            )]

    # ---- 队列 ----

    def claim(self) -> dict | None:
        """领取一个任务。租约过期的运行中任务会被重新领取，并从检查点继续。"""
        now = time.time()
        with self.db.tx() as conn:
            exhausted = conn.execute(
                f"SELECT * FROM tasks WHERE {CLAIMABLE} AND attempts >= ?", (now, MAX_ATTEMPTS),
            ).fetchall()
            for row in exhausted:
                self._apply(conn, row, Event.FAIL, "worker", {"reason": "RECOVERY_LIMIT"})
            row = conn.execute(
                f"SELECT * FROM tasks WHERE {CLAIMABLE} ORDER BY updated_at, id LIMIT 1", (now,),
            ).fetchone()
            if row is None:
                return None
            conn.execute(
                "UPDATE tasks SET attempts = attempts + 1, lease_until = ?, claim_token = ?"
                " WHERE id = ?", (now + LEASE_SECONDS, uuid.uuid4().hex, row["id"]),
            )
            return _task(self._row(conn, row["id"]))

    def save_checkpoint(self, task: dict, checkpoint: dict) -> None:
        """保存进度并续租；领取令牌不匹配说明任务已被取消或接管。"""
        with self.db.tx() as conn:
            cursor = conn.execute(
                "UPDATE tasks SET checkpoint = ?, lease_until = ?, updated_at = ?"
                " WHERE id = ? AND claim_token = ?",
                (
                    json.dumps(checkpoint, ensure_ascii=False), time.time() + LEASE_SECONDS,
                    utc_now(), task["id"], task["claim_token"],
                ),
            )
            if cursor.rowcount != 1:
                raise LeaseLost(task["id"])

    # ---- 状态转换 ----

    def advance(self, task: dict, event: Event, **updates) -> dict:
        """Worker 推进任务：必须仍持有租约。"""
        with self.db.tx() as conn:
            row = self._row(conn, task["id"])
            if row["claim_token"] != task["claim_token"]:
                raise LeaseLost(task["id"])
            return self._apply(conn, row, event, "worker", updates)

    def cancel(self, identity: Identity, task_id: str) -> dict:
        with self.db.tx() as conn:
            row = self._owned(conn, identity, task_id)
            return self._apply(conn, row, Event.CANCEL, identity.user_id, {})

    def supplement(self, identity: Identity, task_id: str, text: str) -> dict:
        with self.db.tx() as conn:
            row = self._owned(conn, identity, task_id)
            task = self._apply(
                conn, row, Event.SUPPLEMENT, identity.user_id,
                {"attempts": 0, "supplements": row["supplements"] + 1, "reason": None,
                 "checkpoint": "{}"},
            )
            _add_message(conn, task_id, "user", text, [])
            return task

    def review(
        self, identity: Identity, task_id: str, *, approve: bool, report_hash: str,
        comment: str,
    ) -> dict:
        """审核约束全部由程序保证：同租户、非本人、状态正确、内容未变化。"""
        with self.db.tx() as conn:
            row = self._scoped(conn, identity, task_id)
            if row["owner"] == identity.user_id:
                raise PermissionError("SELF_REVIEW_FORBIDDEN")
            event = Event.APPROVE if approve else Event.REJECT
            next_state(State(row["state"]), event)
            if row["report_hash"] != report_hash:
                raise Conflict("报告内容已变化，请刷新后重新审核")
            return self._apply(
                conn, row, event, identity.user_id,
                {"reviewer": identity.user_id, "review_comment": comment},
            )

    # ---- 多轮追问 ----

    def messages(self, task_id: str) -> list[dict]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT id, role, content, refs, created_at FROM messages"
                " WHERE task_id = ? ORDER BY id", (task_id,)
            ).fetchall()
        return [{**dict(r), "refs": json.loads(r["refs"])} for r in rows]

    def add_turn(self, task_id: str, question: str, answer: str, refs: list[str]) -> None:
        """模型成功回答后才写入完整一轮，避免留下半轮对话（第 36 课）。"""
        with self.db.tx() as conn:
            _add_message(conn, task_id, "user", question, [])
            _add_message(conn, task_id, "assistant", answer, refs)

    # ---- 内部实现 ----

    @staticmethod
    def _row(conn, task_id: str):
        row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            raise LookupError("TASK_NOT_FOUND")
        return row

    def _scoped(self, conn, identity: Identity, task_id: str):
        row = self._row(conn, task_id)
        if row["tenant"] != identity.tenant or row["service"] not in identity.services:
            raise LookupError("TASK_NOT_FOUND")
        return row

    def _owned(self, conn, identity: Identity, task_id: str):
        row = self._scoped(conn, identity, task_id)
        if row["owner"] != identity.user_id:
            raise PermissionError("NOT_TASK_OWNER")
        return row

    def _apply(self, conn, row, event: Event, actor: str, updates: dict) -> dict:
        current = State(row["state"])
        target = next_state(current, event)
        fields = {
            **updates, "state": target.value, "version": row["version"] + 1,
            "updated_at": utc_now(),
        }
        if target.value not in ("COLLECTING", "DRAFTING"):
            fields.update(lease_until=None, claim_token=None)
        assignments = ", ".join(f"{name} = ?" for name in fields)
        conn.execute(
            f"UPDATE tasks SET {assignments} WHERE id = ?", (*fields.values(), row["id"])
        )
        conn.execute(
            "INSERT INTO task_history (task_id, old_state, event, new_state, actor,"
            " version, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                row["id"], current.value, event.value, target.value, actor,
                row["version"] + 1, fields["updated_at"],
            ),
        )
        audit.append(
            conn, tenant=row["tenant"], actor=actor, trace=row["trace_id"],
            action=f"task.{event.value.lower()}", resource=row["id"],
            outcome={"DENY": "denied", "FAIL": "failed"}.get(event.value, "allowed"),
            detail=str(updates.get("reason") or "")[:80],
        )
        return _task(self._row(conn, row["id"]))


def _add_message(conn, task_id, role, content, refs) -> None:
    conn.execute(
        "INSERT INTO messages (task_id, role, content, refs, created_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (task_id, role, content, json.dumps(refs), utc_now()),
    )


def _task(row) -> dict:
    task = dict(row)
    task["checkpoint"] = json.loads(task["checkpoint"])
    task["report"] = json.loads(task["report"]) if task["report"] else None
    return task
