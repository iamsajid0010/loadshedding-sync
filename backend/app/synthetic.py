"""Synthetic (fake) outage history so the whole app can be demoed with no hardware.

Everything here is invented: demo zones sit on coarse geohash cells of public places,
users are `demo.*@example.com`, and outage patterns come from a made-up generator
with these known effects (so the model has something real to learn):
  * each feeder has ~3 daily "blocks" (late morning, afternoon, evening) with its own shifts
  * hotter days -> more load-shedding; public holidays and weekends (Fri/Sat) -> fewer
  * rare random faults, plus occasional storm days with many faults
Two neighbouring cells share one feeder, so zone clustering has something to discover;
a third neighbouring cell has a different feeder, so it must NOT be merged.
"""
from __future__ import annotations

import math
import random
import sqlite3
from datetime import timedelta

from . import geo, timeutil
from .ml import calendar_features as cal
from .security import hash_password, new_api_key, hash_api_key
from .services import devices as devices_svc
from .services import notices as notices_svc
from .services import outages as outages_svc
from .services import zones as zones_svc

DEMO_PASSWORD = "demo1234"
DEMO_ADMIN = ("admin@example.com", "admin1234")

# key, display name, (lat, lon) of a public area centre OR neighbour spec, feeder id
CELLS = [
    ("savar", "Savar Industrial (demo)", (23.84, 90.26), "F1"),
    ("savar_e", "Savar East (demo)", ("east", "savar"), "F1"),     # same feeder as savar -> should merge
    ("savar_n", "Savar North (demo)", ("north", "savar"), "F7"),   # adjacent but different feeder -> must stay apart
    ("gazipur", "Gazipur Poultry Belt (demo)", (24.00, 90.42), "F2"),
    ("mirpur", "Mirpur Freelance Hub (demo)", (23.80, 90.37), "F3"),
    ("narayanganj", "Narayanganj Mills (demo)", (23.62, 90.50), "F4"),
    ("tongi", "Tongi Mixed (demo)", (23.89, 90.40), "F5"),
    ("keraniganj", "Keraniganj Rural (demo)", (23.70, 90.35), "F6"),
]
# feeder -> (block start hours, base probability per block, weekday multipliers Mon..Sun)
FEEDERS = {
    "F1": ((10, 15, 19), 0.66, (1.0, 1.0, 1.1, 1.0, 0.9, 0.9, 1.0)),
    "F7": ((12, 16, 18), 0.60, (1.1, 0.9, 1.0, 1.0, 0.9, 1.0, 1.0)),
    "F2": ((11, 16, 20), 0.62, (0.9, 1.0, 1.0, 1.1, 1.0, 0.9, 1.0)),
    "F3": ((9, 14, 21), 0.58, (1.0, 1.1, 1.0, 0.9, 0.9, 0.9, 1.0)),
    "F4": ((10, 17, 21), 0.70, (1.0, 1.0, 0.9, 1.0, 1.1, 1.0, 0.9)),
    "F5": ((13, 15, 19), 0.55, (1.1, 1.0, 1.0, 1.0, 0.9, 0.9, 1.1)),
    "F6": ((8, 12, 18), 0.64, (1.0, 0.9, 1.0, 1.1, 1.0, 1.0, 1.0)),
}


def _poisson(rng: random.Random, lam: float) -> int:
    limit, k, prod = math.exp(-lam), 0, 1.0
    while prod > limit:
        k += 1
        prod *= rng.random()
    return k - 1


