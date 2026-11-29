"""Signup, login and per-user settings (consent and coarse location enforced here)."""
from __future__ import annotations

import sqlite3

from .. import geo
from ..config import get_settings
from ..security import hash_password, normalize_identifier, verify_password
from . import zones as zones_svc

CONSENT_VERSION = "2026-11-v1"


def signup(conn: sqlite3.Connection, *, identifier: str, password: str, consent: bool, geohash: str,
           language: str, now: int, is_admin: bool = False) -> sqlite3.Row:
    """Create an account. Raises ValueError with a short code on bad input."""
    if not consent:
        raise ValueError("consent_required")
    if len(password) < 8:
        raise ValueError("weak_password")
    ident, kind = normalize_identifier(identifier)
    gh = geo.coarsen(geohash.strip().lower(), get_settings().geohash_precision)
    if not geo.is_valid(gh):
        raise ValueError("invalid_geohash")
    if conn.execute("SELECT 1 FROM users WHERE identifier = ?", (ident,)).fetchone():
        raise ValueError("already_registered")
    zone_id = zones_svc.ensure_cell_zone(conn, gh, now)
    cur = conn.execute(
        "INSERT INTO users (identifier, id_kind, password_hash, geohash, zone_id, language, consent_version, "
        "consent_at, is_admin, created_at, last_active_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (ident, kind, hash_password(password), gh, zone_id, language if language in ("bn", "en") else "bn",
         CONSENT_VERSION, now, int(is_admin), now, now))
    conn.commit()
    return conn.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()


def login(conn: sqlite3.Connection, identifier: str, password: str) -> sqlite3.Row | None:
    try:
        ident, _ = normalize_identifier(identifier)
    except ValueError:
        return None
    row = conn.execute("SELECT * FROM users WHERE identifier = ?", (ident,)).fetchone()
    return row if row and verify_password(password, row["password_hash"]) else None


def ensure_admin(conn: sqlite3.Connection, email: str, password: str, geohash: str, now: int) -> None:
    """Create the bootstrap admin from ADMIN_EMAIL / ADMIN_PASSWORD if it does not exist yet."""
    if not email or not password:
        return
    ident, _ = normalize_identifier(email)
    if conn.execute("SELECT 1 FROM users WHERE identifier = ?", (ident,)).fetchone():
        return
    signup(conn, identifier=email, password=password, consent=True, geohash=geohash,
           language="en", now=now, is_admin=True)


def public_user(row: sqlite3.Row) -> dict:
    """Fields safe to send to the account owner (never the password hash)."""
    return {
        "id": row["id"], "identifier": row["identifier"], "zone_id": row["zone_id"], "geohash": row["geohash"],
        "language": row["language"], "trust": round(row["trust"], 2), "is_admin": bool(row["is_admin"]),
        "generator_lph": row["generator_lph"], "fuel_price": row["fuel_price"],
        "consent_version": row["consent_version"],
    }


def update_settings(conn: sqlite3.Connection, user_id: int, *, generator_lph: float | None,
                    fuel_price: float | None, language: str | None, zone_id: int | None, now: int) -> None:
    if generator_lph is not None and not (0 <= generator_lph <= 500):
        raise ValueError("invalid_generator")
    if fuel_price is not None and not (0 <= fuel_price <= 1000):
        raise ValueError("invalid_price")
    if zone_id is not None:
        zone = zones_svc.get_zone(conn, zone_id)
        if zone is None or not zone["cells"]:
            raise ValueError("zone_not_found")
        zone_id = zone["id"]
        conn.execute("UPDATE users SET zone_id = ?, geohash = ? WHERE id = ?", (zone_id, zone["cells"][0], user_id))
    if generator_lph is not None:
        conn.execute("UPDATE users SET generator_lph = ? WHERE id = ?", (generator_lph, user_id))
    if fuel_price is not None:
        conn.execute("UPDATE users SET fuel_price = ? WHERE id = ?", (fuel_price, user_id))
    if language in ("bn", "en"):
        conn.execute("UPDATE users SET language = ? WHERE id = ?", (language, user_id))
    conn.commit()
