"""知识库入库与检索：先按租户、版本、服务范围过滤，再计算相似度。

对应课程：第 32 课（向量存储）、第 33/35 课（RAG 流程）、第 53 课（检索层租户隔离）。
"""

import hashlib
import json
from pathlib import Path

from opsagent.rag.chunking import chunk_text
from opsagent.rag.embedding import cosine, embed

CHUNK_TABLE = """
CREATE TABLE chunks (
    chunk_id TEXT PRIMARY KEY,
    tenant TEXT NOT NULL,
    doc_id TEXT NOT NULL,
    title TEXT NOT NULL,
    version INTEGER NOT NULL,
    active INTEGER NOT NULL,
    services TEXT NOT NULL,
    section TEXT NOT NULL,
    text TEXT NOT NULL,
    vector TEXT NOT NULL
);
CREATE INDEX idx_chunks_tenant ON chunks(tenant, active);
"""


def parse_document(raw: str) -> tuple[dict, list[tuple[str, str]]]:
    """返回 (元数据, [(小节标题, 正文)])。"""
    head, _, body = raw.partition("\n\n")
    meta = dict(line.split(": ", 1) for line in head.splitlines())
    sections = []
    for block in body.split("## ")[1:]:
        title, _, text = block.partition("\n")
        sections.append((title.strip(), text.strip()))
    return meta, sections


def ingest_directory(conn, root: Path) -> int:
    """root 下每个子目录是一个租户。"""
    count = 0
    for path in sorted(root.glob("*/*.md")):
        tenant = path.parent.name
        doc_id = f"{tenant}/{path.stem}"
        meta, sections = parse_document(path.read_text(encoding="utf-8"))
        for section, text in sections:
            for chunk in chunk_text(text, f"{doc_id}#{section}"):
                conn.execute(
                    "INSERT INTO chunks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        chunk.chunk_id, tenant, doc_id, meta["title"],
                        int(meta["version"]), int(meta["active"] == "true"),
                        meta["services"], section, chunk.text,
                        json.dumps(embed(f"{meta['title']} {chunk.text}"), ensure_ascii=False),
                    ),
                )
                count += 1
    return count


def retrieve(
    conn, *, tenant: str, service: str, query: str, top_k: int = 3, threshold: float = 0.12
) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM chunks WHERE tenant = ? AND active = 1"
        " AND (services = '*' OR services = ?)",
        (tenant, service),
    ).fetchall()
    vector = embed(query)
    hits = []
    for row in rows:
        score = cosine(vector, json.loads(row["vector"]))
        if score >= threshold:
            hits.append({
                "tenant": row["tenant"],
                "chunk_id": row["chunk_id"],
                "origin": f"{row['title']} v{row['version']} · {row['section']}",
                "text": row["text"],
                "score": round(score, 4),
            })
    hits.sort(key=lambda h: (-h["score"], h["chunk_id"]))
    return hits[:top_k]


def snapshot_version(conn) -> str:
    """知识库快照版本：内容变化则版本变化，用于发布清单与缓存键。"""
    ids = [r[0] for r in conn.execute("SELECT chunk_id FROM chunks ORDER BY chunk_id")]
    return "kb-" + hashlib.sha256("".join(ids).encode()).hexdigest()[:12]
