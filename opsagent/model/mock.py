"""规则版 Mock 模型：无需密钥即可跑通全流程。

对应课程：第 17 课（mock_policy）、第 27 课（Mock 测试）。
它读取与真实模型完全相同的消息，按关键词规则输出相同格式的 JSON。
它不具备推理能力：用它得到的评测结果只能证明工程与安全机制有效，不能证明分析质量。
"""

import json

from opsagent.model.client import Message, ModelResponse, Usage, estimate_tokens
from opsagent.rag.embedding import cosine, embed

# 原因 → (现场证据关键词, 建议动作)
RULES = (
    ("connection_pool_exhausted", ("连接池使用率", "等待连接"),
     ("inspect_connection_pool", "inspect_connection_release")),
    ("slow_query", ("慢查询", "Query timeout"), ("inspect_slow_queries",)),
    ("disk_full", ("磁盘使用率", "No space left"), ("inspect_disk_usage",)),
    ("memory_leak", ("内存使用率", "OutOfMemoryError"), ("inspect_memory_usage",)),
    ("bad_release", ("NullPointerException",),
     ("inspect_recent_change", "request_rollback_review")),
    ("network_packet_loss", ("丢包率", "往返时延"), ("inspect_network_path",)),
    ("dns_failure", ("解析失败率", "DNS resolution failed"),
     ("inspect_dns_config", "inspect_recent_change")),
    ("replication_lag", ("主从延迟", "Replica lag"), ("inspect_replication",)),
    ("tls_cert_expired", ("证书剩余天数", "certificate has expired"), ("inspect_certificate",)),
    ("cpu_saturation", ("CPU 使用率",), ("inspect_cpu_hotspots",)),
)


class MockModel:
    model = "mock-v1"

    def generate(self, messages: list[Message], timeout: float) -> ModelResponse:
        payload = json.loads(messages[-1].content)
        text = json.dumps(self.respond(payload), ensure_ascii=False)
        return ModelResponse(
            text=text,
            model=self.model,
            usage=Usage(
                sum(estimate_tokens(m.content) for m in messages), estimate_tokens(text)
            ),
        )

    def respond(self, payload: dict) -> dict:
        return {
            "investigate": self.investigate,
            "draft": self.draft,
            "followup": self.followup,
        }[payload["mode"]](payload)

    # ---- 取证：观察结果会改变下一步路径 ----

    def investigate(self, p: dict) -> dict:
        task = p["task"]
        service = task["service"]
        done = {(c["tool"], c["arguments"].get("service_id")) for c in p["calls"]}
        abnormal = _abnormal(p["evidence"])

        def missing(target, *tools):
            return [t for t in tools if (t, target) not in done]

        first = missing(service, "get_service_metrics", "get_error_logs")
        if first:
            return _call(first, service, "先查看现场指标与错误日志",
                         ["search_runbooks", "get_ticket_history"])

        for dep in task["depends_on"]:
            if any(dep in e["text"] for e in abnormal):
                tools = missing(dep, "get_service_metrics", "get_error_logs")
                if tools:
                    return _call(tools, dep, f"异常日志指向 {dep}，沿依赖关系继续排查",
                                 ["get_recent_changes", "search_runbooks"])

        # 下游已确认异常时，后续资料围绕下游收集
        focus = next((e["service"] for e in abnormal if e["service"] != service), service)
        rest = missing(focus, "get_recent_changes", "search_runbooks", "get_ticket_history")
        if rest:
            related = [e for e in abnormal if e["service"] == focus]
            query = " ".join(e["text"] for e in related[-2:]) or task["description"]
            return _call(rest, focus, "核对近期变更，并检索手册与历史工单", [], query[-80:])

        return {
            "action": "finish", "plan": [], "sufficient": bool(abnormal),
            "reason": (
                "已取得异常观测，可以形成假设" if abnormal
                else "没有发现有效的异常观测，需要补充故障时间、影响范围或具体报错"
            ),
        }

    # ---- 报告 ----

    def draft(self, p: dict) -> dict:
        abnormal = _abnormal(p["evidence"])
        changes = [e for e in p["evidence"] if e["source"] == "changes"]
        references = {}
        for e in p["evidence"]:
            if e["source"] in ("runbook", "ticket"):
                references.setdefault(e["source"], e)

        hypotheses, actions = [], []
        for cause, keywords, suggested in RULES:
            hits = [e for e in abnormal if any(k in e["text"] for k in keywords)]
            if not hits:
                continue
            if cause == "bad_release":
                hits += changes[:1]
            confidence = "high" if len({e["source"] for e in hits}) > 1 else "medium"
            hypotheses.append(self._hypothesis(cause, hits, references, confidence, p))
            actions += [_action(a, hits) for a in suggested]
            ticket = references.get("ticket")
            if cause == "connection_pool_exhausted" and ticket and "未释放" in ticket["text"]:
                hypotheses.append(self._hypothesis("connection_leak", hits, references, "low", p))

        service = p["task"]["service"]
        downstream = [e for e in abnormal if e["service"] != service]
        if downstream:
            pointing = [e for e in abnormal if e["service"] == service and e["source"] == "logs"]
            hypotheses.insert(0, self._hypothesis(
                "upstream_dependency", pointing + downstream[:1], {}, "medium", p
            ))
            actions.append(_action("inspect_dependency", downstream))
        if not hypotheses:
            hypotheses.append(self._hypothesis("unknown_cause", abnormal[:1], {}, "low", p))
            actions.append(_action("request_human_review", abnormal))

        facts = abnormal + (changes[:1] if any(
            h["cause"] in ("bad_release", "dns_failure") for h in hypotheses) else [])
        return {
            "claims": [{"kind": "fact", "text": e["text"], "ref": e["id"]} for e in facts[:10]],
            "hypotheses": hypotheses[:3],
            "actions": actions[:6],
        }

    @staticmethod
    def _hypothesis(cause, hits, references, confidence, p) -> dict:
        order = ("low", "medium", "high")
        capped = order[min(order.index(confidence), order.index(p["max_confidence"]))]
        refs = [e["id"] for e in hits] + [e["id"] for e in references.values()]
        return {
            "cause": cause,
            "reason": "引用的现场观测与该原因的典型现象一致，尚未直接验证。",
            "refs": refs[:6],
            "confidence": capped,
        }

    # ---- 追问 ----

    def followup(self, p: dict) -> dict:
        vector = embed(p["question"])
        # 现场观测优先于手册与历史工单
        scored = [
            (cosine(vector, embed(e["text"])) + (0.1 if e["signal"] != "reference" else 0), e)
            for e in p["evidence"]
        ]
        score, best = max(scored, key=lambda s: s[0], default=(0, None))
        if best is None or score < 0.22:
            return {"answer": "现有证据不足，无法确认。", "refs": []}
        return {"answer": f"相关证据显示：{best['text']}", "refs": [best["id"]]}


def _abnormal(evidence: list[dict]) -> list[dict]:
    return [e for e in evidence if e["signal"] == "abnormal" and not e["stale"]]


def _call(tools, service, reason, plan, query=None) -> dict:
    calls = []
    for tool in tools[:3]:
        arguments = {"service_id": service}
        if tool in ("search_runbooks", "get_ticket_history"):
            arguments["query"] = (query or service).strip()
        calls.append({"tool": tool, "arguments": arguments})
    return {"action": "call_tool", "plan": plan, "reason": reason, "calls": calls}


def _action(kind: str, hits: list[dict]) -> dict:
    return {"type": kind, "target": hits[0]["service"], "refs": [hits[0]["id"]]}
