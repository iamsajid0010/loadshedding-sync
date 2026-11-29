"""Notices and the example scraper (must fail gracefully, parse the documented markup)."""
import pytest
import requests

from app.scrapers import base, example_notice_scraper as scraper
from app.services import notices, zones
from conftest import NOW

HTML = """
<html><body>
<article class="notice"><h3>Feeder maintenance</h3><span class="area">Mirpur</span>
 <time class="start" datetime="2026-12-01T10:00">x</time><time class="end" datetime="2026-12-01T13:00">y</time>
 <a href="/notices/12">details</a></article>
<article class="notice"><h3>Broken entry</h3><time class="start" datetime="not-a-date">x</time></article>
<article class="notice"><h3>Backwards</h3><time class="start" datetime="2026-12-02T10:00"></time><time class="end" datetime="2026-12-02T09:00"></time></article>
</body></html>
"""


def test_parse_skips_bad_entries_and_resolves_links():
    items = scraper.parse_notices(HTML, "https://utility.example/list")
    assert len(items) == 1
    n = items[0]
    assert n.title == "Feeder maintenance" and n.area == "Mirpur" and n.url == "https://utility.example/notices/12"
    assert n.ends_at - n.starts_at == 3 * 3600


def test_run_imports_once_and_matches_zone_by_name(conn, monkeypatch):
    zid = zones.ensure_cell_zone(conn, "wh0r2", NOW, "Mirpur Freelance Hub")
    monkeypatch.setattr(scraper, "fetch", lambda url: HTML)
    r1 = scraper.run(conn, NOW, "https://utility.example/list")
    r2 = scraper.run(conn, NOW, "https://utility.example/list")          # second run must not duplicate
    assert r1 == {"ok": True, "imported": 1, "found": 1, "error": None}
    assert r2["imported"] == 0
    row = conn.execute("SELECT * FROM notices").fetchone()
    assert row["zone_id"] == zid and row["source"] == "scraper"


def test_run_fails_gracefully_on_network_error(conn, monkeypatch):
    def boom(url, **kw):
        raise requests.ConnectionError("no network")
    monkeypatch.setattr(base.requests, "get", boom)
    res = scraper.run(conn, NOW, "https://unreachable.invalid/")
    assert res["ok"] is False and res["imported"] == 0 and "ConnectionError" in res["error"]


def test_run_handles_garbage_and_empty_pages(conn, monkeypatch):
    monkeypatch.setattr(scraper, "fetch", lambda url: "\x00\x01 not html at all <<<")
    assert scraper.run(conn, NOW, "u")["ok"] is True
    monkeypatch.setattr(scraper, "fetch", lambda url: "")
    assert scraper.run(conn, NOW, "u")["imported"] == 0


def test_manual_notice_validation_and_listing(conn):
    zid = zones.ensure_cell_zone(conn, "wh0r2", NOW)
    nid = notices.create_notice(conn, title="Maintenance", body=None, zone_id=zid, starts_at=NOW + 100, ends_at=NOW + 4000, now=NOW)
    assert [n["id"] for n in notices.list_notices(conn, NOW, zid)] == [nid]
    for start, end in ((NOW, NOW), (NOW + 10, NOW), (NOW, NOW + 30 * 86400)):
        with pytest.raises(ValueError):
            notices.create_notice(conn, title="x", body=None, zone_id=None, starts_at=start, ends_at=end, now=NOW)
    with pytest.raises(ValueError):
        notices.create_notice(conn, title=" ", body=None, zone_id=None, starts_at=NOW, ends_at=NOW + 5, now=NOW)
    assert notices.delete_notice(conn, nid) and not notices.delete_notice(conn, nid)
