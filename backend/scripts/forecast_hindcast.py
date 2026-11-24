"""Hindcast of the 48 h smoke forecast against Air Trace, for docs/VALIDATION.md section E.

For each start day D (06:00 UTC = 11:30 IST):
  1. forecast: fires detected in the 24 h before D -> puff model -> predicted Delhi smoke index at
     D+1 06:00 and D+2 06:00 UTC, driven by *analysis* winds (ERA5/archive via Open-Meteo), i.e. a
     perfect-wind forecast. Boundary-layer dilution is omitted (the analysis connector has no BLH).
  2. truth proxy: Air Trace's Fire Influence Index (27-member back-trajectories + the fires actually
     detected up to D+1 / D+2) at the same arrival times, same analysis winds.
It reports per-day pairs, Spearman rank correlation and the median predicted/actual ratio.

    python scripts/forecast_hindcast.py --city delhi --start 2026-11-01 --end 2026-11-14
    python scripts/forecast_hindcast.py --demo --start 2026-11-01 --end 2026-11-07   # code-path smoke test only

Needs FIRMS_MAP_KEY (live). Without it the script exits; --demo uses seeded synthetic data and its
numbers are NOT validation evidence.
"""
from __future__ import annotations

import argparse
import csv
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.connectors import firms, openmeteo  # noqa: E402
from app.demo import synthetic  # noqa: E402
from app.engines import air_trace as at  # noqa: E402
from app.engines import smoke_forecast as sf  # noqa: E402
from app.engines.trajectory import ensemble  # noqa: E402
from app.regions import CITIES  # noqa: E402
from app.services.forecast_service import _fire_tuples, _wind_field  # noqa: E402

HOURS_BACK = 48


def fii_at(wind, fires_raw, city, arrival: datetime) -> float:
    fires = []
    for f in fires_raw:
        age = (arrival - datetime.fromisoformat(f["acq_datetime"])).total_seconds() / 3600
        if -at.EMIT_AFTER_H <= age <= HOURS_BACK + at.EMIT_BEFORE_H:
            fires.append(at.Fire(f["latitude"], f["longitude"], age, f["frp"]))
    trajs = ensemble(wind, city.lat, city.lon, arrival.timestamp() / 3600, HOURS_BACK, 27)
    return at.fire_influence_index(at.attribute(fires, trajs)["per_fire"])


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--city", default="delhi")
    p.add_argument("--start", type=date.fromisoformat, required=True)
    p.add_argument("--end", type=date.fromisoformat, required=True)
    p.add_argument("--demo", action="store_true", help="synthetic data, code-path test only")
    p.add_argument("--out", default=None)
    a = p.parse_args()
    city = CITIES[a.city]
    if not a.demo and not settings.firms_map_key:
        sys.exit("FIRMS_MAP_KEY is not set: cannot fetch fire detections, so the live hindcast cannot run. "
                 "Set it in .env or pass --demo for a code-path test (synthetic, not validation).")

    rows = []
    d = a.start
    while d <= a.end:
        D = datetime(d.year, d.month, d.day, 6, tzinfo=timezone.utc)
        t_end = D + timedelta(hours=48)
        if a.demo:
            wind_raw = synthetic.demo_wind(city, D + timedelta(hours=54), 60, regime_seed=d.toordinal(), base_dir=318.0)
            fires_raw = synthetic.demo_fires(t_end, days=5)
        else:
            wind_raw = openmeteo.fetch_wind_grid(city.fire_bbox, D - timedelta(hours=54), t_end + timedelta(hours=1), 0.5, 80)
            fires_raw = firms.fetch_fires(city.fire_bbox, (D - timedelta(days=3)).date(), 7)
        wind = _wind_field(wind_raw)
        src = sf.group_sources(_fire_tuples(fires_raw, D - timedelta(hours=24), D))
        res = sf.simulate(wind, src, [sf.CityPoint(city.id, city.lat, city.lon)], D.timestamp() / 3600, 48)
        idx = res["index"][city.id]
        for lead, h in ((1, 24), (2, 48)):
            arrival = D + timedelta(hours=h)
            pred = float(idx[max(0, h - 1):h + 2].mean())  # +-1 h around the arrival hour
            actual = fii_at(wind, fires_raw, city, arrival)
            rows.append({"start": d.isoformat(), "lead_days": lead, "predicted_index": round(pred, 2),
                         "air_trace_fii": round(actual, 2), "ratio": round(pred / actual, 2) if actual > 0 else None,
                         "n_sources": len(src), "mode": "demo" if a.demo else "live"})
            print(rows[-1])
        d += timedelta(days=1)

    out = Path(a.out or f"forecast_hindcast_{a.city}{'_DEMO' if a.demo else ''}.csv")
    with out.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {out}")
    from scipy.stats import spearmanr

    for lead in (1, 2):
        r = [x for x in rows if x["lead_days"] == lead]
        if len(r) >= 5:
            rho, pv = spearmanr([x["predicted_index"] for x in r], [x["air_trace_fii"] for x in r])
            ratios = [x["ratio"] for x in r if x["ratio"] is not None]
            print(f"lead D+{lead}: n={len(r)} spearman={rho:.2f} (p={pv:.3f}) median ratio={np.median(ratios):.2f}"
                  + ("   [DEMO DATA: not validation]" if a.demo else ""))
        else:
            print(f"lead D+{lead}: n={len(r)} (<5, no correlation reported)")


if __name__ == "__main__":
    main()
