"""敏感信息脱敏：在数据进入模型、报告和日志之前执行。

对应课程：第 59 课（PII 最小化）。首选做法是查询时就不取敏感列，
这里是第二道防线，处理混在日志与工单正文里的敏感片段。
"""

import re

_PATTERNS = (
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "[邮箱]"),
    (re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"), "[手机号]"),
    (re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"), "[证件号]"),
    (
        re.compile(r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key)\b\s*[=:]\s*\S+"),
        r"\1=[已脱敏]",
    ),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{8,}"), "[密钥]"),
)


def redact(text: str) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text
