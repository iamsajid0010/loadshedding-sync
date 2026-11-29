"""Outage logging: anti-abuse validation, density-aware threshold, zone status.

Flow for a person's report: validate (trust, rate limit, distinct device, outlier)
-> store -> re-evaluate the zone. A zone outage is *logged* once enough distinct
reporting clients (people on distinct devices, plus hardware nodes) say "out".
"""
from __future__ import annotations

import math
import sqlite3

from ..config import get_settings
from . import devices as devices_svc
from . import trust as trust_svc
from . import zones as zones_svc

SIGNAL_WINDOW_S = 20 * 60         # how recent a signal must be to open an outage
UNCONFIRMED_AFTER_S = 30 * 60     # an "out" report nobody corroborated after this is penalized
MAX_OPEN_S = 6 * 3600             # auto-close a silent, stale outage
NORMAL_EVIDENCE_S = 3 * 3600      # how long a "back"/restored signal keeps a zone "normal"
MIN_TRUST_TO_REPORT = 0.15        # below this reports are rejected
MIN_TRUST_TO_COUNT = 0.30         # below this a reporter's signals don't count toward thresholds
DUPLICATE_S = 120
FLAP_WINDOW_S, FLAP_LIMIT = 30 * 60, 4
OUTLIER_WINDOW_S = 10 * 60


# --------------------------------------------------------------------------- thresholds & signals
def active_members(conn: sqlite3.Connection, zone_id: int, now: int) -> int:
    """Trusted users + active devices in the zone over the last 30 days."""
    since = now - 30 * 86400
    users = conn.execute(
        "SELECT COUNT(*) FROM users WHERE zone_id = ? AND flagged = 0 AND trust >= ? "
        "AND COALESCE(last_active_at, created_at) >= ?", (zone_id, MIN_TRUST_TO_COUNT, since)).fetchone()[0]
    devs = conn.execute(
        "SELECT COUNT(*) FROM devices WHERE zone_id = ? AND active = 1 "
        "AND COALESCE(last_heartbeat_at, created_at) >= ?", (zone_id, since)).fetchone()[0]
    return users + devs


def zone_threshold(conn: sqlite3.Connection, zone_id: int, now: int) -> int:
    """Density-aware threshold: the default (3) in busy zones, lower where few people report.

    threshold = clamp(ceil(active_members / 2), 1, default)
    """
    default = get_settings().default_threshold
    return max(1, min(default, math.ceil(active_members(conn, zone_id, now) / 2)))


def latest_signals(conn: sqlite3.Connection, zone_id: int, since: int, until: int,
                   exclude_user_id: int | None = None) -> list[dict]:
    """Most recent accepted signal per distinct client in (since, until].

    Keying by client_id enforces the distinct-device rule: two accounts on one
    phone count once. Flagged or low-trust reporters are ignored.
    """
    cur = conn.execute(
        "SELECT r.id, r.client_id, r.kind, r.created_at, r.source, r.user_id, r.device_id "
        "FROM reports r LEFT JOIN users u ON u.id = r.user_id "
        "WHERE r.zone_id = ? AND r.accepted = 1 AND r.created_at > ? AND r.created_at <= ? "
        "AND (r.user_id IS NULL OR (u.flagged = 0 AND u.trust >= ?)) "
        "ORDER BY r.created_at, r.id", (zone_id, since, until, MIN_TRUST_TO_COUNT))
    latest: dict[str, dict] = {}
    for r in cur:
        if exclude_user_id is not None and r["user_id"] == exclude_user_id:
            continue
        latest[r["client_id"]] = dict(r)
    return list(latest.values())


def open_outage(conn: sqlite3.Connection, zone_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM outages WHERE zone_id = ? AND ended_at IS NULL "
                        "ORDER BY started_at DESC LIMIT 1", (zone_id,)).fetchone()


def _source_of(sigs: list[dict]) -> str:
    kinds = {s["source"] for s in sigs}
    return "mixed" if len(kinds) > 1 else ("device" if kinds == {"device"} else "reports")


# --------------------------------------------------------------------------- trust bookkeeping
def _reward(conn: sqlite3.Connection, sig: dict, delta: float, reason: str, now: int) -> None:
    if sig.get("user_id") is None:
        return
    row = conn.execute("SELECT trust_applied FROM reports WHERE id = ?", (sig["id"],)).fetchone()
    if row and row["trust_applied"] == 0:
        conn.execute("UPDATE reports SET trust_applied = 1 WHERE id = ?", (sig["id"],))
        trust_svc.adjust(conn, sig["user_id"], delta, reason, now)


