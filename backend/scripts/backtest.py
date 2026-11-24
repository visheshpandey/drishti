"""Run Air Trace for every day in a range and write a CSV for docs/VALIDATION.md.

    python scripts/backtest.py --city delhi --start 2026-11-01 --end 2026-11-16 --hour-utc 6
"""
from __future__ import annotations

import argparse
import csv
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.models import AirTraceRequest  # noqa: E402
from app.services import air_service  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--city", default="delhi")
    p.add_argument("--start", type=date.fromisoformat, required=True)
    p.add_argument("--end", type=date.fromisoformat, required=True)
    p.add_argument("--hour-utc", type=int, default=6, help="arrival hour (06 UTC = 11:30 IST)")
    p.add_argument("--out", default=None)
    a = p.parse_args()

    out = Path(a.out or f"backtest_{a.city}.csv")
    rows = []
    d = a.start
    while d <= a.end:
        arrival = datetime(d.year, d.month, d.day, a.hour_utc, tzinfo=timezone.utc)
        r = air_service.run(AirTraceRequest(city=a.city, arrival=arrival))
        s = r["summary"]
        fs = s["fire_share"]
        rows.append({
            "date": d.isoformat(),
            "mode": r["provenance"].mode,
            "fires_on_path": s["fires_on_path"],
            "fire_influence_index": s["fire_influence_index"],
            "top_source": s["top_source"],
            "fire_share_pct": fs.get("today_share_pct"),
            "r2": fs.get("r2"),
            "reliable": fs.get("reliable"),
            "pm25_today": r["pm25"]["pm25"][-1],
        })
        print(rows[-1])
        d += timedelta(days=1)
    with out.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
