"""Outage logging rules: threshold, density awareness, anti-abuse, trust, restore."""
from app.services import outages, trust
from conftest import NOW, make_user, refresh


def cid(i):
    return f"client-device-{i:04d}"


def report(conn, user, kind, client, t):
    return outages.submit_report(conn, user=refresh(conn, user), kind=kind, client_id=client, now=t)


def zone_of(user):
    return user["zone_id"]


def test_below_threshold_does_not_log_then_third_distinct_reporter_does(conn):
    us = [make_user(conn, f"u{i}") for i in range(6)]      # 6 members -> threshold 3
    z = zone_of(us[0])
    assert outages.zone_threshold(conn, z, NOW) == 3
    r1 = report(conn, us[0], "out", cid(0), NOW - 300)
    r2 = report(conn, us[1], "out", cid(1), NOW - 200)
    assert r2["status"]["status"] != "outage" and outages.open_outage(conn, z) is None
    r3 = report(conn, us[2], "out", cid(2), NOW - 100)
    assert r3["event"] == "opened" and r3["status"]["status"] == "outage"
    assert outages.open_outage(conn, z)["reporters"] == 3
    assert r1["accepted"]


def test_threshold_is_lower_where_users_are_few(conn):
    a = make_user(conn, "solo", geohash="wh0q7")
    z = zone_of(a)
    assert outages.zone_threshold(conn, z, NOW) == 1
    out = report(conn, a, "out", cid(1), NOW - 10)
    assert out["event"] == "opened"                  # a single reporter is enough in a one-person zone
    b = make_user(conn, "duo2", geohash="wh0q7")
    assert outages.zone_threshold(conn, z, NOW) == 1  # 2 members -> ceil(2/2) = 1
    make_user(conn, "duo3", geohash="wh0q7")
    make_user(conn, "duo4", geohash="wh0q7")
    assert outages.zone_threshold(conn, z, NOW) == 2  # 4 members -> 2


def test_same_device_counts_once_even_with_two_accounts(conn):
    us = [make_user(conn, f"s{i}") for i in range(6)]
    z = zone_of(us[0])
    report(conn, us[0], "out", "shared-phone-01", NOW - 300)
    res = report(conn, us[1], "out", "shared-phone-01", NOW - 200)   # same client id, other account
    assert not res["accepted"] and res["reason"] == "shared_device"
    report(conn, us[2], "out", cid(2), NOW - 100)
    assert outages.open_outage(conn, z) is None                       # only 2 distinct clients so far


def test_rate_limit_and_duplicates(conn):
    us = [make_user(conn, f"r{i}") for i in range(6)]
    u = us[0]
    first = report(conn, u, "out", cid(0), NOW - 4000)
    dup = report(conn, u, "out", cid(0), NOW - 3950)
    assert first["accepted"] and dup["reason"] == "duplicate"
    # 6 reports/hour is the default cap; alternate kinds spaced > 2 min to dodge the duplicate rule
    results = [report(conn, u, "back" if i % 2 == 0 else "out", cid(0), NOW - 3500 + i * 150)["reason"] for i in range(8)]
    assert "rate_limited" in results or "flapping" in results


def test_flapping_is_rejected(conn):
    us = [make_user(conn, f"f{i}") for i in range(6)]
    u = us[0]
    reasons = [report(conn, u, k, cid(0), NOW - 1500 + i * 200)["reason"]
               for i, k in enumerate(["out", "back", "out", "back", "out", "back"])]
    assert "flapping" in reasons


def test_low_trust_and_flagged_reporters_are_rejected_or_ignored(conn):
    us = [make_user(conn, f"t{i}") for i in range(6)]
    low = make_user(conn, "low", trust=0.1)
    assert report(conn, low, "out", cid(90), NOW - 100)["reason"] == "low_trust"
    conn.execute("UPDATE users SET flagged = 1 WHERE id = ?", (us[5]["id"],))
    assert report(conn, us[5], "out", cid(91), NOW - 90)["reason"] == "flagged"
    # a trust of 0.2 may report (not rejected) but its signal does not count toward the threshold
    weak = make_user(conn, "weak", trust=0.2)
    assert report(conn, weak, "out", cid(92), NOW - 80)["accepted"]
    sigs = outages.latest_signals(conn, zone_of(us[0]), NOW - 1200, NOW)
    assert all(s["user_id"] != weak["id"] for s in sigs)


def test_outlier_report_is_rejected_and_penalized(conn):
    us = [make_user(conn, f"o{i}") for i in range(6)]
    for i in range(3):
        report(conn, us[i], "back", cid(i), NOW - 400 + i * 20)       # everyone says power is fine
    before = refresh(conn, us[3])["trust"]
    res = report(conn, us[3], "out", cid(3), NOW - 100)
    assert res["reason"] == "outlier"
    assert refresh(conn, us[3])["trust"] < before


def test_outage_closes_when_enough_report_back(conn):
    us = [make_user(conn, f"c{i}") for i in range(6)]
    z = zone_of(us[0])
    for i in range(3):
        report(conn, us[i], "out", cid(i), NOW - 3000 + i * 60)
    assert outages.open_outage(conn, z) is not None
    last = None
    for i in range(3):
        last = report(conn, us[i], "back", cid(i), NOW - 1000 + i * 60)
    assert outages.open_outage(conn, z) is None and last["status"]["status"] == "normal"
    row = conn.execute("SELECT * FROM outages WHERE zone_id = ?", (z,)).fetchone()
    assert row["ended_at"] is not None and row["ended_at"] > row["started_at"]


def test_trust_rises_when_corroborated_and_falls_when_not(conn):
    us = [make_user(conn, f"k{i}") for i in range(6)]
    z = zone_of(us[0])
    for i in range(3):
        report(conn, us[i], "out", cid(i), NOW - 5000 + i * 60)
    # a lone, uncorroborated report in another quiet zone
    lone_a = make_user(conn, "lone_a", geohash="wh0nz")
    for i in range(3):
        make_user(conn, f"lone_x{i}", geohash="wh0nz")
    before = refresh(conn, lone_a)["trust"]
    report(conn, lone_a, "out", cid(70), NOW - 5000)
    outages.evaluate_zone(conn, zone_of(lone_a), NOW)               # settles reports older than 30 min
    assert refresh(conn, lone_a)["trust"] < before
    assert refresh(conn, us[0])["trust"] > 0.6                      # corroborated -> rewarded
    assert z


def test_reporter_report_flags_suspicious_accounts(conn):
    good = make_user(conn, "good")
    bad = make_user(conn, "bad", trust=0.15)
    rows = {r["id"]: r for r in trust.reporter_report(conn, NOW)}
    assert rows[bad["id"]]["suspicious"] and not rows[good["id"]]["suspicious"]
    assert "@" in rows[good["id"]]["identifier"] and "good" not in rows[good["id"]]["identifier"].split("@")[0][1:]
