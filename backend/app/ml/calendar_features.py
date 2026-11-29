"""Calendar and weather-proxy features that need no external service.

* Bangladesh's weekend is Friday + Saturday.
* Holidays: fixed national days plus APPROXIMATE moon-dependent ranges (Eid etc.).
  The ranges are a convenience for the model's holiday flag, not an official
  calendar - edit APPROX_RANGES to match the government gazette.
* Temperature: monthly climatology for Dhaka (mean daily maximum, deg C), smoothly
  interpolated. Swap `temp_for` for a real forecast API if you have one.
"""
from __future__ import annotations

import calendar
import math
from datetime import date

# (month, day) holidays that fall on the same date every year
FIXED_HOLIDAYS = {(2, 21), (3, 26), (4, 14), (5, 1), (12, 16), (12, 25)}

# Inclusive date ranges, approximate (moon-sighting dependent). Edit as needed.
APPROX_RANGES = [
    (date(2025, 3, 30), date(2025, 4, 2)), (date(2025, 6, 5), date(2025, 6, 9)), (date(2025, 10, 1), date(2025, 10, 2)),
    (date(2026, 3, 19), date(2026, 3, 23)), (date(2026, 5, 26), date(2026, 5, 30)), (date(2026, 10, 19), date(2026, 10, 21)),
    (date(2027, 3, 8), date(2027, 3, 12)), (date(2027, 5, 15), date(2027, 5, 19)),
]

_MONTHLY_MAX_C = [25.5, 28.5, 32.5, 34.5, 34.0, 32.5, 31.8, 32.0, 31.8, 31.2, 29.3, 26.5]


def is_weekend(d: date) -> bool:
    return d.weekday() in (4, 5)  # Mon=0 ... Fri=4, Sat=5


def is_holiday(d: date) -> bool:
    if (d.month, d.day) in FIXED_HOLIDAYS:
        return True
    return any(a <= d <= b for a, b in APPROX_RANGES)


def temp_for(d: date) -> float:
    """Typical daily-maximum temperature for the date (linear between mid-month anchors)."""
    pos = d.month - 1 + (d.day - 1) / calendar.monthrange(d.year, d.month)[1] - 0.5
    i = math.floor(pos)
    f = pos - i
    a, b = _MONTHLY_MAX_C[i % 12], _MONTHLY_MAX_C[(i + 1) % 12]
    return a + (b - a) * f
