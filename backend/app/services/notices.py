"""Planned-maintenance notices. Used only to mark planned windows, never to train the model."""
from __future__ import annotations

import sqlite3

from . import zones as zones_svc


def create_notice(conn: sqlite3.Connection, *, title: str, body: str | None, zone_id: int | None,
                  starts_at: int, ends_at: int, source: str = "manual", url: str | None = None, now: int) -> int:
    title = title.strip()
    if not title or ends_at <= starts_at or ends_at - starts_at > 14 * 86400:
        raise ValueError("invalid_notice")
    if zone_id is not None:
        zone_id = zones_svc.resolve(conn, zone_id)
        if zones_svc.get_zone(conn, zone_id) is None:
            raise ValueError("zone_not_found")
    cur = conn.execute(
        "INSERT INTO notices (zone_id, title, body, starts_at, ends_at, source, url, created_at) VALUES (?,?,?,?,?,?,?,?)",
        (zone_id, title[:200], (body or "")[:1000], starts_at, ends_at, source, url, now))
    conn.commit()
    return cur.lastrowid


def list_notices(conn: sqlite3.Connection, now: int, zone_id: int | None = None, include_past: bool = False) -> list[dict]:
    sql = "SELECT * FROM notices WHERE 1=1"
    args: list = []
    if zone_id is not None:
        sql += " AND (zone_id = ? OR zone_id IS NULL)"
        args.append(zones_svc.resolve(conn, zone_id))
    if not include_past:
        sql += " AND ends_at >= ?"
        args.append(now)
    sql += " ORDER BY starts_at"
    return [dict(r) for r in conn.execute(sql, args)]


def delete_notice(conn: sqlite3.Connection, notice_id: int) -> bool:
    cur = conn.execute("DELETE FROM notices WHERE id = ?", (notice_id,))
    conn.commit()
    return cur.rowcount > 0
