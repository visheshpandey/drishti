"""Train the district PM2.5 model.

    python scripts/train_pm25.py --demo      # offline, synthetic data, a few seconds; writes models/demo/
    python scripts/train_pm25.py             # REAL run: needs OPENAQ_API_KEY and FIRMS_MAP_KEY in .env
    python scripts/train_pm25.py --days 90 --max-stations 200

The real run writes models/pm25_model.joblib + models/model_card.json and data/monitors.geojson.
Only a real run produces model-card metrics that may be quoted as accuracy.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _load_env() -> None:
    env = ROOT.parent / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"'))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--days", type=int, default=120)
    ap.add_argument("--max-stations", type=int, default=None)
    a = ap.parse_args()
    _load_env()
    t = time.time()
    if a.demo:
        os.environ["DRISHTI_MODE"] = "demo"
    from app.services import pm_service, pm_training

    try:
        bundle = pm_service.train_demo() if a.demo else pm_training.train_real(a.days, max_stations=a.max_stations)
    except pm_training.MissingKeys as e:
        sys.exit(f"ERROR: {e}")
    c = bundle["card"]
    v = c["validation"]
    print(f"[{c['label']}] {c['n_samples']} samples, {c['n_stations']} stations, {time.time() - t:.1f}s")
    print("model     ", v["model"])
    print("CAMS alone", v["cams_raw"])
    print("CAMS recal", v["cams_recalibrated"])
    print("80% interval coverage", v["interval_80_coverage"])
    print(c["verdict"])


if __name__ == "__main__":
    main()