def _settle_uncorroborated(conn: sqlite3.Connection, zone_id: int, now: int) -> None:
    """Old user 'out' reports: +trust if an outage covered them, -trust if nobody backed them up."""
    cutoff = now - UNCONFIRMED_AFTER_S
    pending = conn.execute(
        "SELECT id, user_id, created_at FROM reports WHERE zone_id = ? AND accepted = 1 AND kind = 'out' "
        "AND source = 'user' AND trust_applied = 0 AND created_at <= ?", (zone_id, cutoff)).fetchall()
    for r in pending:
        hit = conn.execute(
            "SELECT 1 FROM outages WHERE zone_id = ? AND started_at <= ? AND (ended_at IS NULL OR ended_at >= ?)",
            (zone_id, r["created_at"] + UNCONFIRMED_AFTER_S, r["created_at"] - SIGNAL_WINDOW_S)).fetchone()
        conn.execute("UPDATE reports SET trust_applied = ? WHERE id = ?", (1 if hit else -1, r["id"]))
        trust_svc.adjust(conn, r["user_id"], 0.03 if hit else -0.03,
                         "corroborated" if hit else "uncorroborated", now)


# --------------------------------------------------------------------------- evaluation
def evaluate_zone(conn: sqlite3.Connection, zone_id: int, now: int) -> str | None:
    """Open or close the zone's outage based on current signals. Returns 'opened'/'closed'/None."""
    _settle_uncorroborated(conn, zone_id, now)
    threshold = zone_threshold(conn, zone_id, now)
    current = open_outage(conn, zone_id)

    if current is None:
        last_end = conn.execute("SELECT MAX(ended_at) FROM outages WHERE zone_id = ?", (zone_id,)).fetchone()[0] or 0
        sigs = latest_signals(conn, zone_id, max(now - SIGNAL_WINDOW_S, last_end), now)
        outs = [s for s in sigs if s["kind"] == "out"]
        backs = [s for s in sigs if s["kind"] == "back"]
        if len(outs) >= threshold and len(outs) > len(backs):
            conn.execute("INSERT INTO outages (zone_id, started_at, ended_at, source, reporters) VALUES (?,?,NULL,?,?)",
                         (zone_id, min(s["created_at"] for s in outs), _source_of(outs), len(outs)))
            for s in outs:
                _reward(conn, s, 0.05, "corroborated", now)
            return "opened"
        return None

    sigs = latest_signals(conn, zone_id, current["started_at"] - 60, now)
    outs = [s for s in sigs if s["kind"] == "out"]
    backs = [s for s in sigs if s["kind"] == "back"]
    if len(outs) > current["reporters"]:
        conn.execute("UPDATE outages SET reporters = ? WHERE id = ?", (len(outs), current["id"]))
    need = max(1, min(threshold, len(sigs)))
    if backs and len(backs) >= need and len(backs) >= len(outs):
        end = max(current["started_at"], max(s["created_at"] for s in backs))
        conn.execute("UPDATE outages SET ended_at = ? WHERE id = ?", (end, current["id"]))
        return "closed"
    last_signal = max((s["created_at"] for s in sigs), default=current["started_at"])
    if now - last_signal > MAX_OPEN_S:  # nobody has said anything for hours: close it
        conn.execute("UPDATE outages SET ended_at = ? WHERE id = ?", (max(current["started_at"], last_signal), current["id"]))
        return "closed"
    return None


def record_device_signal(conn: sqlite3.Connection, device: sqlite3.Row, kind: str, now: int) -> None:
    """Hardware nodes feed the same pipeline as people (a node is one distinct client)."""
    zone_id = zones_svc.resolve(conn, device["zone_id"])
    conn.execute(
        "INSERT INTO reports (user_id, device_id, client_id, zone_id, kind, source, created_at, accepted) "
        "VALUES (NULL, ?, ?, ?, ?, 'device', ?, 1)",
        (device["id"], f"dev:{device['id']}", zone_id, kind, now))
    evaluate_zone(conn, zone_id, now)
    conn.commit()


