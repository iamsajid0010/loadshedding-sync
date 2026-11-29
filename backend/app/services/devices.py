"""Hardware nodes: API-key auth, heartbeats, last-gasp `mains_lost`, silence classification.

Key rule: a *power outage* is only inferred from an explicit `mains_lost` flag
(sent by a node running on backup power). Missed heartbeats alone are an
*ambiguous silence* (Wi-Fi, ISP or the node itself may be down) and never
count as an outage vote.
"""
from __future__ import annotations

import sqlite3

from .. import geo
from ..config import get_settings
from ..security import hash_api_key, new_api_key
from . import zones as zones_svc

LOW_V_FLOOR = 50.0  # a reading below this means "no mains", not "low voltage"


def create_device(conn: sqlite3.Connection, name: str, geohash: str, owner_user_id: int | None, now: int) -> tuple[int, str]:
    """Register a node. Returns (device_id, api_key). The key is shown once and only its hash is stored."""
    cfg = get_settings()
    gh = geo.coarsen(geohash.strip().lower(), cfg.geohash_precision)
    if not geo.is_valid(gh):
        raise ValueError("invalid_geohash")
    zone_id = zones_svc.ensure_cell_zone(conn, gh, now)
    key = new_api_key()
    cur = conn.execute(
        "INSERT INTO devices (name, owner_user_id, api_key_hash, geohash, zone_id, created_at) VALUES (?,?,?,?,?,?)",
        (name.strip()[:60] or "node", owner_user_id, hash_api_key(key), gh, zone_id, now))
    conn.commit()
    return cur.lastrowid, key


def authenticate(conn: sqlite3.Connection, api_key: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM devices WHERE api_key_hash = ? AND active = 1",
                        (hash_api_key(api_key),)).fetchone()


def _event(conn: sqlite3.Connection, device_id: int, kind: str, voltage: float | None, now: int) -> None:
    conn.execute("INSERT INTO device_events (device_id, kind, voltage, created_at) VALUES (?,?,?,?)",
                 (device_id, kind, voltage, now))


def heartbeat(conn: sqlite3.Connection, device: sqlite3.Row, *, voltage: float | None = None,
              battery_v: float | None = None, mains_ok: bool = True, now: int) -> dict:
    """Record a periodic heartbeat. Detects restoration and low-voltage events."""
    from . import outages  # local import: outages <-> devices would otherwise be circular

    cfg = get_settings()
    # A voltage reading below the floor is authoritative: there is no usable mains.
    if not mains_ok or (voltage is not None and voltage < LOW_V_FLOOR):
        return mains_lost(conn, device, voltage=voltage, battery_v=battery_v, now=now)

    events: list[str] = []
    prev = device["mains_state"]
    conn.execute("UPDATE devices SET last_heartbeat_at = ?, last_voltage = COALESCE(?, last_voltage), "
                 "mains_state = 'ok' WHERE id = ?", (now, voltage, device["id"]))
    if prev == "lost":
        _event(conn, device["id"], "mains_restored", voltage, now)
        events.append("mains_restored")
        outages.record_device_signal(conn, device, "back", now)

    low = False
    if voltage is not None:
        if LOW_V_FLOOR <= voltage < cfg.low_voltage_v:
            low = True
            if device["voltage_state"] != "low":
                conn.execute("UPDATE devices SET voltage_state = 'low' WHERE id = ?", (device["id"],))
                _event(conn, device["id"], "low_voltage", voltage, now)
                events.append("low_voltage")
        elif device["voltage_state"] == "low":
            conn.execute("UPDATE devices SET voltage_state = 'normal' WHERE id = ?", (device["id"],))
            _event(conn, device["id"], "voltage_ok", voltage, now)
            events.append("voltage_ok")
    conn.commit()
    return {"ok": True, "mains_state": "ok", "low_voltage": low, "events": events}


def mains_lost(conn: sqlite3.Connection, device: sqlite3.Row, *, voltage: float | None = None,
               battery_v: float | None = None, now: int) -> dict:
    """Last-gasp packet: the node (on backup power) says mains has gone. Idempotent."""
    from . import outages

    changed = device["mains_state"] != "lost"
    conn.execute("UPDATE devices SET mains_state = 'lost', last_heartbeat_at = ?, "
                 "last_voltage = COALESCE(?, last_voltage) WHERE id = ?", (now, voltage, device["id"]))
    events: list[str] = []
    if changed:
        _event(conn, device["id"], "mains_lost", voltage, now)
        events.append("mains_lost")
        outages.record_device_signal(conn, device, "out", now)
    conn.commit()
    return {"ok": True, "mains_state": "lost", "low_voltage": False, "events": events}


def classify(device: sqlite3.Row | dict, now: int) -> str:
    """'lost' (explicit mains_lost), 'silent' (ambiguous), 'ok', or 'unknown' (never heard from)."""
    cfg = get_settings()
    if device["mains_state"] == "lost":
        return "lost"
    last = device["last_heartbeat_at"]
    if last is None:
        return "unknown"
    if now - last > cfg.heartbeat_interval_s * cfg.missed_heartbeats:
        return "silent"
    return "ok"


def zone_device_counts(conn: sqlite3.Connection, zone_id: int, now: int) -> dict[str, int]:
    counts = {"ok": 0, "lost": 0, "silent": 0, "unknown": 0}
    for d in conn.execute("SELECT mains_state, last_heartbeat_at FROM devices WHERE zone_id = ? AND active = 1",
                          (zone_id,)):
        counts[classify(d, now)] += 1
    return counts


def device_view(row: sqlite3.Row, now: int) -> dict:
    """Admin-safe representation (never includes the key hash)."""
    last = row["last_heartbeat_at"]
    return {
        "id": row["id"], "name": row["name"], "geohash": row["geohash"], "zone_id": row["zone_id"],
        "state": classify(row, now), "voltage_state": row["voltage_state"],
        "last_voltage": row["last_voltage"], "last_seen_s_ago": None if last is None else max(0, now - last),
        "active": bool(row["active"]),
    }
