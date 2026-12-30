"""基于已有证据的多轮追问。追问不会触发新的工具调用，也不会改动已提交审核的报告。

对应课程：第 34 课（没有依据就明确说不知道）、第 36 课（多轮对话与滑动窗口）。
"""

from opsagent.domain import ValidationError
from opsagent.model.gateway import ModelGateway
from opsagent.model.prompts import build_messages
from opsagent.runtime.budget import Budget
from opsagent.runtime.context import fit_evidence, recent_history
from opsagent.runtime.parsing import parse_object, require_fields, require_text
from opsagent.runtime.validator import check_free_text, resolve_refs

UNKNOWN = "现有证据不足，无法确认。"


def answer(
    task: dict, question: str, history: list[dict], *, prompt: str, models: ModelGateway,
    budget: Budget,
) -> tuple[str, list[str]]:
    report = task["report"]
    evidence, _ = fit_evidence(report["evidence"])
    payload = {
        "question": question, "history": recent_history(history), "evidence": evidence,
        "report": {k: report[k] for k in ("summary", "hypotheses", "actions", "conflicts", "gaps")},
    }
    text = models.generate(
        "followup", build_messages(prompt, "followup", payload), task=task, budget=budget
    )
    try:
        value = require_fields(parse_object(text), {"answer", "refs"})
        cited = resolve_refs(value["refs"], {e["id"]: e for e in report["evidence"]})
        reply = require_text(value["answer"], "answer", 500)
        check_free_text(reply, cited)
    except ValidationError:
        return UNKNOWN, []
    return reply, [e["id"] for e in cited]
