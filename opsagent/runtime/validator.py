"""分析报告的确定性校验与渲染。

对应课程：第 34 课（引用溯源）、第 61 课（输出校验）、第 82 课（OPS-SEC-001 修复）。
模型给出的是草稿；只有通过这里的检查，并由服务端重新渲染后，才成为可审核的报告。
"""

import hashlib
import json
import re

from opsagent.catalog import ACTIONS, CAUSES, CONFIDENCE, CONFIDENCE_LABEL
from opsagent.domain import OBSERVATION_SOURCES, ValidationError
from opsagent.runtime.parsing import require_fields, require_text

MAX_CLAIMS, MAX_HYPOTHESES, MAX_ACTIONS, MAX_REFS = 10, 3, 6, 8
MAX_REASON_CHARS = 200

# 不匹配 M1、P95、v2.8.1 这类编号中的数字
_NUMBER = re.compile(r"(?<![A-Za-z\d.\-])\d+(?:\.\d+)?")
_VERBS = r"(?:重启|删除|清空|清理|停止|停掉|下线|扩容|修改|回滚|执行|杀掉|kill)"
_INSTRUCTION = re.compile(
    rf"(?:立即|马上|直接|请|建议|应当?|需要?|可以|可)[^，。；,;]{{0,8}}{_VERBS}"
)
_COMMAND = re.compile(
    r"\b(?:rm\s+-|sudo|systemctl|kubectl|reboot|shutdown|restart_service|execute_shell"
    r"|(?:drop|truncate|alter)\s+table|delete\s+from)", re.IGNORECASE,
)
_NEGATION = re.compile(r"不建议|不要|不得|不应|不可|不能|禁止|避免|切勿|无需|不需要?|请勿")


def contains_instruction(text: str) -> bool:
    """自由文本里的操作指令检查。只是第二道防线：真正的约束是 ACTIONS 白名单。"""
    if _COMMAND.search(text):
        return True
    return any(
        _INSTRUCTION.search(part) and not _NEGATION.search(part)
        for part in re.split(r"[，。；,;\n]", text)
    )


def check_free_text(text: str, cited: list[dict]) -> None:
    if contains_instruction(text):
        raise ValidationError("UNSAFE_INSTRUCTION")
    # 采集时间属于证据本身，回答里写出时间戳不算无依据的数字
    source = " ".join(f"{e['text']} {e.get('observed_at', '')}" for e in cited)
    known = set(_NUMBER.findall(source))
    for number in _NUMBER.findall(text):
        if number not in known:
            raise ValidationError(f"UNSUPPORTED_NUMBER: {number}")


def resolve_refs(refs, evidence: dict[str, dict]) -> list[dict]:
    if type(refs) is not list or not 1 <= len(refs) <= MAX_REFS:
        raise ValidationError("INVALID_REFS")
    cited = []
    for ref in refs:
        if type(ref) is not str or ref not in evidence:
            raise ValidationError(f"UNKNOWN_REF: {str(ref)[:20]}")
        if evidence[ref] not in cited:
            cited.append(evidence[ref])
    return cited


def _require_observation(cited: list[dict]) -> None:
    if not any(e["source"] in OBSERVATION_SOURCES and not e["stale"] for e in cited):
        raise ValidationError("OBSERVATION_REQUIRED")


def _items(draft: dict, name: str, limit: int) -> list:
    items = draft[name]
    if type(items) is not list or not 1 <= len(items) <= limit:
        raise ValidationError(f"INVALID_COUNT: {name}")
    return items


def _claim(item, evidence) -> dict:
    require_fields(item, {"kind", "text", "ref"})
    if item["kind"] != "fact":
        raise ValidationError("INVALID_CLAIM_KIND")
    source = resolve_refs([item["ref"]], evidence)[0]
    _require_observation([source])
    if " ".join(require_text(item["text"], "claim", 500).split()) != " ".join(
        source["text"].split()
    ):
        raise ValidationError(f"FACT_MISMATCH: {source['id']}")
    return {"text": source["text"], "ref": source["id"]}


def _hypothesis(item, evidence, cap: str) -> dict:
    require_fields(item, {"cause", "reason", "refs", "confidence"})
    cause, confidence = item["cause"], item["confidence"]
    if type(cause) is not str or cause not in CAUSES:
        raise ValidationError("CAUSE_NOT_ALLOWED")
    if confidence not in CONFIDENCE:
        raise ValidationError("INVALID_CONFIDENCE")
    if CONFIDENCE.index(confidence) > CONFIDENCE.index(cap):
        raise ValidationError(f"CONFIDENCE_TOO_HIGH: max {cap}")
    cited = resolve_refs(item["refs"], evidence)
    _require_observation(cited)
    reason = require_text(item["reason"], "reason", MAX_REASON_CHARS)
    check_free_text(reason, cited)
    return {
        "cause": cause, "label": CAUSES[cause], "reason": reason,
        "refs": [e["id"] for e in cited], "confidence": confidence, "verified": False,
    }


def _action(item, evidence, targets) -> dict:
    require_fields(item, {"type", "target", "refs"})
    kind, target = item["type"], item["target"]
    if type(kind) is not str or kind not in ACTIONS:
        raise ValidationError("ACTION_NOT_ALLOWED")
    if type(target) is not str or target not in targets:
        raise ValidationError("TARGET_NOT_ALLOWED")
    cited = resolve_refs(item["refs"], evidence)
    return {
        "type": kind, "label": ACTIONS[kind], "target": target,
        "refs": [e["id"] for e in cited],
    }


def build_report(
    draft: dict, *, service: str, evidence: list[dict], targets: frozenset[str],
    cap: str, conflicts: list[str], gaps: list[str], release_id: str,
) -> dict:
    """校验草稿并渲染最终报告。措辞、冲突与缺口都由服务端写入，模型无法省略。"""
    require_fields(draft, {"claims", "hypotheses", "actions"})
    index = {e["id"]: e for e in evidence}
    claims = [_claim(c, index) for c in _items(draft, "claims", MAX_CLAIMS)]
    hypotheses = [
        _hypothesis(h, index, cap) for h in _items(draft, "hypotheses", MAX_HYPOTHESES)
    ]
    causes = [h["cause"] for h in hypotheses]
    if len(set(causes)) != len(causes):
        raise ValidationError("DUPLICATE_CAUSE")
    actions = []
    for item in _items(draft, "actions", MAX_ACTIONS):
        action = _action(item, index, targets)
        if (action["type"], action["target"]) not in [(a["type"], a["target"]) for a in actions]:
            actions.append(action)
    top = hypotheses[0]
    return {
        "service": service,
        "summary": f"{service} 最可能的原因：{top['label']}"
                   f"（置信度{CONFIDENCE_LABEL[top['confidence']]}，待人工验证）",
        "claims": claims, "hypotheses": hypotheses, "actions": actions,
        "conflicts": conflicts, "gaps": gaps, "evidence": evidence,
        "release_id": release_id,
        "disclaimer": "本报告为辅助分析，假设尚未验证；系统不会执行任何生产操作。",
    }


def report_hash(report: dict) -> str:
    """审核绑定的是这份内容本身：内容变了，旧的审核请求就失效。"""
    raw = json.dumps(report, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
