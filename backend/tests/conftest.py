"""Shared fixtures: every test gets a fresh in-memory database and clean settings."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import db  # noqa: E402

NOW = 1_800_000_000  # fixed "current time" so tests are deterministic


@pytest.fixture()
def conn():
    c = db.connect(":memory:")
    db.init_db(c)
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    for k in ("OUTAGE_THRESHOLD", "REPORTS_PER_HOUR", "LOW_VOLTAGE_V"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("MODEL_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("SECRET_KEY", "test-secret")


@pytest.fixture()
def now():
    return NOW


def make_user(conn, name: str, geohash: str = "wh0r2", now: int = NOW, trust: float = 0.6):
    """Create a consenting user directly via the service layer."""
    from app.services import accounts
    u = accounts.signup(conn, identifier=f"{name}@example.com", password="password1", consent=True,
                        geohash=geohash, language="en", now=now - 86400)
    if trust != 0.5:
        conn.execute("UPDATE users SET trust = ? WHERE id = ?", (trust, u["id"]))
        conn.commit()
    return conn.execute("SELECT * FROM users WHERE id = ?", (u["id"],)).fetchone()


def refresh(conn, user):
    return conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
