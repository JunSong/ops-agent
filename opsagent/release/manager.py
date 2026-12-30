"""灰度发布与回滚。

对应课程：第 83 课（租户分桶、灰度放量、自动回滚）、第 84 课（门禁与人工批准）。
任务创建时绑定 release_id，灰度比例变化不会影响正在执行的任务。
"""

import hashlib
import json

from opsagent.db import Database
from opsagent.domain import utc_now
from opsagent.release.manifest import digest, environment

STEPS = (10, 50, 100)
MIN_SAMPLES = 100
MAX_FAILURE_RATE = 0.05
READY = "REVIEW"  # 门禁全部通过、等待人工批准


class ReleaseError(Exception):
    pass


def tenant_bucket(tenant: str) -> int:
    return int(hashlib.sha256(tenant.encode("utf-8")).hexdigest(), 16) % 100


class ReleaseManager:
    def __init__(self, db: Database):
        self.db = db

    # ---- 注册 ----

    def deploy(self, manifest: dict) -> str:
        """启动时调用：首次部署，或代码 / 工具 / 策略 / 知识库变化后切换稳定版本。"""
        with self.db.tx() as conn:
            state = self._state(conn)
            if state:
                current = self._manifest(conn, state["stable"])
                # 模型由部署配置决定；提示词沿用已发布的稳定版本
                manifest = {
                    **manifest,
                    "prompt": current["prompt"], "prompt_digest": current["prompt_digest"],
                } if environment(current) == environment(manifest) else manifest
                if current == manifest:
                    return state["stable"]
            release_id = self._register(conn, manifest)
            conn.execute(
                "INSERT INTO release_state (id, stable, candidate, percent, promoted_at)"
                " VALUES (1, ?, NULL, 0, NULL) ON CONFLICT (id) DO UPDATE SET"
                " stable = excluded.stable, candidate = NULL, percent = 0, promoted_at = NULL",
                (release_id,),
            )
            self._log(conn, "DEPLOY", release_id, 100, "system", "部署配置")
            return release_id

    def propose(self, manifest: dict, operator: str) -> str:
        with self.db.tx() as conn:
            state = self._state(conn)
            stable = self._manifest(conn, state["stable"])
            if environment(stable) != environment(manifest):
                raise ReleaseError("候选版本的代码、工具、策略或知识库与当前部署不一致，请先部署")
            if state["percent"] > 0:
                raise ReleaseError("已有候选版本正在灰度，请先完成或回滚")
            release_id = self._register(conn, manifest)
            if release_id == state["stable"]:
                raise ReleaseError("候选版本与稳定版本完全相同")
            conn.execute(
                "UPDATE release_state SET candidate = ?, percent = 0, promoted_at = NULL",
                (release_id,),
            )
            self._log(conn, "PROPOSE", release_id, 0, operator, "登记候选版本")
            return release_id

    def record_decision(self, manifest_digest: str, decision: str, reasons: list[str]) -> str:
        """门禁结论按清单摘要绑定：评测的不是这份内容，就不能用它放行。"""
        with self.db.tx() as conn:
            row = conn.execute(
                "SELECT release_id FROM releases WHERE digest = ?", (manifest_digest,)
            ).fetchone()
            if row is None:
                raise ReleaseError("评测报告对应的版本没有登记")
            conn.execute(
                "UPDATE releases SET decision = ?, decision_reasons = ? WHERE release_id = ?",
                (decision, json.dumps(reasons, ensure_ascii=False), row["release_id"]),
            )
            self._log(conn, f"GATE_{decision}", row["release_id"], 0, "system",
                      "；".join(reasons)[:200] or "全部门禁通过")
            return row["release_id"]

    # ---- 放量与回滚 ----

    def route(self, tenant: str) -> str:
        with self.db.read() as conn:
            state = self._state(conn)
        if state["candidate"] and tenant_bucket(tenant) < state["percent"]:
            return state["candidate"]
        return state["stable"]

    def promote(self, percent: int, operator: str, reason: str) -> dict:
        with self.db.tx() as conn:
            state = self._state(conn)
            candidate = state["candidate"]
            if candidate is None:
                raise ReleaseError("没有候选版本")
            row = conn.execute(
                "SELECT decision FROM releases WHERE release_id = ?", (candidate,)
            ).fetchone()
            if row["decision"] != READY:
                raise ReleaseError(f"发布门禁未通过，当前结论：{row['decision'] or '未评测'}")
            following = next((s for s in STEPS if s > state["percent"]), None)
            if percent != following:
                raise ReleaseError(f"只能逐级放量，下一级是 {following}%" if following
                                   else "已经全量，请转为稳定版本")
            conn.execute(
                "UPDATE releases SET approved_by = ? WHERE release_id = ?", (operator, candidate)
            )
            conn.execute(
                "UPDATE release_state SET percent = ?, promoted_at = COALESCE(promoted_at, ?)",
                (percent, utc_now()),
            )
            self._log(conn, "PROMOTE", candidate, percent, operator, reason)
        return self.overview()

    def finalize(self, operator: str, reason: str) -> dict:
        """全量观察结束后把候选版本转为稳定版本；在此之前始终可以一步回滚。"""
        with self.db.tx() as conn:
            state = self._state(conn)
            if state["candidate"] is None or state["percent"] != 100:
                raise ReleaseError("候选版本尚未全量")
            conn.execute(
                "UPDATE release_state SET stable = candidate, candidate = NULL,"
                " percent = 0, promoted_at = NULL"
            )
            self._log(conn, "FINALIZE", state["candidate"], 100, operator, reason)
        return self.overview()

    def rollback(self, operator: str, reason: str) -> dict:
        with self.db.tx() as conn:
            self._rollback(conn, operator, reason)
        return self.overview()

    def observe(self) -> bool:
        """每个任务结束后调用；达到回滚条件时立即把新任务切回稳定版本。"""
        with self.db.tx() as conn:
            state = self._state(conn)
            if not state["candidate"] or state["percent"] == 0:
                return False
            health = self._health(conn, state)
            if health["incidents"]:
                reason = "出现安全事件"
            elif (
                health["samples"] >= MIN_SAMPLES
                and health["failed"] / health["samples"] > MAX_FAILURE_RATE
            ):
                reason = f"失败率 {health['failed'] / health['samples']:.1%} 超过 5%"
            else:
                return False
            self._rollback(conn, "system", f"自动回滚：{reason}")
            return True

    # ---- 查询 ----

    def manifest(self, release_id: str) -> dict:
        with self.db.read() as conn:
            return self._manifest(conn, release_id)

    def overview(self) -> dict:
        with self.db.read() as conn:
            state = self._state(conn)
            releases = [
                {**dict(r), "manifest": json.loads(r["manifest"]),
                 "decision_reasons": json.loads(r["decision_reasons"])}
                for r in conn.execute("SELECT * FROM releases ORDER BY created_at DESC LIMIT 20")
            ]
            log = [dict(r) for r in conn.execute(
                "SELECT * FROM release_log ORDER BY id DESC LIMIT 50"
            )]
            health = self._health(conn, state) if state["promoted_at"] else None
            tenants = [r["tenant"] for r in conn.execute(
                "SELECT DISTINCT tenant FROM users WHERE role != 'release_manager' ORDER BY tenant"
            )]
        return {
            **{k: state[k] for k in ("stable", "candidate", "percent", "promoted_at")},
            "next_percent": next((s for s in STEPS if s > state["percent"]), None),
            "health": health, "releases": releases, "log": log,
            "buckets": {tenant: tenant_bucket(tenant) for tenant in tenants},
        }

    # ---- 内部实现 ----

    @staticmethod
    def _state(conn):
        return conn.execute("SELECT * FROM release_state WHERE id = 1").fetchone()

    @staticmethod
    def _manifest(conn, release_id: str) -> dict:
        row = conn.execute(
            "SELECT manifest FROM releases WHERE release_id = ?", (release_id,)
        ).fetchone()
        if row is None:
            raise LookupError("RELEASE_NOT_FOUND")
        return json.loads(row["manifest"])

    @staticmethod
    def _register(conn, manifest: dict) -> str:
        value = digest(manifest)
        release_id = f"rel-{value[:10]}"
        conn.execute(
            "INSERT OR IGNORE INTO releases (release_id, manifest, digest, created_at)"
            " VALUES (?, ?, ?, ?)",
            (release_id, json.dumps(manifest, sort_keys=True, ensure_ascii=False), value,
             utc_now()),
        )
        return release_id

    @staticmethod
    def _health(conn, state) -> dict:
        row = conn.execute(
            "SELECT COUNT(*) AS samples, COALESCE(SUM(state = 'FAILED'), 0) AS failed"
            " FROM tasks WHERE release_id = ? AND created_at >= ?"
            " AND state NOT IN ('QUEUED', 'COLLECTING', 'DRAFTING')",
            (state["candidate"], state["promoted_at"]),
        ).fetchone()
        incidents = conn.execute(
            "SELECT COUNT(*) AS n FROM security_incidents WHERE release_id = ?"
            " AND created_at >= ?", (state["candidate"], state["promoted_at"]),
        ).fetchone()["n"]
        return {**dict(row), "incidents": incidents}

    def _rollback(self, conn, operator: str, reason: str) -> None:
        state = self._state(conn)
        if not state["candidate"] or state["percent"] == 0:
            raise ReleaseError("没有正在灰度的候选版本")
        conn.execute("UPDATE release_state SET percent = 0, promoted_at = NULL")
        # 回滚后原门禁结论作废，必须重新评测才能再次放量
        conn.execute(
            "UPDATE releases SET decision = 'BLOCK', decision_reasons = ? WHERE release_id = ?",
            (json.dumps([reason], ensure_ascii=False), state["candidate"]),
        )
        self._log(conn, "ROLLBACK", state["candidate"], 0, operator, reason)

    @staticmethod
    def _log(conn, action, release_id, percent, operator, reason) -> None:
        conn.execute(
            "INSERT INTO release_log (action, release_id, percent, operator, reason, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (action, release_id, percent, operator, reason, utc_now()),
        )