def _merge_intervals(events: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for s, e in sorted(events):
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def _cell_geohashes(precision: int) -> dict[str, str]:
    """Resolve each demo cell key to a geohash (neighbours are offset by one cell)."""
    out: dict[str, str] = {}
    for key, _name, loc, _f in CELLS:
        if loc[0] in ("east", "north"):
            la0, la1, lo0, lo1 = geo.bbox(out[loc[1]])
            clat, clon = (la0 + la1) / 2, (lo0 + lo1) / 2
            out[key] = geo.encode(clat + (la1 - la0) if loc[0] == "north" else clat,
                                  clon + (lo1 - lo0) if loc[0] == "east" else clon, precision)
        else:
            out[key] = geo.encode(loc[0], loc[1], precision)
    return out


def generate(conn: sqlite3.Connection, *, days: int = 120, seed: int = 42, now: int | None = None,
             verbose: bool = False) -> dict:
    """Fill an (initialised, empty) database. Returns a summary including demo device API keys."""
    from .db import now_ts
    now = now_ts() if now is None else now
    rng = random.Random(seed)
    today = timeutil.local_date(now)
    day_list = [today - timedelta(days=days - i) for i in range(days)]   # ... up to yesterday
    pw_hash = hash_password(DEMO_PASSWORD)

    # --- zones (one per coarse cell; clustering merges them later)
    ghs = _cell_geohashes(5)
    zone_of = {key: zones_svc.ensure_cell_zone(conn, ghs[key], now, name) for key, name, _l, _f in CELLS}
    feeder_of = {key: f for key, _n, _l, f in CELLS}

    # --- daily context (temperature with heat waves, holiday flag)
    temps: list[float] = []
    heat = 0.0
    for d in day_list:
        heat = 0.85 * heat + rng.gauss(0, 0.9)
        t = round(cal.temp_for(d) + heat, 1)
        temps.append(t)
        conn.execute("INSERT OR REPLACE INTO daily_context (day, temp_c, is_holiday) VALUES (?,?,?)",
                     (d.isoformat(), t, int(cal.is_holiday(d))))

    # --- true outage events per feeder
    events: dict[str, list[tuple[int, int]]] = {}
    for fid, (blocks, base, wk) in FEEDERS.items():
        ev: list[tuple[int, int]] = []
        for di, d in enumerate(day_list):
            day0 = timeutil.local_midnight_ts(d)
            mult = (1 + 0.035 * (temps[di] - 31)) * (0.55 if cal.is_holiday(d) else 1.0) \
                * (0.8 if cal.is_weekend(d) else 1.0) * wk[d.weekday()]
            for bh in blocks:
                if rng.random() < min(0.92, max(0.05, base * mult)):
                    s = day0 + int(bh * 3600 + rng.gauss(0, 900))
                    ev.append((s, s + rng.randint(45 * 60, 105 * 60)))
            storm = rng.random() < 0.04
            for _ in range(_poisson(rng, 0.12 + (1.5 if storm else 0.0))):
                s = day0 + rng.randint(0, 86399)
                ev.append((s, s + rng.randint(20 * 60, 80 * 60)))
        events[fid] = _merge_intervals(ev)

    # --- people and devices per cell
    users: dict[str, list[dict]] = {k: [] for k in zone_of}
    devices: dict[str, list[dict]] = {k: [] for k in zone_of}
    uid_counter = 0
    keys_out: list[dict] = []
    for key, _name, _l, _f in CELLS:
        for i in range(rng.randint(3, 5)):
            uid_counter += 1
            ident = f"demo.{key}.{i + 1}@example.com"
            cur = conn.execute(
                "INSERT INTO users (identifier, id_kind, password_hash, geohash, zone_id, language, consent_version, "
                "consent_at, trust, created_at, last_active_at, generator_lph, fuel_price) "
                "VALUES (?, 'email', ?, ?, ?, ?, 'demo', ?, ?, ?, ?, ?, ?)",
                (ident, pw_hash, ghs[key], zone_of[key], "bn" if i % 2 == 0 else "en", now - days * 86400,
                 round(rng.uniform(0.55, 0.9), 2), now - days * 86400, now - 3600,
                 rng.choice([4.0, 6.0, 8.0]), 115.0))
            users[key].append({"id": cur.lastrowid, "client": f"demo-client-{uid_counter:04d}"})
        if key in ("savar", "savar_e", "gazipur", "mirpur", "narayanganj", "tongi"):
            dkey = new_api_key()
            cur = conn.execute(
                "INSERT INTO devices (name, api_key_hash, geohash, zone_id, created_at) VALUES (?,?,?,?,?)",
                (f"demo-node-{key}", hash_api_key(dkey), ghs[key], zone_of[key], now - days * 86400))
            devices[key].append({"id": cur.lastrowid})
            keys_out.append({"device": f"demo-node-{key}", "id": cur.lastrowid, "api_key": dkey, "cell": key})

    # --- logged outages + the raw reports behind them (bulk insert for speed)
    outage_rows, report_rows = [], []
    for key in zone_of:
        zid = zone_of[key]
        for s, e in events[feeder_of[key]]:
            outage_rows.append((zid, s, e, "synthetic", len(users[key]) + len(devices[key])))
            for u in users[key]:
                if rng.random() < 0.75:
                    report_rows.append((u["id"], None, u["client"], zid, "out", "user", s + rng.randint(60, 720), 1, None, 1))
                if rng.random() < 0.55:
                    report_rows.append((u["id"], None, u["client"], zid, "back", "user", e + rng.randint(0, 480), 1, None, 1))
            for dv in devices[key]:
                if rng.random() < 0.95:
                    report_rows.append((None, dv["id"], f"dev:{dv['id']}", zid, "out", "device", s + rng.randint(5, 40), 1, None, 1))
                    report_rows.append((None, dv["id"], f"dev:{dv['id']}", zid, "back", "device", e + rng.randint(20, 90), 1, None, 1))
    conn.executemany("INSERT INTO outages (zone_id, started_at, ended_at, source, reporters) VALUES (?,?,?,?,?)", outage_rows)
    conn.executemany("INSERT INTO reports (user_id, device_id, client_id, zone_id, kind, source, created_at, accepted, "
                     "reject_reason, trust_applied) VALUES (?,?,?,?,?,?,?,?,?,?)", report_rows)
    conn.commit()

    # --- infer feeder zones from co-outages (merges Savar + Savar East, keeps Savar North apart)
    merges = zones_svc.cluster_zones(conn, now)

    # --- a suspicious reporter (many rejected reports, low trust) for the admin page
    spam_zone = zone_of["mirpur"]
    cur = conn.execute(
        "INSERT INTO users (identifier, id_kind, password_hash, geohash, zone_id, language, consent_version, consent_at, "
        "trust, created_at, last_active_at) VALUES ('demo.spammer@example.com','email',?,?,?,'en','demo',?,?,?,?)",
        (pw_hash, ghs["mirpur"], spam_zone, now - 20 * 86400, 0.12, now - 20 * 86400, now - 7200))
    spam_id = cur.lastrowid
    reasons = ["outlier", "rate_limited", "duplicate", "outlier", "flapping"]
    for i in range(34):
        conn.execute(
            "INSERT INTO reports (user_id, client_id, zone_id, kind, source, created_at, accepted, reject_reason) "
            "VALUES (?,?,?,?, 'user', ?, 0, ?)",
            (spam_id, "demo-client-spam1", spam_zone, "out" if i % 3 else "back", now - rng.randint(1, 14) * 86400 - rng.randint(0, 80000), reasons[i % 5]))
    conn.commit()

    # --- planned-maintenance notices (manual-style)
    tomorrow0 = timeutil.local_midnight_ts(today + timedelta(days=1))
    notices_svc.create_notice(conn, title="Planned maintenance - feeder inspection (demo)", body="Synthetic demo notice",
                              zone_id=zone_of["mirpur"], starts_at=tomorrow0 + 10 * 3600, ends_at=tomorrow0 + 13 * 3600, now=now)
    notices_svc.create_notice(conn, title="Line maintenance (demo)", body="Synthetic demo notice", zone_id=zone_of["gazipur"],
                              starts_at=tomorrow0 + 5 * 86400 + 9 * 3600, ends_at=tomorrow0 + 5 * 86400 + 12 * 3600, now=now)

    # --- live scenario so the dashboard shows a mix of outage / normal / unknown
    _live_scenario(conn, zone_of, users, devices, now)
    summary = {
        "days": days, "zones": len(zones_svc.list_zones(conn)), "cells": len(CELLS), "merges": merges,
        "outages": conn.execute("SELECT COUNT(*) FROM outages").fetchone()[0],
        "reports": conn.execute("SELECT COUNT(*) FROM reports").fetchone()[0],
        "users": conn.execute("SELECT COUNT(*) FROM users").fetchone()[0],
        "device_keys": keys_out, "demo_password": DEMO_PASSWORD,
    }
    from .services import accounts
    accounts.ensure_admin(conn, DEMO_ADMIN[0], DEMO_ADMIN[1], ghs["mirpur"], now)
    return summary


def _live_scenario(conn: sqlite3.Connection, zone_of: dict, users: dict, devices: dict, now: int) -> None:
    """Mirpur is in an outage (3 people), Gazipur has a low-voltage node, Tongi's node went silent
    (ambiguous), Keraniganj has no signals (unknown), the rest are normal."""
    def user_row(uid: int) -> sqlite3.Row:
        return conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()

    def device_row(did: int) -> sqlite3.Row:
        return conn.execute("SELECT * FROM devices WHERE id = ?", (did,)).fetchone()

    # nodes in healthy zones check in; nodes keep a recent heartbeat
    for key in ("savar", "savar_e", "narayanganj"):
        for dv in devices[key]:
            devices_svc.heartbeat(conn, device_row(dv["id"]), voltage=229.0, now=now - 20)
    for dv in devices["gazipur"]:
        devices_svc.heartbeat(conn, device_row(dv["id"]), voltage=168.0, now=now - 30)    # low voltage event
    for dv in devices["tongi"]:                                                          # silent: no mains_lost flag
        conn.execute("UPDATE devices SET last_heartbeat_at = ?, mains_state = 'ok' WHERE id = ?", (now - 45 * 60, dv["id"]))
    # Mirpur: three distinct people report an outage over the last ~25 minutes (the device agrees)
    for i, u in enumerate(users["mirpur"][:3]):
        outages_svc.submit_report(conn, user=user_row(u["id"]), kind="out", client_id=u["client"], now=now - 1500 + i * 180)
    for dv in devices["mirpur"]:
        devices_svc.mains_lost(conn, device_row(dv["id"]), voltage=0.0, now=now - 1400)
    # Narayanganj: someone reported "power is back" recently
    u = users["narayanganj"][0]
    outages_svc.submit_report(conn, user=user_row(u["id"]), kind="back", client_id=u["client"], now=now - 3000)
    conn.commit()
