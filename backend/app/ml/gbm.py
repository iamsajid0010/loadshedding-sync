"""Optional gradient-boosting model with isotonic calibration.

Features per (zone, day, hour): hour (sin/cos), weekday, weekend, holiday flag,
temperature, month, the zone-hour prior rate (from training days only), the
zone-hour outage rate over the previous 7 days and the previous day's outcome.
No zone id is used, so the model generalises to zones it has never seen.
"""
from __future__ import annotations

from datetime import date

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.isotonic import IsotonicRegression

from . import calendar_features as cal

FEATURES = ["hour_sin", "hour_cos", "weekday", "is_weekend", "is_holiday",
            "temp_c", "month", "prior_rate", "rate_7d", "lag_1d"]


def feature_tensor(labels: np.ndarray, days_ext: list[date], temp_ext: np.ndarray,
                   holiday_ext: np.ndarray, prior: np.ndarray) -> np.ndarray:
    """Features for every (zone, day, hour) where `days_ext` may extend beyond the observed days.

    labels: [Z, D, 24] observed 0/1; days_ext/temp_ext/holiday_ext: length T >= D;
    prior: [Z, 24]. Days at index >= D (the future) use the last 7 observed days for lag features.
    """
    z, d, _ = labels.shape
    t = len(days_ext)
    hours = np.arange(24)
    wd = np.array([x.weekday() for x in days_ext], dtype=np.float32)
    month = np.array([x.month for x in days_ext], dtype=np.float32)
    weekend = np.array([float(cal.is_weekend(x)) for x in days_ext], dtype=np.float32)
    rate7 = np.empty((z, t, 24), dtype=np.float32)
    lag1 = np.empty((z, t, 24), dtype=np.float32)
    for i in range(t):
        ref = min(i, d)
        if ref == 0:
            rate7[:, i, :] = prior
            lag1[:, i, :] = prior
        else:
            rate7[:, i, :] = labels[:, max(0, ref - 7):ref, :].mean(axis=1)
            lag1[:, i, :] = labels[:, ref - 1, :]

    def bc(v: np.ndarray) -> np.ndarray:  # broadcast a per-day vector to [Z, T, 24]
        return np.broadcast_to(v[None, :, None], (z, t, 24))

    cols = [
        np.broadcast_to(np.sin(2 * np.pi * hours / 24)[None, None, :], (z, t, 24)),
        np.broadcast_to(np.cos(2 * np.pi * hours / 24)[None, None, :], (z, t, 24)),
        bc(wd), bc(weekend), bc(np.asarray(holiday_ext, dtype=np.float32)),
        bc(np.asarray(temp_ext, dtype=np.float32)), bc(month),
        np.broadcast_to(prior[:, None, :], (z, t, 24)), rate7, lag1,
    ]
    return np.stack(cols, axis=-1).astype(np.float32)  # [Z, T, 24, F]


def fit(x_train: np.ndarray, y_train: np.ndarray, x_cal: np.ndarray, y_cal: np.ndarray, seed: int = 42) -> dict:
    """Train the booster on `train`, then fit an isotonic calibrator on the later `cal` slice."""
    model = HistGradientBoostingClassifier(
        max_depth=4, learning_rate=0.06, max_iter=250, l2_regularization=1.0,
        min_samples_leaf=40, random_state=seed)
    model.fit(x_train, y_train)
    raw = model.predict_proba(x_cal)[:, 1]
    iso = IsotonicRegression(y_min=0.0, y_max=1.0, out_of_bounds="clip").fit(raw, y_cal)
    return {"model": model, "iso": iso, "features": FEATURES}


def predict_raw(bundle: dict, x: np.ndarray) -> np.ndarray:
    return bundle["model"].predict_proba(x)[:, 1]


def predict(bundle: dict, x: np.ndarray) -> np.ndarray:
    """Calibrated probabilities, kept away from 0/1 so log-loss stays finite."""
    return np.clip(bundle["iso"].predict(predict_raw(bundle, x)), 0.005, 0.995)
