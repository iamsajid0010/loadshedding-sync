"""Minimal geohash implementation (no dependencies).

Privacy rule: the server only ever stores geohashes of at most 5 characters
(a cell of roughly 5 km x 5 km). Precise coordinates are never persisted.
"""
from __future__ import annotations

_BASE32 = "0123456789bcdefghjkmnpqrstuvwxyz"
_DECODE = {c: i for i, c in enumerate(_BASE32)}


def encode(lat: float, lon: float, precision: int = 5) -> str:
    lat_i, lon_i = [-90.0, 90.0], [-180.0, 180.0]
    out: list[str] = []
    bits = bit = 0
    even = True  # even bits refine longitude, odd bits refine latitude
    while len(out) < precision:
        rng, val = (lon_i, lon) if even else (lat_i, lat)
        mid = (rng[0] + rng[1]) / 2
        if val > mid:
            bits = (bits << 1) | 1
            rng[0] = mid
        else:
            bits <<= 1
            rng[1] = mid
        even = not even
        bit += 1
        if bit == 5:
            out.append(_BASE32[bits])
            bits = bit = 0
    return "".join(out)


def is_valid(gh: str) -> bool:
    return bool(gh) and all(c in _DECODE for c in gh)


def coarsen(gh: str, precision: int = 5) -> str:
    """Truncate a geohash to at most `precision` characters (never increases precision)."""
    return gh[:precision]


def bbox(gh: str) -> tuple[float, float, float, float]:
    """Return (lat_min, lat_max, lon_min, lon_max) of a geohash cell."""
    lat_i, lon_i = [-90.0, 90.0], [-180.0, 180.0]
    even = True
    for c in gh:
        cd = _DECODE[c]
        for mask in (16, 8, 4, 2, 1):
            rng = lon_i if even else lat_i
            mid = (rng[0] + rng[1]) / 2
            if cd & mask:
                rng[0] = mid
            else:
                rng[1] = mid
            even = not even
    return lat_i[0], lat_i[1], lon_i[0], lon_i[1]


def center(gh: str) -> tuple[float, float]:
    la0, la1, lo0, lo1 = bbox(gh)
    return (la0 + la1) / 2, (lo0 + lo1) / 2


def neighbors(gh: str) -> set[str]:
    """The (up to) 8 cells touching `gh`, at the same precision."""
    la0, la1, lo0, lo1 = bbox(gh)
    dlat, dlon = la1 - la0, lo1 - lo0
    clat, clon = (la0 + la1) / 2, (lo0 + lo1) / 2
    out: set[str] = set()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx == 0 and dy == 0:
                continue
            lat = clat + dy * dlat
            lon = clon + dx * dlon
            if -90 <= lat <= 90:
                out.add(encode(lat, ((lon + 180) % 360) - 180, len(gh)))
    out.discard(gh)
    return out
