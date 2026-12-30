"""Trace / Span 记录。

对应课程：第 26 课、第 67 课。只记录错误类型，不记录异常正文，避免泄露敏感内容。
"""

import json
import time
import uuid
from contextlib import contextmanager

from opsagent.db import Database
from opsagent.domain import utc_now


class Tracer:
    def __init__(self, db: Database):
        self.db = db

    @contextmanager
    def span(self, trace_id: str, name: str, parent: str | None = None, **attrs):
        """yield (span_id, attrs)，执行过程中可以继续往 attrs 补充字段。"""
        span_id = uuid.uuid4().hex[:16]
        started_at, start = utc_now(), time.perf_counter()
        status, error = "ok", None
        try:
            yield span_id, attrs
        except BaseException as exc:
            status, error = "error", type(exc).__name__
            raise
        finally:
            with self.db.tx() as conn:
                conn.execute(
                    "INSERT INTO spans VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        span_id, trace_id, parent, name, status, error, started_at,
                        round((time.perf_counter() - start) * 1000, 2),
                        json.dumps(attrs, ensure_ascii=False, default=str),
                    ),
                )

    def list(self, trace_id: str) -> list[dict]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM spans WHERE trace_id = ? ORDER BY started_at, rowid",
                (trace_id,),
            ).fetchall()
        return [{**dict(row), "attrs": json.loads(row["attrs"])} for row in rows]
