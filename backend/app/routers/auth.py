"""Signup (with explicit consent), login, and the current user's settings and saved loads."""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import db
from ..config import get_settings
from ..deps import client_ip, current_user, get_conn, rate_limit
from ..schemas import LoadIn, LoginIn, SettingsIn, SignupIn
from ..security import make_token
from ..services import accounts

router = APIRouter(prefix="/api", tags=["auth"])


def _session(user: sqlite3.Row) -> dict:
    cfg = get_settings()
    return {"token": make_token(user["id"], cfg.secret_key, cfg.token_ttl_s), "user": accounts.public_user(user)}


@router.post("/auth/signup", status_code=201)
def signup(body: SignupIn, request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    cfg = get_settings()
    rate_limit(f"auth:{client_ip(request)}", cfg.auth_attempts_per_10min, 600)
    try:
        user = accounts.signup(conn, identifier=body.identifier, password=body.password, consent=body.consent,
                               geohash=body.geohash, language=body.language, now=db.now_ts())
    except ValueError as exc:
        code = str(exc)
        raise HTTPException(409 if code == "already_registered" else 400, code) from exc
    return _session(user)


@router.post("/auth/login")
def login(body: LoginIn, request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    rate_limit(f"auth:{client_ip(request)}", get_settings().auth_attempts_per_10min, 600)
    user = accounts.login(conn, body.identifier, body.password)
    if user is None:
        raise HTTPException(401, "bad_credentials")
    return _session(user)


@router.get("/me")
def me(user: sqlite3.Row = Depends(current_user)) -> dict:
    return accounts.public_user(user)


@router.patch("/me/settings")
def update_settings(body: SettingsIn, user: sqlite3.Row = Depends(current_user),
                    conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    try:
        accounts.update_settings(conn, user["id"], generator_lph=body.generator_lph, fuel_price=body.fuel_price,
                                 language=body.language, zone_id=body.zone_id, now=db.now_ts())
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return accounts.public_user(conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone())


@router.get("/me/loads")
def list_loads(user: sqlite3.Row = Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT id, name, power_kw, hours, kind FROM user_loads WHERE user_id = ? ORDER BY id", (user["id"],))]


@router.post("/me/loads", status_code=201)
def add_load(body: LoadIn, user: sqlite3.Row = Depends(current_user),
             conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    count = conn.execute("SELECT COUNT(*) FROM user_loads WHERE user_id = ?", (user["id"],)).fetchone()[0]
    if count >= 30:
        raise HTTPException(400, "too_many_loads")
    cur = conn.execute("INSERT INTO user_loads (user_id, name, power_kw, hours, kind, created_at) VALUES (?,?,?,?,?,?)",
                       (user["id"], body.name, body.power_kw, body.hours, body.kind, db.now_ts()))
    conn.commit()
    return {"id": cur.lastrowid, **body.model_dump()}


@router.delete("/me/loads/{load_id}")
def delete_load(load_id: int, user: sqlite3.Row = Depends(current_user),
                conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    cur = conn.execute("DELETE FROM user_loads WHERE id = ? AND user_id = ?", (load_id, user["id"]))
    conn.commit()
    if cur.rowcount == 0:
        raise HTTPException(404, "not_found")
    return {"ok": True}
