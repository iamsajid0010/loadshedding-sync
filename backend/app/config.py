"""Runtime settings, read from environment variables on every call.

Reading the environment lazily (instead of at import time) keeps tests simple:
they can monkeypatch variables without reloading modules.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]

# Public-facing text shown next to every forecast (the UI translates it).
FORECAST_DISCLAIMER = "Predictions are probabilistic estimates, not guarantees."


@dataclass(frozen=True)
class Settings:
    db_path: str
    model_dir: str
    secret_key: str
    token_ttl_s: int
    cors_origins: tuple[str, ...]
    admin_email: str
    admin_password: str
    # Outage logic
    default_threshold: int          # distinct reporters needed to log an outage (lower in sparse zones)
    geohash_precision: int          # coarse location only: 5 chars ~ 5 km cell
    # Hardware nodes
    heartbeat_interval_s: int
    missed_heartbeats: int          # silence longer than interval * missed => "silent" (ambiguous)
    low_voltage_v: float            # below this (but above brownout floor) => low-voltage event
    # Abuse controls
    reports_per_hour: int           # per user
    auth_attempts_per_10min: int    # per IP


def get_settings() -> Settings:
    env = os.environ.get
    origins = env("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    return Settings(
        db_path=env("DATABASE_PATH", str(BASE_DIR / "data" / "loadshedding.db")),
        model_dir=env("MODEL_DIR", str(BASE_DIR / "data" / "models")),
        secret_key=env("SECRET_KEY", "dev-secret-change-me"),
        token_ttl_s=int(env("TOKEN_TTL_HOURS", "72")) * 3600,
        cors_origins=tuple(o.strip() for o in origins.split(",") if o.strip()),
        admin_email=env("ADMIN_EMAIL", ""),
        admin_password=env("ADMIN_PASSWORD", ""),
        default_threshold=int(env("OUTAGE_THRESHOLD", "3")),
        geohash_precision=int(env("GEOHASH_PRECISION", "5")),
        heartbeat_interval_s=int(env("HEARTBEAT_INTERVAL_S", "60")),
        missed_heartbeats=int(env("MISSED_HEARTBEATS", "3")),
        low_voltage_v=float(env("LOW_VOLTAGE_V", "180")),
        reports_per_hour=int(env("REPORTS_PER_HOUR", "6")),
        auth_attempts_per_10min=int(env("AUTH_ATTEMPTS_PER_10MIN", "20")),
    )
