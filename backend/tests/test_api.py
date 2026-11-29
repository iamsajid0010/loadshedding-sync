"""HTTP-level tests. They need fastapi + httpx (see requirements-dev.txt) and skip otherwise."""
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from app import db, synthetic  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.main import create_app  # noqa: E402


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("ADMIN_EMAIL", "boss@example.com")
    monkeypatch.setenv("ADMIN_PASSWORD", "boss-pass-1")
    with TestClient(create_app()) as c:
        yield c


def signup(client, ident="owner@example.com", gh="wh0r2kx9"):
    r = client.post("/api/auth/signup", json={"identifier": ident, "password": "password1", "consent": True,
                                              "geohash": gh, "language": "bn"})
    assert r.status_code == 201, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}, r.json()["user"]


def test_health_and_meta(client):
    assert client.get("/api/health").json()["ok"] is True
    assert "probabilistic" in client.get("/api/meta").json()["disclaimer"]


def test_signup_needs_consent_and_rejects_precise_coordinates(client):
    base = {"identifier": "a@b.co", "password": "password1", "geohash": "wh0r2", "language": "en"}
    assert client.post("/api/auth/signup", json={**base, "consent": False}).status_code == 400
    assert client.post("/api/auth/signup", json={**base, "consent": True, "lat": 23.81, "lon": 90.41}).status_code == 422


def test_login_and_me(client):
    headers, user = signup(client)
    assert user["geohash"] == "wh0r2"
    assert client.get("/api/me", headers=headers).json()["identifier"] == "owner@example.com"
    assert client.post("/api/auth/login", json={"identifier": "owner@example.com", "password": "nope-nope"}).status_code == 401
    assert client.get("/api/me").status_code == 401


def test_report_flow_and_device_endpoints(client):
    headers, user = signup(client)
    r = client.post("/api/reports", headers=headers, json={"kind": "out", "client_id": "browser-12345678"})
    assert r.status_code == 200 and r.json()["accepted"] is True
    assert r.json()["status"]["status"] == "outage"            # lone member -> threshold 1

    admin = client.post("/api/auth/login", json={"identifier": "boss@example.com", "password": "boss-pass-1"}).json()
    ah = {"Authorization": "Bearer " + admin["token"]}
    assert client.get("/api/admin/overview", headers=headers).status_code == 403
    dev = client.post("/api/admin/devices", headers=ah, json={"name": "node-1", "geohash": "wh0q7"}).json()
    key = {"X-API-Key": dev["api_key"]}
    assert client.post("/api/device/heartbeat", json={"voltage": 229}).status_code == 401
    assert client.post("/api/device/heartbeat", headers=key, json={"voltage": 229}).json()["mains_state"] == "ok"
    lost = client.post("/api/device/mains_lost", headers=key, json={"voltage": 0}).json()
    assert lost["mains_state"] == "lost" and lost["events"] == ["mains_lost"]
    low = client.post("/api/device/heartbeat", headers=key, json={"voltage": 170}).json()
    assert low["low_voltage"] is True


def test_admin_notice_and_scraper_fails_gracefully(client, monkeypatch):
    monkeypatch.setattr("app.scrapers.example_notice_scraper.fetch",
                        lambda url: (_ for _ in ()).throw(__import__("app.scrapers.base", fromlist=["x"]).ScraperError("offline")))
    admin = client.post("/api/auth/login", json={"identifier": "boss@example.com", "password": "boss-pass-1"}).json()
    ah = {"Authorization": "Bearer " + admin["token"]}
    n = client.post("/api/admin/notices", headers=ah, json={"title": "Maintenance", "starts_at": "2030-01-01T10:00",
                                                             "ends_at": "2030-01-01T12:00"})
    assert n.status_code == 201
    assert client.get("/api/notices").json()[0]["title"] == "Maintenance"
    res = client.post("/api/admin/scrape", headers=ah).json()
    assert res["ok"] is False and "offline" in res["error"]


def test_forecast_and_plan_with_synthetic_data(client):
    conn = db.connect(get_settings().db_path)
    synthetic.generate(conn, days=60, seed=5)
    conn.close()
    zones = client.get("/api/zones").json()
    assert len(zones) >= 5
    fc = client.get(f"/api/zones/{zones[0]['id']}/forecast").json()
    assert len(fc["hours"]) == 24 and "disclaimer" in fc and fc["confidence"]["level"]
    r = client.post("/api/auth/login", json={"identifier": "demo.mirpur.1@example.com", "password": "demo1234"})
    h = {"Authorization": "Bearer " + r.json()["token"]}
    plan = client.post("/api/plan", headers=h, json={"loads": [{"name": "Pump", "power_kw": 5, "hours": 3}],
                                                     "generator_lph": 5, "fuel_price": 115}).json()
    assert plan["recommendations"][0]["name"] == "Pump" and plan["fuel"]["taka_saved"] >= 0
