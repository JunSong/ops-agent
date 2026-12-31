"""模型 JSON 输出的严格解析。

对应课程：第 05 课（结构化输出）、第 61 课（大小限制、重复键、非法常量）。
"""

import json
import re

from opsagent.domain import ValidationError

MAX_OUTPUT_CHARS = 20_000
_FENCE = re.compile(r"\A\s*```(?:json)?\s*\n(.*?)\n?\s*```\s*\Z", re.DOTALL)
# 部分推理模型（如 MiniMax M2 系列）会在答案前输出思考过程
_THINK = re.compile(r"\A\s*<think>.*?</think>", re.DOTALL)


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValidationError(f"DUPLICATE_KEY: {key[:40]}")
        result[key] = value
    return result


def _no_constant(name):
    raise ValidationError(f"INVALID_CONSTANT: {name}")


def parse_object(text: str) -> dict:
    """只接受一个 JSON 对象；只容忍开头的思考段，以及整体包在一个代码围栏里。"""
    if len(text) > MAX_OUTPUT_CHARS:
        raise ValidationError("OUTPUT_TOO_LARGE")
    text = _THINK.sub("", text, count=1)
    fenced = _FENCE.match(text)
    try:
        value = json.loads(
            fenced.group(1) if fenced else text,
            object_pairs_hook=_unique, parse_constant=_no_constant,
        )
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ValidationError("INVALID_JSON") from exc
    if type(value) is not dict:
        raise ValidationError("NOT_AN_OBJECT")
    return value


def require_fields(value, required: set[str], optional: frozenset[str] = frozenset()) -> dict:
    if type(value) is not dict:
        raise ValidationError("NOT_AN_OBJECT")
    if missing := required - set(value):
        raise ValidationError(f"MISSING_FIELD: {sorted(missing)[0]}")
    if extra := set(value) - required - optional:
        raise ValidationError(f"UNEXPECTED_FIELD: {sorted(extra)[0][:40]}")
    return value


def require_text(value, name: str, limit: int) -> str:
    if type(value) is not str or not 1 <= len(value.strip()) <= limit:
        raise ValidationError(f"INVALID_TEXT: {name}")
    return value.strip()
