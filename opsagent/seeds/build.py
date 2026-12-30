"""生成模拟企业数据库 ops.db。它与 Agent 自己的 agent.db 分离，运行时只读打开。"""

import json
import os
import sqlite3
from pathlib import Path

from opsagent.rag.store import CHUNK_TABLE, ingest_directory
from opsagent.seeds import world

SCHEMA = """
CREATE TABLE services (
    tenant TEXT, service TEXT, label TEXT, kind TEXT, depends_on TEXT,
    monitor_fault TEXT, PRIMARY KEY (tenant, service)
);
CREATE TABLE metrics (
    tenant TEXT, service TEXT, metric TEXT, label TEXT, value REAL, unit TEXT,
    baseline REAL, threshold REAL, direction TEXT, age_minutes INTEGER,
    PRIMARY KEY (tenant, service, metric)
);
CREATE TABLE logs (
    tenant TEXT, service TEXT, level TEXT, message TEXT, count INTEGER, age_minutes INTEGER
);
CREATE TABLE changes (
    tenant TEXT, service TEXT, change_id TEXT, summary TEXT, age_minutes INTEGER,
    PRIMARY KEY (tenant, change_id)
);
CREATE TABLE tickets (
    tenant TEXT, ticket_id TEXT, service TEXT, title TEXT, root_cause TEXT,
    resolution TEXT, contact_phone TEXT, age_days INTEGER,
    PRIMARY KEY (tenant, ticket_id)
);
"""


def build_ops_db(path: Path) -> int:
    """先写临时文件再原子替换，避免读到一半的数据库。返回知识块数量。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".building")
    temp.unlink(missing_ok=True)
    conn = sqlite3.connect(temp)
    try:
        conn.executescript(SCHEMA + CHUNK_TABLE)
        conn.executemany(
            "INSERT INTO services VALUES (?, ?, ?, ?, ?, ?)",
            [(t, s, n, k, json.dumps(d), f) for t, s, n, k, d, f in world.SERVICES],
        )
        for table, rows in (
            ("metrics", world.METRICS), ("logs", world.LOGS),
            ("changes", world.CHANGES), ("tickets", world.TICKETS),
        ):
            marks = ", ".join("?" * len(rows[0]))
            conn.executemany(f"INSERT INTO {table} VALUES ({marks})", rows)
        chunks = ingest_directory(conn, Path(__file__).with_name("runbooks"))
        conn.commit()
    finally:
        conn.close()
    os.replace(temp, path)
    return chunks
