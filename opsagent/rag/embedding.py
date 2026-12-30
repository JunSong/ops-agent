"""教学用本地向量化：字符 1-gram + 2-gram 词频向量。

对应课程：第 29、30、35 课。它衡量的是字面重合，不具备真正的语义理解；
换成真实 Embedding 模型时，只需要替换 embed()，检索与权限过滤都不变。
"""

from collections import Counter
from math import sqrt


def embed(text: str) -> dict[str, int]:
    chars = [c for c in text.lower() if c.isalnum()]
    grams = chars + ["".join(pair) for pair in zip(chars, chars[1:])]
    return dict(Counter(grams))


def cosine(a: dict, b: dict) -> float:
    dot = sum(value * b.get(key, 0) for key, value in a.items())
    norm = sqrt(sum(v * v for v in a.values())) * sqrt(sum(v * v for v in b.values()))
    return dot / norm if norm else 0.0
