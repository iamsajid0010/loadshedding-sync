"""Zone inference: adjacent cells that lose power together merge; others do not."""
from app import geo
from app.services import outages, zones
from conftest import NOW


def add_reports(conn, zone_id, hours, base=NOW - 20 * 86400):
    for h in hours:
        conn.execute(
            "INSERT INTO reports (user_id, device_id, client_id, zone_id, kind, source, created_at, accepted) "
            "VALUES (NULL, NULL, ?, ?, 'out', 'user', ?, 1)", (f"c{zone_id}-{h}", zone_id, base + h * 3600 + 5))
    conn.commit()


def cells():
    a = "wh0r2"
    return a, sorted(geo.neighbors(a))[0], sorted(geo.neighbors(a))[-1]


def test_adjacent_zones_with_same_loss_hours_merge(conn):
    a, b, _ = cells()
    za, zb = zones.ensure_cell_zone(conn, a, NOW), zones.ensure_cell_zone(conn, b, NOW)
    hours = list(range(10, 400, 11))                         # ~36 distinct hours
    add_reports(conn, za, hours)
    add_reports(conn, zb, hours)
    merges = zones.cluster_zones(conn, NOW)
    assert len(merges) == 1 and merges[0]["survivor"] == min(za, zb)
    assert zones.resolve(conn, max(za, zb)) == min(za, zb)
    assert len(zones.list_zones(conn)) == 1
    assert set(zones.get_zone(conn, za)["cells"]) == {a, b}


def test_adjacent_zones_with_different_hours_stay_separate(conn):
    a, b, _ = cells()
    za, zb = zones.ensure_cell_zone(conn, a, NOW), zones.ensure_cell_zone(conn, b, NOW)
    add_reports(conn, za, list(range(10, 400, 11)))
    add_reports(conn, zb, list(range(15, 400, 13)))
    assert zones.cluster_zones(conn, NOW) == []
    assert len(zones.list_zones(conn)) == 2


def test_non_adjacent_zones_never_merge_even_with_identical_hours(conn):
    za = zones.ensure_cell_zone(conn, "wh0r2", NOW)
    zb = zones.ensure_cell_zone(conn, "wh0nz", NOW)           # far away
    hours = list(range(10, 400, 11))
    add_reports(conn, za, hours)
    add_reports(conn, zb, hours)
    assert zones.cluster_zones(conn, NOW) == []


def test_too_little_evidence_does_not_merge(conn):
    a, b, _ = cells()
    za, zb = zones.ensure_cell_zone(conn, a, NOW), zones.ensure_cell_zone(conn, b, NOW)
    add_reports(conn, za, [10, 20, 30])
    add_reports(conn, zb, [10, 20, 30])
    assert zones.cluster_zones(conn, NOW) == []


def test_merge_moves_users_and_collapses_overlapping_outages(conn):
    a, b, _ = cells()
    za, zb = zones.ensure_cell_zone(conn, a, NOW), zones.ensure_cell_zone(conn, b, NOW)
    conn.execute("INSERT INTO outages (zone_id, started_at, ended_at, source, reporters) VALUES (?,?,?,?,?)", (za, 1000, 5000, "reports", 3))
    conn.execute("INSERT INTO outages (zone_id, started_at, ended_at, source, reporters) VALUES (?,?,?,?,?)", (zb, 3000, 7000, "device", 1))
    conn.commit()
    zones.merge_zones(conn, zb, za)
    rows = conn.execute("SELECT * FROM outages WHERE zone_id = ?", (za,)).fetchall()
    assert len(rows) == 1 and rows[0]["started_at"] == 1000 and rows[0]["ended_at"] == 7000
    assert rows[0]["source"] == "mixed" and rows[0]["reporters"] == 3


def test_status_follows_merged_zone(conn):
    a, b, _ = cells()
    za, zb = zones.ensure_cell_zone(conn, a, NOW), zones.ensure_cell_zone(conn, b, NOW)
    zones.merge_zones(conn, zb, za)
    assert outages.zone_status(conn, zb, NOW)["zone_id"] == za
