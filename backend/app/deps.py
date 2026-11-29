"""FastAPI dependencies: DB connection, authentication, rate limiting."""
from __future__ import annotations

import sqlite3
from collections.abc import Iterator

from fastapi import Depends, Header, HTTPException, Request

from . import db
from .config import get_settings
from .security import RateLimiter, parse_token
from .services import devices as devices_svc

limiter = RateLimiter()


def get_conn() -> Iterator[sqlite3.Connection]:
    conn = db.connect(get_settings().db_path)
    try:
        yield conn
    finally:
        conn.close()


def current_user(authorization: str | None = Header(default=None),
                 conn: sqlite3.Connection = Depends(get_conn)) -> sqlite3.Row:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "not_authenticated")
    user_id = parse_token(authorization[7:].strip(), get_settings().secret_key)
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone() if user_id else None
    if row is None:
        raise HTTPException(401, "invalid_token")
    return row


def admin_user(user: sqlite3.Row = Depends(current_user)) -> sqlite3.Row:
    if not user["is_admin"]:
        raise HTTPException(403, "admin_only")
    return user


def device_auth(x_api_key: str | None = Header(default=None),
                conn: sqlite3.Connection = Depends(get_conn)) -> sqlite3.Row:
    """Hardware nodes authenticate with their own API key in the X-API-Key header."""
    row = devices_svc.authenticate(conn, x_api_key) if x_api_key else None
    if row is None:
        raise HTTPException(401, "invalid_api_key")
    return row


def client_ip(request: Request) -> str:
    # Behind a reverse proxy, configure uvicorn --proxy-headers so request.client is the real address.
    return request.client.host if request.client else "unknown"


def rate_limit(key: str, limit: int, window_s: float) -> None:
    if not limiter.allow(key, limit, window_s):
        raise HTTPException(429, "rate_limited")