# --------------------------------------------------------------------------- user reports
def _validate_report(conn: sqlite3.Connection, user: sqlite3.Row, kind: str, client_id: str,
                     zone_id: int, now: int) -> str | None:
    """Return a rejection reason, or None if the report is acceptable."""
    cfg = get_settings()
    if kind not in ("out", "back") or len(client_id) < 8:
        return "bad_request"
    if user["flagged"]:
        return "flagged"
    if user["trust"] < MIN_TRUST_TO_REPORT:
        return "low_trust"
    # distinct-device requirement: one browser/phone cannot front several accounts
    if conn.execute("SELECT 1 FROM reports WHERE client_id = ? AND user_id IS NOT NULL AND user_id <> ? "
                    "AND created_at > ?", (client_id, user["id"], now - 86400)).fetchone():
        return "shared_device"
    last = conn.execute("SELECT kind, created_at FROM reports WHERE user_id = ? ORDER BY created_at DESC, id DESC LIMIT 1",
                        (user["id"],)).fetchone()
    if last and last["kind"] == kind and now - last["created_at"] < DUPLICATE_S:
        return "duplicate"
    recent = conn.execute("SELECT COUNT(*) FROM reports WHERE user_id = ? AND created_at > ?",
                          (user["id"], now - 3600)).fetchone()[0]
    if recent >= cfg.reports_per_hour:
        return "rate_limited"
    kinds = [r["kind"] for r in conn.execute(
        "SELECT kind FROM reports WHERE user_id = ? AND accepted = 1 AND created_at > ? ORDER BY created_at, id",
        (user["id"], now - FLAP_WINDOW_S))] + [kind]
    if sum(1 for a, b in zip(kinds, kinds[1:]) if a != b) >= FLAP_LIMIT:
        return "flapping"
    # outlier: a lone "out" while several others just said power is back and nobody says out
    if kind == "out" and open_outage(conn, zone_id) is None:
        sigs = latest_signals(conn, zone_id, now - OUTLIER_WINDOW_S, now, exclude_user_id=user["id"])
        backs = sum(1 for s in sigs if s["kind"] == "back")
        outs = sum(1 for s in sigs if s["kind"] == "out")
        if outs == 0 and backs >= max(2, zone_threshold(conn, zone_id, now)):
            return "outlier"
    return None


def submit_report(conn: sqlite3.Connection, *, user: sqlite3.Row, kind: str, client_id: str, now: int) -> dict:
    """Store a person's 'power out/back' report (always logged; maybe rejected) and re-evaluate the zone."""
    zone_id = zones_svc.resolve(conn, user["zone_id"])
    reason = _validate_report(conn, user, kind, client_id, zone_id, now)
    accepted = reason is None
    cur = conn.execute(
        "INSERT INTO reports (user_id, client_id, zone_id, kind, source, created_at, accepted, reject_reason) "
        "VALUES (?,?,?,?, 'user', ?, ?, ?)",
        (user["id"], client_id, zone_id, kind if kind in ("out", "back") else "out", now, int(accepted), reason))
    if reason == "outlier":
        trust_svc.adjust(conn, user["id"], -0.10, "outlier_report", now)
    event = None
    if accepted:
        conn.execute("UPDATE users SET last_active_at = ? WHERE id = ?", (now, user["id"]))
        event = evaluate_zone(conn, zone_id, now)
    conn.commit()
    return {"accepted": accepted, "reason": reason, "report_id": cur.lastrowid, "event": event,
            "status": zone_status(conn, zone_id, now)}


# --------------------------------------------------------------------------- status
def zone_status(conn: sqlite3.Connection, zone_id: int, now: int) -> dict:
    """Status for one zone: 'outage' | 'normal' | 'unknown' plus the evidence behind it."""
    zone_id = zones_svc.resolve(conn, zone_id)
    current = open_outage(conn, zone_id)
    threshold = zone_threshold(conn, zone_id, now)
    sigs = latest_signals(conn, zone_id, now - SIGNAL_WINDOW_S, now)
    devs = devices_svc.zone_device_counts(conn, zone_id, now)

    since = None
    if current is not None:
        status, since = "outage", current["started_at"]
    else:
        back = conn.execute("SELECT 1 FROM reports WHERE zone_id = ? AND accepted = 1 AND kind = 'back' "
                            "AND created_at > ? LIMIT 1", (zone_id, now - NORMAL_EVIDENCE_S)).fetchone()
        ended = conn.execute("SELECT 1 FROM outages WHERE zone_id = ? AND ended_at > ? LIMIT 1",
                             (zone_id, now - NORMAL_EVIDENCE_S)).fetchone()
        status = "normal" if (devs["ok"] > 0 or back or ended) else "unknown"

    planned = conn.execute(
        "SELECT title, starts_at, ends_at FROM notices WHERE (zone_id = ? OR zone_id IS NULL) "
        "AND starts_at <= ? AND ends_at >= ? ORDER BY starts_at LIMIT 1", (zone_id, now, now)).fetchone()
    return {
        "zone_id": zone_id, "status": status, "since": since, "threshold": threshold,
        "signals": {"out": sum(1 for s in sigs if s["kind"] == "out"),
                    "back": sum(1 for s in sigs if s["kind"] == "back")},
        "devices": devs,
        # silence without a mains_lost flag is shown as ambiguous, never as an outage
        "ambiguous_silence": bool(devs["silent"] and current is None),
        "planned": dict(planned) if planned else None,
        "active_members": active_members(conn, zone_id, now),
    }
