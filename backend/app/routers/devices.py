"""Hardware node API. Each node has its own API key (X-API-Key header).

POST /api/device/heartbeat   periodic "I'm alive" (+ optional voltage); detects restore and low voltage
POST /api/device/mains_lost  last-gasp packet sent from backup power the moment mains disappears
"""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends

from .. import db
from ..deps import device_auth, get_conn, rate_limit
from ..schemas import HeartbeatIn, MainsLostIn
from ..services import devices

router = APIRouter(prefix="/api/device", tags=["device"])


@router.post("/heartbeat")
def heartbeat(body: HeartbeatIn, device: sqlite3.Row = Depends(device_auth),
              conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    rate_limit(f"hb:{device['id']}", 12, 60)   # a node sends ~1/min; anything faster is a bug or abuse
    return devices.heartbeat(conn, device, voltage=body.voltage, battery_v=body.battery_v,
                             mains_ok=body.mains_ok, now=db.now_ts())


@router.post("/mains_lost")
def mains_lost(body: MainsLostIn, device: sqlite3.Row = Depends(device_auth),
               conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    rate_limit(f"ml:{device['id']}", 12, 60)
    return devices.mains_lost(conn, device, voltage=body.voltage, battery_v=body.battery_v, now=db.now_ts())
