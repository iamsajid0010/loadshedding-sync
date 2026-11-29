"""Hardware nodes: auth, power-outage vs ambiguous silence, low voltage, zone effects."""
from app.services import devices, outages
from conftest import NOW, make_user


def make_device(conn, geohash="wh0r2", name="node"):
    did, key = devices.create_device(conn, name, geohash, None, NOW - 86400)
    return did, key


def row(conn, did):
    return conn.execute("SELECT * FROM devices WHERE id = ?", (did,)).fetchone()


def test_api_key_is_hashed_and_authenticates(conn):
    did, key = make_device(conn)
    stored = row(conn, did)["api_key_hash"]
    assert key not in stored and len(stored) == 64
    assert devices.authenticate(conn, key)["id"] == did
    assert devices.authenticate(conn, "lss_wrong") is None
    conn.execute("UPDATE devices SET active = 0 WHERE id = ?", (did,))
    assert devices.authenticate(conn, key) is None


def test_device_location_is_coarsened(conn):
    did, _ = devices.create_device(conn, "n", "wh0r2abcdef", None, NOW)
    assert row(conn, did)["geohash"] == "wh0r2"


def test_missed_heartbeats_are_silence_not_an_outage(conn):
    did, _ = make_device(conn)
    devices.heartbeat(conn, row(conn, did), voltage=230, now=NOW - 3600)       # last heard an hour ago
    d = row(conn, did)
    assert devices.classify(d, NOW) == "silent"                                # ambiguous
    status = outages.zone_status(conn, d["zone_id"], NOW)
    assert status["status"] != "outage" and status["ambiguous_silence"] is True
    assert outages.open_outage(conn, d["zone_id"]) is None


def test_mains_lost_is_a_power_outage_signal_and_is_idempotent(conn):
    did, _ = make_device(conn)
    z = row(conn, did)["zone_id"]
    res = devices.mains_lost(conn, row(conn, did), voltage=0, now=NOW - 100)
    assert res["events"] == ["mains_lost"] and devices.classify(row(conn, did), NOW) == "lost"
    assert devices.mains_lost(conn, row(conn, did), now=NOW - 90)["events"] == []   # repeat packet: no duplicate event
    # one node in a one-member zone is enough (density-aware threshold)
    assert outages.open_outage(conn, z) is not None
    assert outages.zone_status(conn, z, NOW)["status"] == "outage"
    assert conn.execute("SELECT COUNT(*) FROM device_events WHERE kind = 'mains_lost'").fetchone()[0] == 1


def test_heartbeat_after_loss_restores_and_closes_outage(conn):
    did, _ = make_device(conn)
    z = row(conn, did)["zone_id"]
    devices.mains_lost(conn, row(conn, did), now=NOW - 2000)
    res = devices.heartbeat(conn, row(conn, did), voltage=228, now=NOW - 1000)
    assert "mains_restored" in res["events"]
    assert outages.open_outage(conn, z) is None
    assert outages.zone_status(conn, z, NOW)["status"] == "normal"


def test_heartbeat_with_mains_ok_false_or_zero_voltage_counts_as_loss(conn):
    a, _ = make_device(conn, name="a")
    b, _ = make_device(conn, geohash="wh0q7", name="b")
    assert devices.heartbeat(conn, row(conn, a), mains_ok=False, now=NOW - 50)["mains_state"] == "lost"
    assert devices.heartbeat(conn, row(conn, b), voltage=3.0, now=NOW - 50)["mains_state"] == "lost"


def test_low_voltage_event_detection_and_recovery(conn):
    did, _ = make_device(conn)
    r1 = devices.heartbeat(conn, row(conn, did), voltage=165, now=NOW - 300)
    assert r1["low_voltage"] and r1["events"] == ["low_voltage"] and row(conn, did)["voltage_state"] == "low"
    assert devices.heartbeat(conn, row(conn, did), voltage=162, now=NOW - 240)["events"] == []   # no repeat spam
    r3 = devices.heartbeat(conn, row(conn, did), voltage=226, now=NOW - 180)
    assert r3["events"] == ["voltage_ok"] and row(conn, did)["voltage_state"] == "normal"
    assert outages.open_outage(conn, row(conn, did)["zone_id"]) is None      # low voltage is not an outage


def test_device_and_people_signals_combine(conn):
    make_user(conn, "p1")
    make_user(conn, "p2")
    did, _ = make_device(conn)
    z = row(conn, did)["zone_id"]
    assert outages.zone_threshold(conn, z, NOW) == 2          # 3 members -> ceil(3/2)
    u = make_user(conn, "p3")
    outages.submit_report(conn, user=u, kind="out", client_id="client-abcdef-1", now=NOW - 120)
    assert outages.open_outage(conn, z) is None               # one signal < 2
    devices.mains_lost(conn, row(conn, did), now=NOW - 60)
    o = outages.open_outage(conn, z)
    assert o is not None and o["source"] == "mixed"
