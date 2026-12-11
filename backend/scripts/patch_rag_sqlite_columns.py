# -*- coding: utf-8 -*-
import sqlite3
from pathlib import Path

db = Path(__file__).resolve().parent / "email_dev.db"
conn = sqlite3.connect(str(db))
cur = conn.cursor()


def cols(table: str) -> set[str]:
    return {c[1] for c in cur.execute(f"PRAGMA table_info({table})").fetchall()}


patches = [
    ("documents", "content_hash", "ALTER TABLE documents ADD COLUMN content_hash VARCHAR(64) NOT NULL DEFAULT ''"),
    ("documents", "version", "ALTER TABLE documents ADD COLUMN version INTEGER NOT NULL DEFAULT 1"),
    ("rag_query_logs", "rating", "ALTER TABLE rag_query_logs ADD COLUMN rating INTEGER NOT NULL DEFAULT 0"),
    ("rag_query_logs", "feedback", "ALTER TABLE rag_query_logs ADD COLUMN feedback TEXT NOT NULL DEFAULT ''"),
]

for table, col, sql in patches:
    if col not in cols(table):
        cur.execute(sql)
        print(f"ADD {table}.{col}")
    else:
        print(f"OK  {table}.{col}")

conn.commit()
print("documents:", sorted(cols("documents")))
print("rag_query_logs:", sorted(cols("rag_query_logs")))
conn.close()
