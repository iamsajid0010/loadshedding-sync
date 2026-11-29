"""Baseline model, calibration metrics, training gates, forecast shape and the planner."""
import numpy as np
import pytest

from app import synthetic, timeutil
from app.ml import baseline, calibration, store, train
from app.services import forecast, planner, zones
from conftest import NOW


# ----------------------------------------------------------------------------- baseline & metrics
def test_baseline_learns_hour_and_shrinks_sparse_cells():
    rng = np.random.default_rng(0)
    days = 70
    labels = np.zeros((2, days, 24))
    labels[0, :, 10] = (rng.random(days) < 0.9)               # zone 0: 10:00 is a hot hour
    labels[1, :, 3] = (rng.random(days) < 0.1)
    wd = np.arange(days) % 7
    m = baseline.BaselineModel().fit(labels, wd)
    p0, n = m.predict_day(0, 2)
    assert p0[10] > 0.7 and p0[4] < 0.1 and n == 10
    assert m.predict_day(1, 0)[0][10] < 0.3
    assert np.all((m.p_zwh > 0) & (m.p_zwh < 1))


def test_confidence_levels_grow_with_evidence():
    assert baseline.confidence_level(baseline.confidence_score(1)) == "low"
    assert baseline.confidence_level(baseline.confidence_score(8)) == "medium"
    assert baseline.confidence_level(baseline.confidence_score(40)) == "high"


def test_calibration_metrics_detect_overconfidence():
    rng = np.random.default_rng(1)
    p = rng.random(5000)
    y = (rng.random(5000) < p).astype(float)                  # perfectly calibrated by construction
    good = calibration.summarize(y, p)
    logit = np.log(p / (1 - p))
    over = calibration.summarize(y, 1 / (1 + np.exp(-3 * logit)))        # same ranking, overconfident
    assert good["ece"] < 0.03 < over["ece"]
    assert good["brier"] < over["brier"] and good["auc"] == pytest.approx(over["auc"], abs=0.01)
    tbl = calibration.reliability_table(y, p, 5)
    assert sum(r["n"] for r in tbl) == 5000


# ----------------------------------------------------------------------------- synthetic + training
@pytest.fixture()
def seeded(conn):
    summary = synthetic.generate(conn, days=100, seed=7, now=NOW)
    return conn, summary


def test_synthetic_generator_is_deterministic_and_plausible(conn):
    import sqlite3
    from app import db
    s1 = synthetic.generate(conn, days=40, seed=3, now=NOW)
    c2 = db.connect(":memory:")
    db.init_db(c2)
    s2 = synthetic.generate(c2, days=40, seed=3, now=NOW)
    assert (s1["outages"], s1["reports"]) == (s2["outages"], s2["reports"])
    assert s1["outages"] > 200 and s1["cells"] == 8
    c2.close()


def test_clustering_merges_same_feeder_but_not_different_one(seeded):
    conn, summary = seeded
    names = {z["name"] for z in zones.list_zones(conn)}
    assert len(summary["merges"]) == 1
    assert "Savar North (demo)" in names                      # adjacent but different feeder -> kept apart
    assert len(names) == 7


def test_training_gates_and_report(seeded):
    conn, _ = seeded
    bundle, report = train.train(conn, NOW)
    assert "baseline" in report and "gbm_calibrated" in report
    for k in ("brier", "log_loss", "ece", "auc"):
        assert report["baseline"][k] is not None
    assert report["baseline"]["brier_skill"] > 0.1           # beats a climatology-only forecast
    assert bundle is not None and bundle["use_gbm"] == report["use_gbm"]
    store.save(bundle, report)
    assert store.load_report()["days"] == report["days"]
    again = train.evaluate(conn, NOW, store.load_bundle())
    assert again is not None and again["split"]["test_days"] > 0


def test_training_handles_thin_data(conn):
    assert train.train(conn, NOW)[1]["use_gbm"] is False       # no data at all
    synthetic.generate(conn, days=20, seed=1, now=NOW)
    bundle, report = train.train(conn, NOW)
    assert bundle is None and "baseline only" in report["reason"]


