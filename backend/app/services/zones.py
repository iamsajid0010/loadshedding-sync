"""Zones: coarse geohash cells grouped into *inferred* feeder zones.

There is no official feeder map, so every new coarse cell starts as its own zone.
`cluster_zones` then folds adjacent zones together when their reporters/devices
lose power in the same hours (Jaccard similarity of "loss hours"), using
single-linkage union-find. Only adjacency + co-outage evidence is used.
"""
from __future__ import annotations

import sqlite3
from collections import defaultdict

from .. import geo


def ensure_cell_zone(conn: sqlite3.Connection, geohash: str, now: int, name: str | None = None) -> int:
    """Return the zone id owning this cell, creating a fresh one-cell zone if needed."""
    row = conn.execute("SELECT zone_id FROM zone_cells WHERE geohash = ?", (geohash,)).fetchone()
    if row:
        return resolve(conn, row["zone_id"])
    cur = conn.execute("INSERT INTO zones (name, created_at) VALUES (?, ?)", (name or f"Zone {geohash}", now))
    zone_id = cur.lastrowid
    conn.execute("INSERT INTO zone_cells (geohash, zone_id) VALUES (?, ?)", (geohash, zone_id))
    return zone_id


def resolve(conn: sqlite3.Connection, zone_id: int) -> int:
    """Follow `merged_into` pointers to the surviving zone."""
    for _ in range(25):
        row = conn.execute("SELECT merged_into FROM zones WHERE id = ?", (zone_id,)).fetchone()
        if row is None or row["merged_into"] is None:
            return zone_id
        zone_id = row["merged_into"]
    return zone_id


def get_zone(conn: sqlite3.Connection, zone_id: int) -> dict | None:
    zone_id = resolve(conn, zone_id)
    row = conn.execute("SELECT id, name, created_at FROM zones WHERE id = ?", (zone_id,)).fetchone()
    if row is None:
        return None
    d = dict(row)
    d["cells"] = zone_cells(conn, zone_id)
    return d


def zone_cells(conn: sqlite3.Connection, zone_id: int) -> list[str]:
    return [r["geohash"] for r in conn.execute(
        "SELECT geohash FROM zone_cells WHERE zone_id = ? ORDER BY geohash", (zone_id,))]


def list_zones(conn: sqlite3.Connection) -> list[dict]:
    """All active (not merged away) zones with their cells."""
    zones = [dict(r) for r in conn.execute(
        "SELECT id, name, created_at FROM zones WHERE merged_into IS NULL ORDER BY id")]
    cells: dict[int, list[str]] = defaultdict(list)
    for r in conn.execute("SELECT geohash, zone_id FROM zone_cells ORDER BY geohash"):
        cells[r["zone_id"]].append(r["geohash"])
    for z in zones:
        z["cells"] = cells.get(z["id"], [])
    return zones


# --------------------------------------------------------------------------- clustering
def _loss_hours(conn: sqlite3.Connection, since: int) -> dict[int, set[int]]:
    """For each zone: the set of hour bins in which at least one accepted 'out' signal arrived."""
    out: dict[int, set[int]] = defaultdict(set)
    for r in conn.execute(
        "SELECT zone_id, created_at / 3600 AS b FROM reports "
        "WHERE accepted = 1 AND kind = 'out' AND created_at >= ? GROUP BY zone_id, created_at / 3600",
        (since,),
    ):
        out[r["zone_id"]].add(r["b"])
    return out


def cluster_zones(
    conn: sqlite3.Connection,
    now: int,
    *,
    window_days: int = 30,
    min_support: int = 8,
    min_jaccard: float = 0.55,
) -> list[dict]:
    """Merge adjacent zones whose loss hours overlap strongly. Returns the merges performed."""
    zones = list_zones(conn)
    loss = _loss_hours(conn, now - window_days * 86400)
    cell_sets = {z["id"]: set(z["cells"]) for z in zones}
    neigh = {zid: set().union(*(geo.neighbors(c) for c in cells)) if cells else set()
             for zid, cells in cell_sets.items()}

    candidates: list[tuple[float, int, int, int]] = []
    ids = [z["id"] for z in zones]
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            if not (neigh[a] & cell_sets[b]):  # must be geographically adjacent
                continue
            la, lb = loss.get(a, set()), loss.get(b, set())
            if len(la) < min_support or len(lb) < min_support:
                continue
            j = len(la & lb) / len(la | lb)
            if j >= min_jaccard:
                candidates.append((j, a, b, min(len(la), len(lb))))

    # single-linkage union-find, strongest pairs first; the lowest id survives
    parent = {zid: zid for zid in ids}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    merges: list[dict] = []
    for j, a, b, support in sorted(candidates, reverse=True):
        ra, rb = find(a), find(b)
        if ra == rb:
            continue
        survivor, absorbed = min(ra, rb), max(ra, rb)
        parent[absorbed] = survivor
        merge_zones(conn, absorbed, survivor)
        merges.append({"absorbed": absorbed, "survivor": survivor, "jaccard": round(j, 3), "support": support})
    conn.commit()
    return merges


def merge_zones(conn: sqlite3.Connection, absorbed: int, survivor: int) -> None:
    """Fold `absorbed` into `survivor`, moving cells, people, devices, history and notices."""
    conn.execute("UPDATE zones SET merged_into = ? WHERE id = ?", (survivor, absorbed))
    for table in ("zone_cells", "users", "devices", "reports", "outages", "notices"):
        conn.execute(f"UPDATE {table} SET zone_id = ? WHERE zone_id = ?", (survivor, absorbed))  # noqa: S608 (fixed names)
    _dedupe_outages(conn, survivor)


def _dedupe_outages(conn: sqlite3.Connection, zone_id: int) -> None:
    """After a merge two zones' outage rows may overlap; collapse overlapping intervals into one."""
    rows = [dict(r) for r in conn.execute(
        "SELECT id, started_at, ended_at, source, reporters FROM outages WHERE zone_id = ? "
        "ORDER BY started_at, id", (zone_id,))]
    merged: list[dict] = []
    for r in rows:
        r["drop"] = []
        cur = merged[-1] if merged else None
        if cur is not None and (cur["ended_at"] is None or r["started_at"] <= cur["ended_at"]):
            cur["ended_at"] = None if (cur["ended_at"] is None or r["ended_at"] is None) \
                else max(cur["ended_at"], r["ended_at"])
            cur["reporters"] = max(cur["reporters"], r["reporters"])
            if cur["source"] != r["source"]:
                cur["source"] = "mixed"
            cur["drop"].append(r["id"])
        else:
            merged.append(r)
    for m in merged:
        conn.execute("UPDATE outages SET ended_at = ?, source = ?, reporters = ? WHERE id = ?",
                     (m["ended_at"], m["source"], m["reporters"], m["id"]))
        for rid in m["drop"]:
            conn.execute("DELETE FROM outages WHERE id = ?", (rid,))
