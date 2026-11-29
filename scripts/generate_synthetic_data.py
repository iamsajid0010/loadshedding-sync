#!/usr/bin/env python3
"""Generate synthetic outage history (all fake) into the SQLite database.

    python scripts/generate_synthetic_data.py --reset
    python scripts/generate_synthetic_data.py --reset --export-demo frontend/src/demo/demo-data.json

Demo logins afterwards:  demo.mirpur.1@example.com / demo1234   and   admin@example.com / admin1234
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app import db, demo_export, synthetic  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.ml import store, train  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", help="database path (default: DATABASE_PATH or backend/data/loadshedding.db)")
    ap.add_argument("--days", type=int, default=120, help="days of history (default 120)")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--reset", action="store_true", help="delete the database first")
    ap.add_argument("--export-demo", metavar="PATH", help="also write the browser-only demo dataset (JSON)")
    ap.add_argument("--train", action="store_true", help="train the model afterwards (same as scripts/train_model.py)")
    args = ap.parse_args()

    path = Path(args.db or get_settings().db_path)
    if args.reset:
        for suffix in ("", "-wal", "-shm"):
            Path(str(path) + suffix).unlink(missing_ok=True)
    conn = db.connect(path)
    db.init_db(conn)
    if conn.execute("SELECT COUNT(*) FROM zones").fetchone()[0]:
        print(f"{path} already has data. Use --reset to rebuild it.", file=sys.stderr)
        return 1

    now = db.now_ts()
    summary = synthetic.generate(conn, days=args.days, seed=args.seed, now=now)
    print(f"database : {path}")
    print(f"zones    : {summary['zones']} (from {summary['cells']} cells), merges: {summary['merges']}")
    print(f"history  : {summary['days']} days, {summary['outages']} outages, {summary['reports']} reports, {summary['users']} users")
    print("demo node API keys (for hardware/curl tests; shown once):")
    for k in summary["device_keys"]:
        print(f"  {k['device']:<26} {k['api_key']}")

    if args.train or args.export_demo:
        bundle, report = train.train(conn, now)
        store.save(bundle, report)
        print(f"model    : {report.get('reason')}")
    if args.export_demo:
        out = Path(args.export_demo)
        out.parent.mkdir(parents=True, exist_ok=True)
        data = demo_export.build(conn, now)
        out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print(f"demo data: {out} ({out.stat().st_size / 1024:.1f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
