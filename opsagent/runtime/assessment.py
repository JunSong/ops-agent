"""证据评估：是否充分、是否冲突、置信度上限。全部由程序判定，不采信模型自述。

对应课程：第 34 课（证据不足应拒绝下结论）、第 80 课（冲突与缺口必须披露）。
"""

SOURCE_LABELS = {
    "get_service_metrics": "监控指标",
    "get_error_logs": "错误日志",
    "get_recent_changes": "变更记录",
    "search_runbooks": "故障手册",
    "get_ticket_history": "历史工单",
}


def is_valid_anomaly(item: dict) -> bool:
    return item["signal"] == "abnormal" and not item["stale"]


def is_sufficient(evidence: list[dict]) -> bool:
    return any(is_valid_anomaly(e) for e in evidence)


def find_conflicts(evidence: list[dict]) -> list[str]:
    """同一服务错误率正常，但错误日志异常：两个来源互相矛盾。"""
    conflicts = []
    for service in dict.fromkeys(e["service"] for e in evidence):
        own = [e for e in evidence if e["service"] == service and not e["stale"]]
        normal_rate = next(
            (e for e in own if e["origin"] == "monitor/error_rate" and e["signal"] == "normal"),
            None,
        )
        bad_log = next(
            (e for e in own if e["source"] == "logs" and e["signal"] == "abnormal"), None
        )
        if normal_rate and bad_log:
            conflicts.append(
                f"{service} 的错误率指标正常（{normal_rate['id']}），"
                f"但错误日志异常（{bad_log['id']}），两者不一致，需要人工核对口径"
            )
    return conflicts


def find_gaps(calls: list[dict], evidence: list[dict]) -> list[str]:
    """数据源不可用、数据过期都要说清楚：不可用不等于正常。"""
    gaps = [
        f"{c['arguments']['service_id']} 的{SOURCE_LABELS[c['tool']]}暂时不可用，未能纳入分析"
        for c in calls if c["status"] == "unavailable"
    ]
    gaps += [
        f"{service} 的监控数据已过期，不能代表当前状态"
        for service in dict.fromkeys(e["service"] for e in evidence if e["stale"])
    ]
    return list(dict.fromkeys(gaps))


def confidence_cap(conflicts: list[str], gaps: list[str]) -> str:
    if conflicts:
        return "low"
    return "medium" if gaps else "high"


def missing_info_reason(gaps: list[str]) -> str:
    detail = "；".join(gaps) if gaps else "已查询的指标与日志均未发现异常"
    return f"证据不足，未生成结论。{detail}。请补充故障发生时间、影响范围或具体报错信息。"
