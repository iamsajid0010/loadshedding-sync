#!/usr/bin/env python3
"""Evaluate forecast quality on held-out days and print a calibration (reliability) table.

    python scripts/evaluate_model.py            # re-score the saved model if there is one, else re-train
    python scripts/evaluate_model.py --json     # machine-readable

Headline metrics are Brier score, log loss and ECE (calibration). Accuracy is shown last on purpose:
for probabilistic forecasts it hides overconfidence.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app import db  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.ml import store, train  # noqa: E402

COLS = ("brier", "brier_skill", "log_loss", "ece", "auc", "accuracy_at_0.5")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    conn = db.connect(get_settings().db_path)
    db.init_db(conn)
    now = db.now_ts()
    bundle = store.load_bundle()
    report = train.evaluate(conn, now, bundle) if bundle else None
    if report is None:
        _, report = train.train(conn, now)

    if args.json:
        print(json.dumps(report, indent=2))
        return 0
    print(report.get("reason", ""))
    if "baseline" not in report:
        return 0
    sp = report["split"]
    print(f"\nzones={report['zones']} days={report['days']}  train={sp['train_days']}d "
          f"calibration={sp['calibration_days']}d test={sp['test_days']}d (from {sp['test_start']})\n")
    print(f"{'model':<16}" + "".join(f"{c:>16}" for c in COLS))
    for name in ("baseline", "gbm_raw", "gbm_calibrated"):
        s = report[name]
        print(f"{name:<16}" + "".join(f"{'-' if s[c] is None else s[c]:>16}" for c in COLS))
    print(f"\nBrier gain of calibrated booster vs baseline: {report['brier_gain_vs_baseline']:+.1%}   -> use_gbm={report['use_gbm']}")
    for key in ("baseline", "gbm_calibrated"):
        print(f"\nReliability ({key}): predicted vs observed outage frequency per probability bin")
        print(f"{'bin':<10}{'n':>7}{'predicted':>12}{'observed':>11}")
        for r in report["reliability"][key]:
            if r["n"]:
                print(f"{r['bin']:<10}{r['n']:>7}{r['mean_pred']:>12.3f}{r['observed']:>11.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
