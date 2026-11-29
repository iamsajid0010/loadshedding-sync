"""EXAMPLE scraper for planned-maintenance notices.

This is a template, not a connector to a real utility: every utility publishes
notices differently. Point NOTICE_SOURCE_URL at a page you are allowed to read
and adapt `parse_notices` to its markup. The assumed markup is:

    <article class="notice">
      <h3>Feeder maintenance</h3>
      <span class="area">Mirpur</span>
      <time class="start" datetime="2026-12-01T10:00">...</time>
      <time class="end"   datetime="2026-12-01T13:00">...</time>
      <a href="/notices/12">details</a>
    </article>

Be polite: respect robots.txt and the site's terms, keep request rates low.
`run()` never raises; it returns {"ok": False, "error": ...} when anything goes wrong.
"""
from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .. import timeutil
from ..services import notices as notices_svc
from .base import ScraperError, fetch

DEFAULT_URL = "https://example.org/planned-maintenance"  # placeholder: expected to fail gracefully


@dataclass
class ScrapedNotice:
    title: str
    area: str
    starts_at: int
    ends_at: int
    url: str | None


def parse_notices(html: str, base_url: str = "") -> list[ScrapedNotice]:
    """Extract notices from the assumed markup; skips entries it cannot understand."""
    soup = BeautifulSoup(html, "html.parser")
    found: list[ScrapedNotice] = []
    for art in soup.select("article.notice"):
        title = art.find(["h1", "h2", "h3", "h4"])
        start = art.select_one("time.start[datetime]")
        end = art.select_one("time.end[datetime]")
        if not (title and start and end):
            continue
        try:
            s, e = timeutil.parse_local_datetime(start["datetime"]), timeutil.parse_local_datetime(end["datetime"])
        except ValueError:
            continue
        if e <= s:
            continue
        area = art.select_one(".area")
        link = art.find("a", href=True)
        found.append(ScrapedNotice(
            title=title.get_text(strip=True), area=area.get_text(strip=True) if area else "",
            starts_at=s, ends_at=e, url=urljoin(base_url, link["href"]) if link else None))
    return found


def _match_zone(conn: sqlite3.Connection, area: str) -> int | None:
    """Map a free-text area to a zone by name; unmatched notices apply to every zone."""
    if not area:
        return None
    row = conn.execute("SELECT id FROM zones WHERE merged_into IS NULL AND lower(name) LIKE ? ORDER BY id LIMIT 1",
                       (f"%{area.lower()}%",)).fetchone()
    return row["id"] if row else None


def run(conn: sqlite3.Connection, now: int, url: str | None = None) -> dict:
    """Fetch + parse + store. Returns a status dict; never raises."""
    url = url or os.environ.get("NOTICE_SOURCE_URL", DEFAULT_URL)
    try:
        html = fetch(url)
    except ScraperError as exc:
        return {"ok": False, "imported": 0, "found": 0, "error": str(exc)}
    try:
        items = parse_notices(html, url)
    except Exception as exc:  # parsing must never take the server down
        return {"ok": False, "imported": 0, "found": 0, "error": f"parse failed: {exc}"}
    imported = 0
    for it in items:
        dup = conn.execute("SELECT 1 FROM notices WHERE source = 'scraper' AND title = ? AND starts_at = ? AND ends_at = ?",
                           (it.title, it.starts_at, it.ends_at)).fetchone()
        if dup:
            continue
        try:
            notices_svc.create_notice(conn, title=it.title, body=it.area or None, zone_id=_match_zone(conn, it.area),
                                      starts_at=it.starts_at, ends_at=it.ends_at, source="scraper", url=it.url, now=now)
            imported += 1
        except ValueError:
            continue
    if not items:
        return {"ok": True, "imported": 0, "found": 0, "error": None, "note": "page fetched but no notices matched"}
    return {"ok": True, "imported": imported, "found": len(items), "error": None}
