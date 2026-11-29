"""Reporter trust scores (0..1) and the suspicious-reporter report for admins."""
from __future__ import annotations

import sqlite3


def adjust(conn: sqlite3.Connection, user_id: int, delta: float, reason: str, now: int) -> float | None:
    """Move a user's trust by `delta` (clamped to 0..1) and log why."""
    row = conn.execute("SELECT trust FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        return None
    new = round(min(1.0, max(0.0, row["trust"] + delta)), 4)
    conn.execute("UPDATE users SET trust = ? WHERE id = ?", (new, user_id))
    conn.execute("INSERT INTO trust_log (user_id, delta, reason, created_at) VALUES (?, ?, ?, ?)",
                 (user_id, delta, reason, now))
    return new


def mask_identifier(identifier: str) -> str:
    """Hide most of an email/phone in admin views."""
    if "@" in identifier:
        name, _, domain = identifier.partition("@")
        tail = name[-1:] if len(name) > 2 else ""   # keep the last character so admins can tell accounts apart
        return f"{name[:1]}***{tail}@{domain}"
    return identifier[:6] + "****" + identifier[-3:] if len(identifier) > 9 else "***"


def reporter_report(conn: sqlite3.Connection, now: int, days: int = 30) -> list[dict]:
    """Per-reporter activity with a `suspicious` hint (low trust or many rejected reports)."""
    since = now - days * 86400
    out = []
    for r in conn.execute(
        "SELECT u.id, u.identifier, u.zone_id, u.trust, u.flagged, "
        "       COUNT(r.id) AS total, "
        "       COALESCE(SUM(CASE WHEN r.accepted = 0 THEN 1 ELSE 0 END), 0) AS rejected "
        "FROM users u LEFT JOIN reports r ON r.user_id = u.id AND r.created_at >= ? "
        "WHERE u.is_admin = 0 GROUP BY u.id ORDER BY u.trust ASC, u.id", (since,)):
        total, rejected = r["total"], r["rejected"]
        ratio = (rejected / total) if total else 0.0
        out.append({
            "id": r["id"], "identifier": mask_identifier(r["identifier"]), "zone_id": r["zone_id"],
            "trust": r["trust"], "flagged": bool(r["flagged"]),
            "reports": total, "rejected": rejected, "rejected_ratio": round(ratio, 2),
            "suspicious": bool(r["trust"] < 0.3 or (total >= 5 and ratio > 0.4)),
        })
    return out
