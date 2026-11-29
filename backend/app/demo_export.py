"""Export a compact, relative-time snapshot used by the browser-only demo mode.

The frontend (VITE_DEMO=true) runs entirely on this JSON, so it can be hosted on GitHub
Pages without a backend. Times are stored *relative* to the viewer's own clock (day offsets
and local minutes) so the demo never looks stale.
"""
from __future__ import annotations

import sqlite3
from datetime import timedelta

from . import timeutil
from .config import FORECAST_DISCLAIMER
from .ml import store
from .services import devices as devices_svc
from .services import forecast, outages, trust
from .services import zones as zones_svc


def _local_minutes(ts: int) -> int:
    t = timeutil.to_local(ts)
    return t.hour * 60 + t.minute


def build(conn: sqlite3.Connection, now: int) -> dict:
    today = timeutil.local_date(now)
    zones_out, forecasts, history = [], {}, {}
    for z in zones_svc.list_zones(conn):
        st = outages.zone_status(conn, z["id"], now)
        zones_out.append({
            "id": z["id"], "name": z["name"], "geohash": z["cells"][0] if z["cells"] else "", "cells": z["cells"],
            "status": st["status"], "since_min_ago": None if st["since"] is None else round((now - st["since"]) / 60),
            "signals": st["signals"], "threshold": st["threshold"], "devices": st["devices"],
            "ambiguous_silence": st["ambiguous_silence"], "active_members": st["active_members"],
        })
        per_weekday = {}
        for k in range(1, 8):  # the next 7 days, keyed by JavaScript weekday (0 = Sunday)
            d = today + timedelta(days=k)
            f = forecast.forecast_zone(conn, z["id"], now, d, use_notices=False)
            per_weekday[str((d.weekday() + 1) % 7)] = {
                "model": f["model"], "data_days": f["data_days"], "confidence": f["confidence"],
                "p": [h["p"] for h in f["hours"]], "lo": [h["lo"] for h in f["hours"]], "hi": [h["hi"] for h in f["hours"]],
            }
        forecasts[str(z["id"])] = per_weekday
        history[str(z["id"])] = [
            {"day": (timeutil.local_date(r["started_at"]) - today).days, "start_min": _local_minutes(r["started_at"]),
             "end_min": None if r["ended_at"] is None else _local_minutes(r["ended_at"]),
             "open": r["ended_at"] is None}
            for r in conn.execute(
                "SELECT started_at, ended_at FROM outages WHERE zone_id = ? AND started_at >= ? "
                "ORDER BY started_at DESC LIMIT 12", (z["id"], now - 3 * 86400))]

    notices = []
    for n in conn.execute("SELECT * FROM notices WHERE ends_at >= ? ORDER BY starts_at", (now,)):
        notices.append({
            "id": n["id"], "zone_id": n["zone_id"], "title": n["title"], "body": n["body"],
            "day": (timeutil.local_date(n["starts_at"]) - today).days,
            "start_h": _local_minutes(n["starts_at"]) / 60, "end_h": _local_minutes(n["ends_at"]) / 60
            if timeutil.local_date(n["ends_at"]) == timeutil.local_date(n["starts_at"]) else 24,
        })

    recent = [{
        "id": r["id"], "zone_id": r["zone_id"], "kind": r["kind"], "source": r["source"], "accepted": bool(r["accepted"]),
        "reason": r["reject_reason"], "min_ago": round((now - r["created_at"]) / 60),
        "who": trust.mask_identifier(r["identifier"]) if r["identifier"] else f"node #{r['device_id']}",
    } for r in conn.execute(
        "SELECT r.*, u.identifier FROM reports r LEFT JOIN users u ON u.id = r.user_id "
        "ORDER BY r.created_at DESC, r.id DESC LIMIT 40")]

    report = store.load_report() or {}
    keep = {k: report.get(k) for k in ("days", "zones", "split", "baseline", "gbm_raw", "gbm_calibrated",
                                         "reliability", "brier_gain_vs_baseline", "use_gbm", "reason")}
    return {
        "version": 1, "disclaimer": FORECAST_DISCLAIMER, "zones": zones_out, "forecasts": forecasts,
        "history": history, "notices": notices, "reports": recent,
        "reporters": trust.reporter_report(conn, now),
        "devices": [devices_svc.device_view(r, now) for r in conn.execute("SELECT * FROM devices ORDER BY id")],
        "model": keep,
    }
