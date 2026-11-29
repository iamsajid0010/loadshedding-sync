"""Tomorrow's hourly outage probabilities for a zone (probabilities, never exact times)."""
from __future__ import annotations

import sqlite3
from datetime import date

import numpy as np

from .. import timeutil
from ..config import FORECAST_DISCLAIMER
from ..ml import baseline as base_mod
from ..ml import calendar_features as cal
from ..ml import gbm, store
from ..ml.dataset import build_history
from ..ml.train import MIN_DAYS_BASELINE, MIN_DAYS_GBM
from . import planner
from . import zones as zones_svc

PRIOR_P = 0.15       # used only when a zone has no usable history at all
PLANNED_P = 0.95     # hours inside a planned-maintenance notice


def _planned_hours(conn: sqlite3.Connection, zone_id: int, target: date) -> tuple[set[int], list[dict]]:
    """Hours of `target` that overlap a planned-maintenance notice (>= 15 minutes)."""
    day0 = timeutil.local_midnight_ts(target)
    hours: set[int] = set()
    notices: list[dict] = []
    for n in conn.execute(
        "SELECT id, title, starts_at, ends_at FROM notices WHERE (zone_id = ? OR zone_id IS NULL) "
        "AND ends_at > ? AND starts_at < ? ORDER BY starts_at", (zone_id, day0, day0 + 86400)):
        notices.append(dict(n))
        for h in range(24):
            hs = day0 + h * 3600
            if min(hs + 3600, n["ends_at"]) - max(hs, n["starts_at"]) >= 900:
                hours.add(h)
    return hours, notices


def forecast_zone(conn: sqlite3.Connection, zone_id: int, now: int, target: date | None = None,
                  use_notices: bool = True) -> dict:
    """Hourly probabilities for `target` (default: tomorrow, local time) with windows and confidence.

    `use_notices=False` skips the planned-maintenance overlay (used when exporting demo data,
    where the overlay is re-applied in the browser relative to the viewer's own date).
    """
    zone = zones_svc.get_zone(conn, zone_id)
    if zone is None:
        raise LookupError("zone_not_found")
    zone_id = zone["id"]
    target = target or timeutil.tomorrow(now)

    hist = build_history(conn, now)
    zi = hist.zone_index(zone_id) if hist else None
    model, n_obs, days = "prior", 0.0, 0
    p = np.full(24, PRIOR_P)
    if hist is not None and zi is not None and len(hist.days) >= MIN_DAYS_BASELINE:
        days = len(hist.days)
        labels = hist.labels
        p, n_obs = base_mod.BaselineModel().fit(labels, hist.weekdays).predict_day(zi, target.weekday())
        model = "baseline"
        bundle = store.load_bundle()
        if bundle and bundle.get("use_gbm") and days >= MIN_DAYS_GBM:
            prior = labels[zi:zi + 1].mean(axis=1)
            days_ext = hist.days + [target]
            temp_ext = np.append(hist.temp, cal.temp_for(target))
            hol_ext = np.append(hist.holiday, float(cal.is_holiday(target)))
            x = gbm.feature_tensor(labels[zi:zi + 1], days_ext, temp_ext, hol_ext, prior)
            p = gbm.predict(bundle, x[0, -1])
            model = "gbm"

    lo, hi = base_mod.interval(p, n_obs)
    planned, notices = _planned_hours(conn, zone_id, target) if use_notices else (set(), [])
    for h in planned:  # planned maintenance is the one thing utility notices may set
        p[h], lo[h], hi[h] = max(p[h], PLANNED_P), max(lo[h], PLANNED_P), 1.0

    score = base_mod.confidence_score(n_obs)
    hours = [{"hour": h, "p": round(float(p[h]), 3), "lo": round(float(lo[h]), 3),
              "hi": round(float(hi[h]), 3), "planned": h in planned} for h in range(24)]
    return {
        "zone_id": zone_id, "zone_name": zone["name"], "date": target.isoformat(),
        "weekday": target.weekday(), "model": model, "data_days": days,
        "confidence": {"level": base_mod.confidence_level(score), "score": round(score, 3),
                       "same_weekdays_observed": int(n_obs)},
        "hours": hours,
        "windows": planner.windows_from_hourly([h["p"] for h in hours]),
        "planned_notices": notices,
        "disclaimer": FORECAST_DISCLAIMER,
        "generated_at": now,
    }
