"""企业数据适配器：把监控、日志、变更、知识库、工单统一转换成证据草稿。

对应课程：第 50 课（只读连接、参数绑定、查询时限）、第 51 课（业务 API）、第 80 课（适配器与证据）。
租户永远来自可信身份 identity.tenant；模型只能提供 service_id 与关键词。
"""

import json
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from opsagent.domain import Identity, TransientError
from opsagent.rag import store as kb
from opsagent.rag.embedding import cosine, embed
from opsagent.tools.registry import Tool, ToolRegistry

STALE_AFTER_MINUTES = 15
ABNORMAL_LOG_COUNT = 50
QUERY_TIMEOUT_SECONDS = 2


def _ago(minutes: float) -> str:
    moment = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    return moment.isoformat(timespec="seconds")


def _num(value: float) -> str:
    return f"{value:g}"


class OpsData:
    def __init__(self, path: Path):
        self.path = Path(path)

    def _query(self, sql: str, params: tuple) -> list[sqlite3.Row]:
        with closing(self._connect()) as conn:
            return conn.execute(sql, params).fetchall()

    def _connect(self) -> sqlite3.Connection:
        uri = self.path.resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=2)
        conn.row_factory = sqlite3.Row
        deadline = time.monotonic() + QUERY_TIMEOUT_SECONDS
        conn.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)
        return conn

    # ---- 服务目录（由程序使用，不是模型工具） ----

    def service_profile(self, tenant: str, service: str) -> dict | None:
        rows = self._query(
            "SELECT service, label, kind, depends_on FROM services"
            " WHERE tenant = ? AND service = ?",
            (tenant, service),
        )
        if not rows:
            return None
        return {**dict(rows[0]), "depends_on": json.loads(rows[0]["depends_on"])}

    def kb_version(self) -> str:
        with closing(self._connect()) as conn:
            return kb.snapshot_version(conn)

    # ---- 只读工具 ----

    def metrics(self, identity: Identity, service_id: str) -> list[dict]:
        fault = self._query(
            "SELECT monitor_fault FROM services WHERE tenant = ? AND service = ?",
            (identity.tenant, service_id),
        )
        if fault and fault[0]["monitor_fault"] == "timeout":
            raise TransientError("monitoring api timeout")
        rows = self._query(
            "SELECT * FROM metrics WHERE tenant = ? AND service = ? ORDER BY rowid",
            (identity.tenant, service_id),
        )
        drafts = []
        for r in rows:
            high = r["direction"] == "high"
            abnormal = r["value"] >= r["threshold"] if high else r["value"] <= r["threshold"]
            stale = r["age_minutes"] > STALE_AFTER_MINUTES
            unit = r["unit"]
            text = (
                f"{service_id} {r['label']} {_num(r['value'])}{unit}"
                f"（基线 {_num(r['baseline'])}{unit}，告警阈值 {_num(r['threshold'])}{unit}）"
            )
            if stale:
                text += f"［数据采集于 {r['age_minutes']} 分钟前，已过期］"
            drafts.append({
                "tenant": r["tenant"], "source": "metrics", "origin": f"monitor/{r['metric']}",
                "observed_at": _ago(r["age_minutes"]), "text": text,
                "signal": "abnormal" if abnormal else "normal", "stale": stale,
            })
        return drafts

    def logs(self, identity: Identity, service_id: str) -> list[dict]:
        rows = self._query(
            "SELECT * FROM logs WHERE tenant = ? AND service = ? ORDER BY count DESC LIMIT 5",
            (identity.tenant, service_id),
        )
        return [{
            "tenant": r["tenant"], "source": "logs", "origin": f"logs/{r['level']}",
            "observed_at": _ago(r["age_minutes"]),
            "text": f"{service_id} 近 10 分钟 {r['level']} 日志 {r['count']} 条：{r['message']}",
            "signal": (
                "abnormal" if r["level"] == "ERROR" and r["count"] >= ABNORMAL_LOG_COUNT
                else "neutral"
            ),
        } for r in rows]

    def changes(self, identity: Identity, service_id: str) -> list[dict]:
        rows = self._query(
            "SELECT * FROM changes WHERE tenant = ? AND service = ?"
            " ORDER BY age_minutes LIMIT 3",
            (identity.tenant, service_id),
        )
        return [{
            "tenant": r["tenant"], "source": "changes", "origin": r["change_id"],
            "observed_at": _ago(r["age_minutes"]),
            "text": f"{service_id} 变更 {r['change_id']}（{r['age_minutes']} 分钟前）：{r['summary']}",
            "signal": "neutral",
        } for r in rows]

    def runbooks(self, identity: Identity, service_id: str, query: str) -> list[dict]:
        with closing(self._connect()) as conn:
            hits = kb.retrieve(
                conn, tenant=identity.tenant, service=service_id, query=query
            )
        return [{
            "tenant": h["tenant"], "source": "runbook", "origin": h["origin"],
            "observed_at": _ago(0), "text": h["text"], "signal": "reference",
        } for h in hits]

    def tickets(self, identity: Identity, service_id: str, query: str) -> list[dict]:
        # 只选需要的列：联系电话等敏感列从源头就不取（第 59 课）。
        rows = self._query(
            "SELECT tenant, ticket_id, title, root_cause, resolution, age_days FROM tickets"
            " WHERE tenant = ? AND service = ?",
            (identity.tenant, service_id),
        )
        vector = embed(query)
        ranked = sorted(
            rows, key=lambda r: (-cosine(vector, embed(r["title"])), r["age_days"])
        )
        return [{
            "tenant": r["tenant"], "source": "ticket", "origin": r["ticket_id"],
            "observed_at": _ago(r["age_days"] * 1440),
            "text": (
                f"历史工单 {r['ticket_id']}「{r['title']}」：当时根因为{r['root_cause']}；"
                f"处理方式为{r['resolution']}"
            ),
            "signal": "reference",
        } for r in ranked[:3]]


def _schema(**properties) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


_SERVICE = {"type": "string", "minLength": 1, "maxLength": 64, "description": "服务 ID"}
_QUERY = {
    "type": "string", "minLength": 1, "maxLength": 80,
    "description": "故障现象关键词，例如日志中的异常信息",
}


def build_registry(data: OpsData) -> ToolRegistry:
    registry = ToolRegistry()
    for tool in (
        Tool("get_service_metrics", "查询某个服务当前的监控指标、基线与告警阈值。只读。",
             _schema(service_id=_SERVICE), data.metrics),
        Tool("get_error_logs", "查询某个服务近 10 分钟的错误日志汇总。只读。",
             _schema(service_id=_SERVICE), data.logs),
        Tool("get_recent_changes", "查询某个服务最近的发布与配置变更记录。只读。",
             _schema(service_id=_SERVICE), data.changes),
        Tool("search_runbooks", "按故障现象检索故障处理手册。只能提供排查方法，不代表当前事实。",
             _schema(service_id=_SERVICE, query=_QUERY), data.runbooks, cacheable=True),
        Tool("get_ticket_history", "查询某个服务的相似历史工单。历史根因不等于当前根因。",
             _schema(service_id=_SERVICE, query=_QUERY), data.tickets),
    ):
        registry.register(tool)
    return registry
