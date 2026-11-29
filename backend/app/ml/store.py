"""Persist / load the trained model bundle (joblib) next to a human-readable metrics file."""
from __future__ import annotations

import json
from pathlib import Path

import joblib

from ..config import get_settings

MODEL_FILE = "gbm_bundle.joblib"
REPORT_FILE = "model_report.json"


def _dir(model_dir: str | None) -> Path:
    p = Path(model_dir or get_settings().model_dir)
    p.mkdir(parents=True, exist_ok=True)
    return p


def save(bundle: dict | None, report: dict, model_dir: str | None = None) -> Path:
    d = _dir(model_dir)
    if bundle is not None:
        joblib.dump(bundle, d / MODEL_FILE)
    elif (d / MODEL_FILE).exists():
        (d / MODEL_FILE).unlink()  # a stale model must not survive a baseline-only retrain
    (d / REPORT_FILE).write_text(json.dumps(report, indent=2), encoding="utf-8")
    return d


_CACHE: dict[str, tuple[float, dict]] = {}  # path -> (mtime, bundle): avoid re-reading on every request


def load_bundle(model_dir: str | None = None) -> dict | None:
    f = _dir(model_dir) / MODEL_FILE
    if not f.exists():
        _CACHE.pop(str(f), None)
        return None
    mtime = f.stat().st_mtime
    hit = _CACHE.get(str(f))
    if hit and hit[0] == mtime:
        return hit[1]
    try:
        bundle = joblib.load(f)
    except Exception:  # corrupt or incompatible file: fall back to the baseline
        return None
    _CACHE[str(f)] = (mtime, bundle)
    return bundle


def load_report(model_dir: str | None = None) -> dict | None:
    f = _dir(model_dir) / REPORT_FILE
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
