"""Admin: notices (manual + example scraper), devices, recent reports, reporter trust/flagging, clustering."""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query

from .. import db, timeutil
from ..deps import admin_user, get_conn
from ..schemas import DeviceIn, FlagIn, NoticeIn
from ..scrapers import example_notice_scraper
from ..services import devices as devices_svc
from ..services import notices, trust
from ..services import zones as zones_svc

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(admin_user)])


@router.get("/overview")
def overview(conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    now, day = db.now_ts(), db.now_ts() - 86400
    one = lambda sql, *a: conn.execute(sql, a).fetchone()[0]  # noqa: E731
    return {
        "users": one("SELECT COUNT(*) FROM users WHERE is_admin = 0"),
        "flagged": one("SELECT COUNT(*) FROM users WHERE flagged = 1"),
        "devices": one("SELECT COUNT(*) FROM devices WHERE active = 1"),
        "reports_24h": one("SELECT COUNT(*) FROM reports WHERE created_at > ?", day),
        "rejected_24h": one("SELECT COUNT(*) FROM reports WHERE created_at > ? AND accepted = 0", day),
        "open_outages": one("SELECT COUNT(*) FROM outages WHERE ended_at IS NULL"),
        "zones": len(zones_svc.list_zones(conn)), "generated_at": now,
    }


# ----------------------------------------------------------------------- notices
@router.get("/notices")
def list_notices(conn: sqlite3.Connection = Depends(get_conn)) -> list[dict]:
    return notices.list_notices(conn, db.now_ts(), include_past=True)[-100:]


@router.post("/notices", status_code=201)
def add_notice(body: NoticeIn, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    try:
        nid = notices.create_notice(
            conn, title=body.title, body=body.body, zone_id=body.zone_id,
            starts_at=timeutil.parse_local_datetime(body.starts_at), ends_at=timeutil.parse_local_datetime(body.ends_at),
            now=db.now_ts())
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"id": nid}


@router.delete("/notices/{notice_id}")
def remove_notice(notice_id: int, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    if not notices.delete_notice(conn, notice_id):
        raise HTTPException(404, "not_found")
    return {"ok": True}


@router.post("/scrape")
def run_scraper(conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    """Runs the example scraper once. Always answers 200 with {ok, error}: failure is a normal outcome."""
    return example_notice_scraper.run(conn, db.now_ts())


# ----------------------------------------------------------------------- devices
@router.get("/devices")
def list_devices(conn: sqlite3.Connection = Depends(get_conn)) -> list[dict]:
    now = db.now_ts()
    return [devices_svc.device_view(r, now) for r in conn.execute("SELECT * FROM devices ORDER BY id")]


@router.post("/devices", status_code=201)
def add_device(body: DeviceIn, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    """Register a node. The API key is returned ONCE; only its hash is stored."""
    try:
        device_id, key = devices_svc.create_device(conn, body.name, body.geohash, None, db.now_ts())
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"id": device_id, "api_key": key}


@router.delete("/devices/{device_id}")
def deactivate_device(device_id: int, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    cur = conn.execute("UPDATE devices SET active = 0 WHERE id = ?", (device_id,))
    conn.commit()
    if cur.rowcount == 0:
        raise HTTPException(404, "not_found")
    return {"ok": True}


# ----------------------------------------------------------------------- reports & reporters
@router.get("/reports")
def recent_reports(limit: int = Query(default=60, ge=1, le=300), rejected_only: bool = False,
                   conn: sqlite3.Connection = Depends(get_conn)) -> list[dict]:
    now = db.now_ts()
    sql = ("SELECT r.id, r.zone_id, r.kind, r.source, r.accepted, r.reject_reason, r.created_at, r.user_id, "
           "r.device_id, u.identifier FROM reports r LEFT JOIN users u ON u.id = r.user_id ")
    if rejected_only:
        sql += "WHERE r.accepted = 0 "
    rows = conn.execute(sql + "ORDER BY r.created_at DESC, r.id DESC LIMIT ?", (limit,)).fetchall()
    return [{
        "id": r["id"], "zone_id": r["zone_id"], "kind": r["kind"], "source": r["source"],
        "accepted": bool(r["accepted"]), "reason": r["reject_reason"], "min_ago": round((now - r["created_at"]) / 60),
        "who": trust.mask_identifier(r["identifier"]) if r["identifier"] else f"node #{r['device_id']}",
        "user_id": r["user_id"],
    } for r in rows]


@router.get("/reporters")
def reporters(conn: sqlite3.Connection = Depends(get_conn)) -> list[dict]:
    return trust.reporter_report(conn, db.now_ts())


@router.post("/reporters/{user_id}/flag")
def flag_reporter(user_id: int, body: FlagIn, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    cur = conn.execute("UPDATE users SET flagged = ? WHERE id = ? AND is_admin = 0", (int(body.flagged), user_id))
    conn.commit()
    if cur.rowcount == 0:
        raise HTTPException(404, "not_found")
    return {"ok": True, "flagged": body.flagged}


@router.post("/cluster")
def run_clustering(conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    """Re-infer feeder zones from co-outage evidence (safe to run repeatedly)."""
    return {"merges": zones_svc.cluster_zones(conn, db.now_ts())}
