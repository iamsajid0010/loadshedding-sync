#!/usr/bin/env python3
"""Train the forecasting models from the outage history in the database.

    python scripts/train_model.py

Baseline first (always), then gradient boosting + isotonic calibration when there is enough
history. The booster is only used by the API if it beats the baseline AND is well calibrated.
Writes backend/data/models/{gbm_bundle.joblib, model_report.json}.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app import db  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.ml import store, train  # noqa: E402


def main() -> int:
    cfg = get_settings()
    conn = db.connect(cfg.db_path)
    db.init_db(conn)
    bundle, report = train.train(conn, db.now_ts())
    out = store.save(bundle, report)
    print(f"database : {cfg.db_path}")
    print(f"result   : {report.get('reason')}")
    if "baseline" in report:
        for name in ("baseline", "gbm_raw", "gbm_calibrated"):
            s = report[name]
            print(f"  {name:<15} brier={s['brier']:.4f}  ece={s['ece']:.4f}  logloss={s['log_loss']:.4f}  auc={s['auc']}")
    print(f"saved to : {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
