"""Real-data training for the PM2.5 model (run via scripts/train_pm25.py, never at request time).

Needs, in .env:  OPENAQ_API_KEY (station labels)  and  FIRMS_MAP_KEY (fire feature).
Open-Meteo (CAMS + weather) needs no key.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import numpy as np

from ..config import settings
from ..engines import pm_model
from ..engines.pm_features import make_matrix, upwind_fire_load_many

BACKEND = Path(__file__).resolve().parents[2]


class MissingKeys(RuntimeError):
    pass


def require_keys() -> None:
    missing = [n for n, v in (("OPENAQ_API_KEY", settings.openaq_api_key), ("FIRMS_MAP_KEY", settings.firms_map_key))
               if not v]
    if missing:
        raise MissingKeys(
            "Real training needs " + " and ".join(missing) + " in .env (free keys: https://explore.openaq.org/register , "
            "https://firms.modaps.eosdis.nasa.gov/api/map_key/). Use `python scripts/train_pm25.py --demo` for the offline "
            "demo pipeline (synthetic data, clearly labelled).")


def write_monitors_geojson(locs: list[dict], path: Path | None = None) -> Path:
    path = path or BACKEND / "data" / "monitors.geojson"
    path.parent.mkdir(parents=True, exist_ok=True)
    fc = {"type": "FeatureCollection", "source": "OpenAQ v3 (locations with a PM2.5 sensor, iso=IN)",
          "fetched": datetime.now(timezone.utc).isoformat(timespec="seconds"),
          "features": [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [m["lon"], m["lat"]]},
                        "properties": {"id": m["id"], "name": m["name"], "sensor_id": m["sensor_id"]}} for m in locs]}
    path.write_text(json.dumps(fc), encoding="utf-8")
    return path


def build_dataset(locs: list[dict], labels: dict[int, dict[str, float]], start: date, end: date,
                  daily: dict, fires_by_day: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, int]:
    """Join station labels with CAMS/weather/fire features -> (X, y, lat, lon, n_stations_used)."""
    from ..connectors.pm_data import fires_window, snap

    rows_X, rows_y, rows_la, rows_lo, used = [], [], [], [], set()
    d = start
    while d <= end:
        key = d.isoformat()
        sel = [m for m in locs if key in labels.get(m["sensor_id"], {})]
        sel = [m for m in sel if "cams" in daily.get(snap(m["lat"], m["lon"]), {}).get(key, {})
               and "wind_from" in daily[snap(m["lat"], m["lon"])][key]]
        if sel:
            la = np.array([m["lat"] for m in sel])
            lo = np.array([m["lon"] for m in sel])
            dd = [daily[snap(m["lat"], m["lon"])][key] for m in sel]
            fl, fo, fp = fires_window(fires_by_day, d)
            fire = upwind_fire_load_many(la, lo, np.array([x["wind_from"] for x in dd]), fl, fo, fp)
            g = lambda n: np.array([x.get(n, np.nan) for x in dd])  # noqa: E731
            rows_X.append(make_matrix(g("cams"), g("temp"), g("rh"), g("wind"), g("blh_mean"), g("blh_min"), fire,
                                      la, lo, [d] * len(sel)))
            rows_y.append(np.array([labels[m["sensor_id"]][key] for m in sel]))
            rows_la.append(la), rows_lo.append(lo)
            used.update(m["sensor_id"] for m in sel)
        d += timedelta(days=1)
    if not rows_X:
        raise RuntimeError("no (station, day) rows with both a label and features")
    return (np.vstack(rows_X), np.concatenate(rows_y), np.concatenate(rows_la), np.concatenate(rows_lo), len(used))


def train_real(days: int = 120, save: bool = True, log: Callable[[str], None] = print,
               locations: list[dict] | None = None, max_stations: int | None = None) -> dict:
    from ..connectors import pm_data

    require_keys()
    end = datetime.now(timezone.utc).date() - timedelta(days=1)
    start = end - timedelta(days=days - 1)
    locs = locations if locations is not None else pm_data.openaq_india_pm25_locations()
    log(f"OpenAQ: {len(locs)} Indian locations with PM2.5")
    if save and locations is None:
        log(f"wrote {write_monitors_geojson(locs)}")
    if max_stations:
        locs = locs[:max_stations]
    labels = {}
    for i, m in enumerate(locs):
        try:
            labels[m["sensor_id"]] = pm_data.openaq_sensor_days(m["sensor_id"], start, end)
        except Exception as e:  # noqa: BLE001 - one dead sensor must not abort the run
            log(f"  sensor {m['sensor_id']} skipped: {e}")
        if i % 25 == 0:
            log(f"  labels {i}/{len(locs)}")
    locs = [m for m in locs if labels.get(m["sensor_id"])]
    log(f"{len(locs)} stations with usable daily values; fetching CAMS + weather")
    daily = pm_data.fetch_daily([(m["lat"], m["lon"]) for m in locs], start, end)
    log("fetching FIRMS fires")
    fires = pm_data.fetch_fires_daily(start - timedelta(days=1), end)
    X, y, la, lo, n_st = build_dataset(locs, labels, start, end, daily, fires)
    log(f"dataset: {len(y)} samples from {n_st} stations; training + spatial CV")
    bundle = pm_model.train(
        X, y, la, lo, data_kind="real", dates=(start.isoformat(), end.isoformat()), n_stations=n_st,
        sources=["OpenAQ v3 daily PM2.5 (CPCB and other monitors)", "CAMS PM2.5 via Open-Meteo air-quality API",
                 "ERA5 / forecast weather via Open-Meteo (temp, RH, wind, boundary-layer height)",
                 "NASA FIRMS VIIRS active fires (48 h, 400 km upwind)"],
        extra_notes=["CAMS and weather are taken at a 0.1 deg-snapped point, not at the exact station."])
    if save:
        pm_model.save(bundle, BACKEND / "models" / "pm25_model.joblib", BACKEND / "models" / "model_card.json")
        log("saved models/pm25_model.joblib and models/model_card.json")
    return bundle
