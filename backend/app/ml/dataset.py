"""Turn logged outages into a dense (zone x day x hour) training grid."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np

from .. import timeutil
from . import calendar_features as cal

LABEL_MIN_MINUTES = 15.0  # an hour counts as "outage hour" if power was out for >= 15 minutes of it


@dataclass
class History:
    zone_ids: list[int]
    days: list[date]            # complete local days, ascending and contiguous
    minutes: np.ndarray         # [Z, D, 24] minutes of outage inside each local hour (0..60)
    temp: np.ndarray            # [D] daily max temperature (deg C)
    holiday: np.ndarray         # [D] 0/1

    @property
    def labels(self) -> np.ndarray:
        return (self.minutes >= LABEL_MIN_MINUTES).astype(np.float32)

    @property
    def weekdays(self) -> np.ndarray:
        return np.array([d.weekday() for d in self.days])

    def zone_index(self, zone_id: int) -> int | None:
        return self.zone_ids.index(zone_id) if zone_id in self.zone_ids else None


def _accumulate(minutes: np.ndarray, zi: int, start: int, end: int, day0: int, n_days: int) -> None:
    """Spread one outage interval [start, end) over the hour cells it touches."""
    t = max(start, day0)
    end = min(end, day0 + n_days * 86400)
    while t < end:
        idx = (t - day0) // 3600
        seg_end = min(end, day0 + (idx + 1) * 3600)
        minutes[zi, idx // 24, idx % 24] += (seg_end - t) / 60.0
        t = seg_end


def build_history(conn: sqlite3.Connection, now: int, zone_ids: list[int] | None = None) -> History | None:
    """Build the grid up to *yesterday* (local). Returns None when there is no outage data."""
    if zone_ids is None:
        zone_ids = [r["id"] for r in conn.execute("SELECT id FROM zones WHERE merged_into IS NULL ORDER BY id")]
    first = conn.execute("SELECT MIN(started_at) FROM outages").fetchone()[0]
    if first is None or not zone_ids:
        return None
    last_day = timeutil.local_date(now) - timedelta(days=1)
    first_day = timeutil.local_date(first)
    if first_day > last_day:
        return None
    n_days = (last_day - first_day).days + 1
    days = [first_day + timedelta(days=i) for i in range(n_days)]
    day0 = timeutil.local_midnight_ts(first_day)
    minutes = np.zeros((len(zone_ids), n_days, 24), dtype=np.float32)
    index = {z: i for i, z in enumerate(zone_ids)}
    for r in conn.execute("SELECT zone_id, started_at, ended_at FROM outages"):
        zi = index.get(r["zone_id"])
        if zi is not None:
            _accumulate(minutes, zi, r["started_at"], r["ended_at"] or now, day0, n_days)
    np.clip(minutes, 0, 60, out=minutes)

    ctx = {r["day"]: (r["temp_c"], r["is_holiday"])
           for r in conn.execute("SELECT day, temp_c, is_holiday FROM daily_context")}
    temp = np.zeros(n_days, dtype=np.float32)
    hol = np.zeros(n_days, dtype=np.float32)
    for i, d in enumerate(days):
        t, h = ctx.get(d.isoformat(), (None, None))
        temp[i] = cal.temp_for(d) if t is None else t
        hol[i] = float(cal.is_holiday(d)) if h is None else float(h)
    return History(zone_ids, days, minutes, temp, hol)
