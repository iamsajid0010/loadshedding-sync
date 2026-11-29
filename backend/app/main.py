"""FastAPI application entry point:  uvicorn app.main:app --reload"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import __version__, db
from .config import get_settings
from .routers import admin, auth, devices, public, user
from .services import accounts


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Create tables on startup and bootstrap the admin from ADMIN_EMAIL / ADMIN_PASSWORD (if set)."""
    cfg = get_settings()
    conn = db.connect(cfg.db_path)
    try:
        db.init_db(conn)
        accounts.ensure_admin(conn, cfg.admin_email, cfg.admin_password, "wh0r2", db.now_ts())
    finally:
        conn.close()
    yield


def create_app() -> FastAPI:
    cfg = get_settings()
    app = FastAPI(
        title="LoadShedding Sync API", version=__version__, lifespan=lifespan,
        description="Outage reports + hardware nodes -> inferred feeder zones -> probabilistic forecast -> action plan.",
    )
    app.add_middleware(CORSMiddleware, allow_origins=list(cfg.cors_origins), allow_credentials=False,
                       allow_methods=["*"], allow_headers=["*"])
    for r in (public.router, auth.router, user.router, devices.router, admin.router):
        app.include_router(r)
    return app


app = create_app()
