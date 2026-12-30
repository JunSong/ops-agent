"""文档分块：优先在自然边界切分，保留重叠与原文位置。

对应课程：第 31 课。相同文档、位置、内容得到相同 chunk_id，便于引用溯源。
"""

import hashlib
from dataclasses import dataclass


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    start: int
    end: int
    text: str


def chunk_text(text: str, document_id: str, size: int = 220, overlap: int = 30) -> list[Chunk]:
    if size <= 0 or not 0 <= overlap < size:
        raise ValueError("invalid chunk parameters")
    chunks: list[Chunk] = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            lower = max(start + size // 2, start + overlap + 1)
            for sep in ("\n\n", "\n", "。", "；"):
                pos = text.rfind(sep, lower, end)
                if pos != -1:
                    end = pos + len(sep)
                    break
        content = text[start:end]
        raw = repr((document_id, start, end, content)).encode("utf-8")
        chunks.append(Chunk(hashlib.sha256(raw).hexdigest()[:16], start, end, content))
        if end == len(text):
            break
        start = max(start + 1, end - overlap)
    return chunks
