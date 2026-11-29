"""Signed-in actions: report power out/back, build an action plan."""
from __future__ import annotations

import sqlite3
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import db
from ..deps import client_ip, current_user, get_conn, rate_limit
from ..schemas import PlanIn, ReportIn
from ..services import forecast, outages, planner

router = APIRouter(prefix="/api", tags=["user"])


@router.post("/reports")
def report_power(body: ReportIn, request: Request, user: sqlite3.Row = Depends(current_user),
                 conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    """One-tap 'Power is out' / 'Power is back'. Rejected reports are still logged (for trust and admin review)."""
    rate_limit(f"report-ip:{client_ip(request)}", 30, 60)  # coarse per-IP guard; per-user rules live in the service
    return outages.submit_report(conn, user=user, kind=body.kind, client_id=body.client_id, now=db.now_ts())


@router.post("/plan")
def make_plan(body: PlanIn, user: sqlite3.Row = Depends(current_user),
              conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    """Forecast + recommended run/charge windows + estimated generator fuel saved (in taka)."""
    try:
        target = date.fromisoformat(body.date) if body.date else None
    except ValueError as exc:
        raise HTTPException(400, "invalid_date") from exc
    try:
        fc = forecast.forecast_zone(conn, body.zone_id or user["zone_id"], db.now_ts(), target)
    except LookupError as exc:
        raise HTTPException(404, "zone_not_found") from exc

    if body.loads is not None:
        loads = [planner.Load(l.name, l.power_kw, l.hours, l.kind) for l in body.loads]
    else:
        loads = [planner.Load(r["name"], r["power_kw"], r["hours"], r["kind"]) for r in conn.execute(
            "SELECT name, power_kw, hours, kind FROM user_loads WHERE user_id = ? ORDER BY id", (user["id"],))]
    lph = body.generator_lph if body.generator_lph is not None else (user["generator_lph"] or 0.0)
    price = body.fuel_price if body.fuel_price is not None else (user["fuel_price"] or 0.0)
    try:
        result = planner.plan([h["p"] for h in fc["hours"]], loads, lph, price)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"date": fc["date"], "zone_id": fc["zone_id"], "model": fc["model"], "confidence": fc["confidence"],
            "disclaimer": fc["disclaimer"], "windows": fc["windows"], **result}
