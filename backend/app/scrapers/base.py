"""Shared fetch helper: short timeout, size cap, one clear error type."""
from __future__ import annotations

import requests

USER_AGENT = "LoadSheddingSync/1.0 (+planned-maintenance-notices; contact: set-your-email)"
MAX_BYTES = 1_000_000


class ScraperError(Exception):
    """Raised for any network / content problem so callers can degrade gracefully."""


def fetch(url: str, timeout: float = 8.0) -> str:
    try:
        resp = requests.get(url, timeout=timeout, headers={"User-Agent": USER_AGENT})
        resp.raise_for_status()
    except requests.RequestException as exc:
        raise ScraperError(f"could not fetch {url}: {exc.__class__.__name__}: {exc}") from exc
    ctype = resp.headers.get("Content-Type", "")
    if "html" not in ctype and "xml" not in ctype and ctype:
        raise ScraperError(f"unexpected content type: {ctype}")
    return resp.content[:MAX_BYTES].decode(resp.encoding or "utf-8", errors="replace")
