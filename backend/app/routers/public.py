"""Read-only data: zones and their status, forecast, recent outages, notices, metadata."""
from __future__ import annotations

import sqlite3
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query

from .. import __version__, db
from ..config import FORECAST_DISCLAIMER, get_settings
from ..deps import get_conn
from ..ml import store
from ..services import forecast, notices, outages
from ..services import zones as zones_svc

router = APIRouter(prefix="/api", tags=["public"])


@router.get("/health")
def health() -> dict:
    return {"ok": True, "version": __version__}


@router.get("/meta")
def meta() -> dict:
    cfg = get_settings()
    report = store.load_report() or {}
    return {
        "version": __version__, "disclaimer": FORECAST_DISCLAIMER,
        "default_threshold": cfg.default_threshold, "geohash_precision": cfg.geohash_precision,
        "model": {"use_gbm": report.get("use_gbm", False), "reason": report.get("reason"),
                  "baseline": report.get("baseline"), "gbm_calibrated": report.get("gbm_calibrated")},
    }


@router.get("/zones")
def list_zones(conn: sqlite3.Connection = Depends(get_conn)) -> list[dict]:
    """Zones with live status. Public so people can pick their area before signing up."""
    now = db.now_ts()
    out = []
    for z in zones_svc.list_zones(conn):
        out.append({**z, **outages.zone_status(conn, z["id"], now)})
    return out


@router.get("/zones/{zone_id}")
def get_zone(zone_id: int, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    zone = zones_svc.get_zone(conn, zone_id)
    if zone is None:
        raise HTTPException(404, "zone_not_found")
    return {**zone, **outages.zone_status(conn, zone["id"], db.now_ts())}


@router.get("/zones/{zone_id}/forecast")
def zone_forecast(zone_id: int, date_: str | None = Query(default=None, alias="date"),
                  conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    try:
        target = date.fromisoformat(date_) if date_ else None
    except ValueError as exc:
        raise HTTPException(400, "invalid_date") from exc
    try:
        return forecast.forecast_zone(conn, zone_id, db.now_ts(), target)
    except LookupError as exc:
        raise HTTPException(404, "zone_not_found") from exc


@router.get("/zones/{zone_id}/outages")
def recent_outages(zone_id: int, days: int = Query(default=3, ge=1, le=30),
                   conn: sqlite3.Connection = Depends(get_conn)) -> list[dict]:
    zone = zones_svc.get_zone(conn, zone_id)
    if zone is None:
        raise HTTPException(404, "zone_not_found")
    since = db.now_ts() - days * 86400
    return [dict(r) for r in conn.execute(
        "SELECT id, started_at, ended_at, source, reporters FROM outages WHERE zone_id = ? AND started_at >= ? "
        "ORDER BY started_at DESC LIMIT 100", (zone["id"], since))]


@router.get("/notices")
def list_notices(zone_id: int | None = None, conn: sqlite3.Connection = Depends(get_conn)) -> list[dict]:
    return notices.list_notices(conn, db.now_ts(), zone_id)
