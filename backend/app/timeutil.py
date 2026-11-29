"""Local-time helpers. Bangladesh uses a fixed UTC+6 offset (no daylight saving)."""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta, timezone

BD_OFFSET_S = 6 * 3600


def to_local(ts: int) -> datetime:
    """UNIX seconds -> naive datetime in Bangladesh local time."""
    return datetime.fromtimestamp(ts + BD_OFFSET_S, tz=timezone.utc).replace(tzinfo=None)


def local_date(ts: int) -> date:
    return to_local(ts).date()


def local_hour(ts: int) -> int:
    return to_local(ts).hour


def local_midnight_ts(d: date) -> int:
    """UNIX seconds of 00:00 local time on date d."""
    return calendar.timegm(d.timetuple()) - BD_OFFSET_S


def tomorrow(now: int) -> date:
    return local_date(now) + timedelta(days=1)


def parse_local_datetime(text: str) -> int:
    """Parse 'YYYY-MM-DDTHH:MM' (local time) or an ISO string with offset into UNIX seconds."""
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is not None:
        return int(dt.timestamp())
    return calendar.timegm(dt.timetuple()) - BD_OFFSET_S
