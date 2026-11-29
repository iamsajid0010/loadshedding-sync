"""Tiny SQLite helper (stdlib only). The schema in schema.sql is portable to PostgreSQL."""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

SCHEMA_FILE = Path(__file__).with_name("schema.sql")


def now_ts() -> int:
    """Current UNIX time in seconds (UTC)."""
    return int(time.time())


def connect(path: str | Path) -> sqlite3.Connection:
    """Open a connection with row access by column name and foreign keys enforced."""
    p = str(path)
    if p != ":memory:":
        Path(p).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(p, check_same_thread=False, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if p != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    """Create all tables (idempotent)."""
    conn.executescript(SCHEMA_FILE.read_text(encoding="utf-8"))
    conn.commit()


def all_rows(cur: sqlite3.Cursor) -> list[dict]:
    return [dict(r) for r in cur.fetchall()]
