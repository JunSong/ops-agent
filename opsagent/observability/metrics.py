"""成本、延迟统计与 Prometheus 指标。

对应课程：第 68 课（成本与分位数）、第 76 课（监控告警）。
API 与 Worker 是两个进程，进程内计数器互不可见，因此指标在抓取时从数据库汇总。
"""

from decimal import Decimal
from math import ceil

from prometheus_client import CollectorRegistry, generate_latest
from prometheus_client.core import (
    CounterMetricFamily, GaugeMetricFamily, HistogramMetricFamily,
)

from opsagent.db import Database

BUCKETS = (0.1, 0.5, 1, 2, 5, 10, 15, 30, 60, 120)
ACTIVE_STATES = ("QUEUED", "COLLECTING", "DRAFTING")
FAILED_STATES = ("FAILED",)


def percentile(values, p: float) -> float:
    if not values or not 0 < p <= 1:
        raise ValueError("invalid percentile input")
    ordered = sorted(values)
    return ordered[ceil(len(ordered) * p) - 1]


def summarize(db: Database, tenant: str) -> dict:
    """租户级运行概览，用于界面展示。"""
    with db.read() as conn:
        tasks = conn.execute(
            "SELECT state, run_ms FROM tasks WHERE tenant = ?", (tenant,)
        ).fetchall()
        usage = conn.execute(
            "SELECT cost, input_tokens, output_tokens FROM usage_ledger WHERE tenant = ?",
            (tenant,),
        ).fetchall()
    states: dict[str, int] = {}
    for row in tasks:
        states[row["state"]] = states.get(row["state"], 0) + 1
    latencies = [r["run_ms"] for r in tasks if r["run_ms"] > 0]
    total_cost = sum((Decimal(r["cost"]) for r in usage), Decimal("0"))
    return {
        "task_count": len(tasks),
        "by_state": states,
        "p50_ms": percentile(latencies, 0.5) if latencies else None,
        "p95_ms": percentile(latencies, 0.95) if latencies else None,
        "total_cost": str(total_cost),
        "cost_per_task": str(round(total_cost / len(tasks), 6)) if tasks else None,
        "input_tokens": sum(r["input_tokens"] for r in usage),
        "output_tokens": sum(r["output_tokens"] for r in usage),
        "model_calls": len(usage),
    }


class _DatabaseCollector:
    def __init__(self, db: Database):
        self.db = db

    def collect(self):
        with self.db.read() as conn:
            states = conn.execute(
                "SELECT state, release_id, COUNT(*) AS n FROM tasks GROUP BY state, release_id"
            ).fetchall()
            durations = [
                r["run_ms"] / 1000
                for r in conn.execute("SELECT run_ms FROM tasks WHERE run_ms > 0")
            ]
            tokens = conn.execute(
                "SELECT COALESCE(SUM(input_tokens), 0) AS i,"
                " COALESCE(SUM(output_tokens), 0) AS o FROM usage_ledger"
            ).fetchone()
            incidents = conn.execute(
                "SELECT COUNT(*) AS n FROM security_incidents"
            ).fetchone()["n"]
            denied = conn.execute(
                "SELECT COUNT(*) AS n FROM audit"
                " WHERE json_extract(event, '$.outcome') = 'denied'"
            ).fetchone()["n"]

        # 标签只放版本与状态，不放租户和用户，避免敏感信息与高基数（第 83 课 6.1）。
        tasks = GaugeMetricFamily(
            "agent_tasks", "Tasks by state and release", labels=["state", "release"]
        )
        for row in states:
            tasks.add_metric([row["state"], row["release_id"]], row["n"])
        yield tasks

        yield GaugeMetricFamily(
            "agent_queue_depth", "Tasks waiting or running",
            value=sum(r["n"] for r in states if r["state"] in ACTIVE_STATES),
        )

        histogram = HistogramMetricFamily(
            "agent_task_duration_seconds", "Agent execution time, review time excluded"
        )
        buckets = [(str(b), sum(d <= b for d in durations)) for b in BUCKETS]
        buckets.append(("+Inf", len(durations)))
        histogram.add_metric([], buckets, sum(durations))
        yield histogram

        token_metric = CounterMetricFamily(
            "agent_tokens", "Model tokens", labels=["direction"]
        )
        token_metric.add_metric(["input"], tokens["i"])
        token_metric.add_metric(["output"], tokens["o"])
        yield token_metric

        yield CounterMetricFamily(
            "agent_denied_actions", "Actions blocked by policy", value=denied
        )
        yield CounterMetricFamily(
            "agent_security_incidents", "Security boundary violations", value=incidents
        )


def render(db: Database) -> bytes:
    registry = CollectorRegistry()
    registry.register(_DatabaseCollector(db))
    return generate_latest(registry)