def test_forecast_shape_confidence_and_disclaimer(seeded):
    conn, _ = seeded
    z = zones.list_zones(conn)[0]["id"]
    f = forecast.forecast_zone(conn, z, NOW)
    assert len(f["hours"]) == 24 and f["model"] in ("baseline", "gbm")
    assert f["confidence"]["level"] in ("low", "medium", "high") and "probabilistic" in f["disclaimer"]
    assert all(0 <= h["lo"] <= h["p"] <= h["hi"] <= 1 for h in f["hours"])
    assert f["date"] == timeutil.tomorrow(NOW).isoformat()
    for w in f["windows"]:
        assert w["level"] in ("likely", "possible") and 0 < w["p"] <= 1


def test_forecast_for_unknown_data_uses_prior_and_low_confidence(conn):
    zid = zones.ensure_cell_zone(conn, "wh0r2", NOW)
    f = forecast.forecast_zone(conn, zid, NOW)
    assert f["model"] == "prior" and f["confidence"]["level"] == "low"
    with pytest.raises(LookupError):
        forecast.forecast_zone(conn, 9999, NOW)


def test_planned_notice_marks_hours_as_planned(seeded):
    conn, _ = seeded
    mirpur = next(z for z in zones.list_zones(conn) if z["name"].startswith("Mirpur"))["id"]
    f = forecast.forecast_zone(conn, mirpur, NOW)
    planned = [h for h in f["hours"] if h["planned"]]
    assert {h["hour"] for h in planned} == {10, 11, 12} and all(h["p"] >= 0.95 for h in planned)


# ----------------------------------------------------------------------------- planner
PEAKY = [0.02] * 24
for _h in (10, 11, 12):
    PEAKY[_h] = 0.9


def test_windows_group_consecutive_hours_and_levels():
    w = planner.windows_from_hourly(PEAKY)
    assert w == [{"start": 10, "end": 13, "p": 0.9, "peak": 0.9, "level": "likely"}]
    mixed = [0.0] * 24
    mixed[14], mixed[15], mixed[16] = 0.35, 0.4, 0.6
    assert [(x["start"], x["end"], x["level"]) for x in planner.windows_from_hourly(mixed)] == [(14, 16, "possible"), (16, 17, "likely")]


def test_plan_avoids_risky_hours_and_charges_before_first_outage():
    loads = [planner.Load("Looms", 20, 3), planner.Load("Battery", 2, 2, "battery")]
    r = planner.plan(PEAKY, loads, generator_lph=6, fuel_price=110)
    looms = next(x for x in r["recommendations"] if x["name"] == "Looms")
    assert not any(10 <= h < 13 for h in range(looms["start"], looms["end"]))
    assert looms["avg_p"] < looms["naive_avg_p"]
    assert r["charge_before"] == 10
    bat = next(x for x in r["recommendations"] if x["kind"] == "battery")
    assert bat["end"] <= 10 and bat["before"] == 10
    assert r["run_window"] == {"start": looms["start"], "end": looms["end"]}


def test_fuel_saving_is_positive_and_proportional_to_price():
    loads = [planner.Load("Pump", 5, 3)]
    a = planner.plan(PEAKY, loads, 5, 100)["fuel"]
    b = planner.plan(PEAKY, loads, 5, 200)["fuel"]
    assert a["litres_saved"] > 0 and a["taka_saved"] > 0
    assert b["taka_saved"] == pytest.approx(2 * a["taka_saved"], rel=0.01)
    assert a["planned_litres"] < a["naive_litres"]
    assert planner.plan(PEAKY, loads, 0, 100)["fuel"]["taka_saved"] == 0


def test_flat_day_saves_nothing_and_validation():
    flat = [0.1] * 24
    assert planner.plan(flat, [planner.Load("x", 3, 2)], 4, 100)["fuel"]["litres_saved"] == pytest.approx(0, abs=0.01)
    with pytest.raises(ValueError):
        planner.plan(flat, [planner.Load("x", -1, 2)], 4, 100)
    with pytest.raises(ValueError):
        planner.plan([0.1] * 23, [], 4, 100)
    assert planner.plan(flat, [], 4, 100)["recommendations"] == []
