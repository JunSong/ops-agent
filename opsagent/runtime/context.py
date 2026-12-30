"""上下文构建：决定模型每一步看到什么。

对应课程：第 36 课（短期记忆与滑动窗口）、第 38 课（上下文压缩）。
原则：异常观测必须保留；超出预算时先丢弃参考资料；丢弃了什么要告诉模型。
"""

from opsagent.model.client import estimate_tokens

EVIDENCE_TOKEN_BUDGET = 6_000
HISTORY_TURNS = 4
_FIELDS = ("id", "source", "service", "origin", "observed_at", "text", "signal", "stale")


def _priority(item: dict) -> int:
    if item["signal"] == "abnormal" and not item["stale"]:
        return 0
    if item["source"] == "changes":
        return 1
    return 3 if item["signal"] == "reference" else 2


def fit_evidence(evidence: list[dict], budget: int = EVIDENCE_TOKEN_BUDGET) -> tuple[list, int]:
    """返回 (按原顺序保留的证据, 被省略的条数)。"""
    kept, used = set(), 0
    for index, item in sorted(enumerate(evidence), key=lambda p: (_priority(p[1]), p[0])):
        cost = estimate_tokens(item["text"]) + 40
        if used + cost > budget:
            continue
        kept.add(index)
        used += cost
    view = [{k: e[k] for k in _FIELDS} for i, e in enumerate(evidence) if i in kept]
    return view, len(evidence) - len(view)


def task_view(task: dict, profile: dict, supplements: list[str]) -> dict:
    return {
        "service": task["service"], "label": profile["label"], "kind": profile["kind"],
        "depends_on": profile["depends_on"], "description": task["description"],
        "supplements": supplements,
    }


def recent_history(messages: list[dict], turns: int = HISTORY_TURNS) -> list[dict]:
    return [{"role": m["role"], "content": m["content"]} for m in messages[-turns * 2:]]
