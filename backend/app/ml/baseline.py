"""Baseline model: historical outage frequency by zone, weekday and hour.

Sparse cells borrow strength from coarser ones (hierarchical shrinkage):
    (zone, weekday, hour)  ->  (zone, hour)  ->  (hour across all zones)
so a zone with only a few weeks of data still gets a sensible, smoothed estimate.
"""
from __future__ import annotations

import numpy as np

SHRINK_K = 4.0  # pseudo-observations pulling each level toward its parent


def confidence_score(n_obs: float) -> float:
    """0..1 evidence score: n/(n+8). 13 observed same-weekdays ~ 0.62."""
    return float(n_obs / (n_obs + 8.0))


def confidence_level(score: float) -> str:
    return "high" if score >= 0.6 else "medium" if score >= 0.35 else "low"


class BaselineModel:
    def __init__(self, k: float = SHRINK_K) -> None:
        self.k = k
        self.p_h: np.ndarray | None = None      # [24]
        self.p_zh: np.ndarray | None = None     # [Z, 24]
        self.p_zwh: np.ndarray | None = None    # [Z, 7, 24]
        self.n_zw: np.ndarray | None = None     # [Z, 7] observed days per zone/weekday

    def fit(self, labels: np.ndarray, weekdays: np.ndarray) -> "BaselineModel":
        """labels: [Z, D, 24] of 0/1, weekdays: [D] with Monday=0."""
        z, d, _ = labels.shape
        self.p_h = (labels.sum(axis=(0, 1)) + 1.0) / (z * d + 2.0)
        self.p_zh = (labels.sum(axis=1) + self.k * self.p_h) / (d + self.k)
        self.p_zwh = np.zeros((z, 7, 24))
        self.n_zw = np.zeros((z, 7))
        for w in range(7):
            mask = weekdays == w
            n = int(mask.sum())
            hits = labels[:, mask, :].sum(axis=1) if n else np.zeros((z, 24))
            self.p_zwh[:, w, :] = (hits + self.k * self.p_zh) / (n + self.k)
            self.n_zw[:, w] = n
        return self

    def predict_day(self, zone_idx: int, weekday: int) -> tuple[np.ndarray, float]:
        """Hourly probabilities [24] and the number of observed same-weekdays behind them."""
        return self.p_zwh[zone_idx, weekday].copy(), float(self.n_zw[zone_idx, weekday])

    def predict_grid(self, weekdays: np.ndarray) -> np.ndarray:
        """[Z, len(weekdays), 24] probabilities for a run of days."""
        return np.stack([self.p_zwh[:, int(w), :] for w in weekdays], axis=1)


def interval(p: np.ndarray, n_obs: float, z: float = 1.64) -> tuple[np.ndarray, np.ndarray]:
    """Rough 90% band (normal approximation) so the UI can show uncertainty."""
    se = np.sqrt(np.clip(p * (1 - p), 1e-6, None) / (n_obs + 2.0))
    return np.clip(p - z * se, 0.0, 1.0), np.clip(p + z * se, 0.0, 1.0)
