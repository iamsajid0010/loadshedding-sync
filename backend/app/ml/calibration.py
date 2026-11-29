"""Probability-quality metrics. Accuracy alone is misleading for probabilistic forecasts,
so we always report Brier score, log loss and calibration (ECE + reliability table)."""
from __future__ import annotations

import numpy as np
from sklearn.metrics import roc_auc_score


def brier(y: np.ndarray, p: np.ndarray) -> float:
    return float(np.mean((p - y) ** 2))


def log_loss(y: np.ndarray, p: np.ndarray, eps: float = 1e-4) -> float:
    p = np.clip(p, eps, 1 - eps)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def reliability_table(y: np.ndarray, p: np.ndarray, bins: int = 10) -> list[dict]:
    """For each probability bin: mean predicted vs observed frequency (a calibrated model matches)."""
    idx = np.minimum((p * bins).astype(int), bins - 1)
    rows = []
    for b in range(bins):
        m = idx == b
        n = int(m.sum())
        rows.append({
            "bin": f"{b / bins:.1f}-{(b + 1) / bins:.1f}", "n": n,
            "mean_pred": round(float(p[m].mean()), 4) if n else None,
            "observed": round(float(y[m].mean()), 4) if n else None,
        })
    return rows


def ece(y: np.ndarray, p: np.ndarray, bins: int = 10) -> float:
    """Expected calibration error: weighted gap between predicted and observed per bin."""
    total = len(y)
    err = 0.0
    for r in reliability_table(y, p, bins):
        if r["n"]:
            err += r["n"] / total * abs(r["observed"] - r["mean_pred"])
    return float(err)


def summarize(y: np.ndarray, p: np.ndarray) -> dict:
    """One-stop quality summary (accuracy is included but is not the headline)."""
    y = np.asarray(y, dtype=float).ravel()
    p = np.asarray(p, dtype=float).ravel()
    auc = float(roc_auc_score(y, p)) if 0 < y.sum() < len(y) else None
    base = float(y.mean())
    ref = brier(y, np.full_like(y, base))  # climatological reference forecast
    b = brier(y, p)
    return {
        "n": int(len(y)), "base_rate": round(base, 4), "mean_pred": round(float(p.mean()), 4),
        "brier": round(b, 5), "brier_skill": round(1 - b / ref, 4) if ref > 0 else None,
        "log_loss": round(log_loss(y, p), 5), "ece": round(ece(y, p), 4),
        "auc": None if auc is None else round(auc, 4),
        "accuracy_at_0.5": round(float(np.mean((p >= 0.5) == (y >= 0.5))), 4),
    }
