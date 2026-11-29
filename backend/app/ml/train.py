"""Train and evaluate: baseline first, gradient boosting second, judged on calibration.

Time-ordered split (never shuffled, so there is no look-ahead):
    first 60% of days -> train booster | next 20% -> fit isotonic calibrator | last 20% -> test
The baseline is fitted on train+calibration days (all data before the test period),
which is the strongest fair opponent for the booster.
"""
from __future__ import annotations

import sqlite3
from datetime import date

import numpy as np

from . import baseline as base_mod
from . import calibration, gbm
from .dataset import History, build_history

MIN_DAYS_BASELINE = 7
MIN_DAYS_GBM = 45
MIN_BRIER_GAIN = 0.01   # booster must beat the baseline's Brier score by >= 1% ...
MAX_ECE = 0.08          # ... and be reasonably calibrated, otherwise we keep the baseline


def _split_indices(n_days: int) -> tuple[int, int]:
    return int(n_days * 0.6), int(n_days * 0.8)


def _prior(labels: np.ndarray, upto: int) -> np.ndarray:
    return labels[:, :upto, :].mean(axis=1)


def _predictions(hist: History, train_end: int, calib_end: int, bundle: dict) -> dict:
    """Test-slice truth plus baseline / raw / calibrated booster predictions."""
    labels = hist.labels
    prior = _prior(labels, train_end)
    x = gbm.feature_tensor(labels, hist.days, hist.temp, hist.holiday, prior)
    sl = slice(calib_end, len(hist.days))
    y = labels[:, sl, :].ravel()
    f = x.shape[-1]
    xt = x[:, sl, :, :].reshape(-1, f)
    baseline = base_mod.BaselineModel().fit(labels[:, :calib_end, :], hist.weekdays[:calib_end])
    p_base = baseline.predict_grid(hist.weekdays[sl]).ravel()
    return {"y": y, "base": p_base, "raw": gbm.predict_raw(bundle, xt), "cal": gbm.predict(bundle, xt)}


def _report(hist: History, train_end: int, calib_end: int, bundle: dict) -> dict:
    p = _predictions(hist, train_end, calib_end, bundle)
    base_s = calibration.summarize(p["y"], p["base"])
    raw_s = calibration.summarize(p["y"], p["raw"])
    cal_s = calibration.summarize(p["y"], p["cal"])
    gain = 1 - cal_s["brier"] / base_s["brier"] if base_s["brier"] > 0 else 0.0
    use = bool(gain >= MIN_BRIER_GAIN and cal_s["ece"] <= MAX_ECE)
    reason = (f"gradient boosting beats baseline Brier by {gain:.1%} with ECE {cal_s['ece']:.3f}" if use else
              f"kept baseline: booster Brier gain {gain:.1%} (need >= {MIN_BRIER_GAIN:.0%}) "
              f"and ECE {cal_s['ece']:.3f} (need <= {MAX_ECE})")
    return {
        "days": len(hist.days), "zones": len(hist.zone_ids),
        "split": {"train_days": train_end, "calibration_days": calib_end - train_end,
                  "test_days": len(hist.days) - calib_end,
                  "test_start": hist.days[calib_end].isoformat()},
        "baseline": base_s, "gbm_raw": raw_s, "gbm_calibrated": cal_s,
        "reliability": {"baseline": calibration.reliability_table(p["y"], p["base"]),
                        "gbm_calibrated": calibration.reliability_table(p["y"], p["cal"])},
        "brier_gain_vs_baseline": round(gain, 4), "use_gbm": use, "reason": reason,
    }


def train(conn: sqlite3.Connection, now: int) -> tuple[dict | None, dict]:
    """Returns (bundle or None, report). Never raises on thin data: reports why instead."""
    hist = build_history(conn, now)
    if hist is None or len(hist.days) < MIN_DAYS_BASELINE:
        return None, {"use_gbm": False, "reason": "not enough history for any model (need >= 7 days)",
                      "days": 0 if hist is None else len(hist.days)}
    if len(hist.days) < MIN_DAYS_GBM:
        return None, {"use_gbm": False, "days": len(hist.days), "zones": len(hist.zone_ids),
                      "reason": f"baseline only: {len(hist.days)} days of history (gradient boosting needs >= {MIN_DAYS_GBM})"}

    labels = hist.labels
    train_end, calib_end = _split_indices(len(hist.days))
    prior = _prior(labels, train_end)
    x = gbm.feature_tensor(labels, hist.days, hist.temp, hist.holiday, prior)
    f = x.shape[-1]
    xtr, ytr = x[:, :train_end].reshape(-1, f), labels[:, :train_end].ravel()
    xca, yca = x[:, train_end:calib_end].reshape(-1, f), labels[:, train_end:calib_end].ravel()
    if ytr.sum() == 0 or ytr.sum() == len(ytr):
        return None, {"use_gbm": False, "days": len(hist.days), "reason": "training labels have a single class"}
    bundle = gbm.fit(xtr, ytr, xca, yca)
    bundle["train_end_date"] = hist.days[train_end - 1].isoformat()
    bundle["calib_end_date"] = hist.days[calib_end - 1].isoformat()
    report = _report(hist, train_end, calib_end, bundle)
    bundle["use_gbm"] = report["use_gbm"]
    bundle["ece_test"] = report["gbm_calibrated"]["ece"]
    return bundle, report


def evaluate(conn: sqlite3.Connection, now: int, bundle: dict) -> dict | None:
    """Re-score a stored bundle on every day after its calibration period (out-of-sample)."""
    hist = build_history(conn, now)
    if hist is None:
        return None
    calib_end_date = date.fromisoformat(bundle["calib_end_date"])
    train_end_date = date.fromisoformat(bundle["train_end_date"])
    if calib_end_date not in hist.days or train_end_date not in hist.days:
        return None
    calib_end = hist.days.index(calib_end_date) + 1
    train_end = hist.days.index(train_end_date) + 1
    if calib_end >= len(hist.days):
        return None  # nothing after the calibration period yet
    return _report(hist, train_end, calib_end, bundle)
