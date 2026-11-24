"""Open-Meteo: gridded hourly winds (no key) and CAMS PM2.5 (no key).

* Recent dates (< ~85 days): forecast API with start/end dates, 80 m winds
  (closer to the smoke-transport layer than 10 m).
* Older dates: ERA5-based archive API, 100 m winds.
* Air quality: CAMS global, hourly PM2.5, aggregated to daily means.
Multiple coordinates are sent comma-separated in one request (chunked).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import httpx
import numpy as np

from .. import cache
from ..config import settings
from ..geo import bbox_grid

FORECAST = "https://api.open-meteo.com/v1/forecast"
ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
AIR = "https://air-quality-api.open-meteo.com/v1/air-quality"
CHUNK = 100


def _get(url: str, params: dict) -> list[dict]:
    def call():
        with httpx.Client(timeout=settings.http_timeout_s) as c:
            r = c.get(url, params=params)
            r.raise_for_status()
            data = r.json()
            return data if isinstance(data, list) else [data]

    return cache.cached(("om", url, params), call)


def fetch_wind_grid(bbox, start: datetime, end: datetime, step_deg: float = 0.5, height_m: int = 80) -> dict:
    lats, lons = bbox_grid(bbox, step_deg)
    pts = [(la, lo) for la in lats for lo in lons]
    age_days = (datetime.now(timezone.utc).date() - start.date()).days
    if age_days > 85:
        url, h = ARCHIVE, 100
    else:
        url, h = FORECAST, (height_m if height_m in (10, 80, 120) else 80)
    var_s, var_d = f"wind_speed_{h}m", f"wind_direction_{h}m"
    results: list[dict] = []
    for i in range(0, len(pts), CHUNK):
        chunk = pts[i:i + CHUNK]
        params = {
            "latitude": ",".join(f"{p[0]:.3f}" for p in chunk),
            "longitude": ",".join(f"{p[1]:.3f}" for p in chunk),
            "hourly": f"{var_s},{var_d}",
            "start_date": start.date().isoformat(),
            "end_date": end.date().isoformat(),
            "timezone": "GMT",
            "wind_speed_unit": "kmh",
        }
        results.extend(_get(url, params))
    times = results[0]["hourly"]["time"]
    T, Y, X = len(times), len(lats), len(lons)
    spd = np.full((T, Y, X), np.nan)
    drc = np.full((T, Y, X), np.nan)
    for k, res in enumerate(results):
        y, x = divmod(k, X)
        spd[:, y, x] = np.array(res["hourly"][var_s], dtype=float)
        drc[:, y, x] = np.array(res["hourly"][var_d], dtype=float)
    # fill occasional gaps with the time-mean of that grid point
    for a in (spd, drc):
        m = np.nanmean(a, axis=0, keepdims=True)
        np.copyto(a, np.broadcast_to(m, a.shape), where=~np.isfinite(a))
    return {
        "times": [t + ":00+00:00" if len(t) == 16 else t for t in times],
        "lats": lats.tolist(), "lons": lons.tolist(),
        "speed_kmh": np.nan_to_num(spd, nan=5.0).tolist(),
        "direction_deg": np.nan_to_num(drc, nan=300.0).tolist(),
        "height_m": h,
        "source": "open-meteo " + ("archive (ERA5)" if url == ARCHIVE else "forecast/analysis"),
    }


def fetch_wind_forecast(bbox, hours_ahead: int = 48, step_deg: float = 0.5, height_m: int = 80) -> dict:
    """Forecast winds (80 m) and boundary-layer height on a regular grid, hourly, GMT.

    Same chunked multi-coordinate pattern as `fetch_wind_grid`, but uses `forecast_days=3`
    (today 00 UTC .. +72 h) and also returns `blh_m` (T, Y, X), clipped to 200-3000 m, for the
    mixing-height dilution factor. `hours_ahead` only validates that 3 forecast days are enough.
    """
    if hours_ahead > 48:
        raise ValueError("hours_ahead must be <= 48 (forecast_days=3 covers the next 48 h from any hour)")
    lats, lons = bbox_grid(bbox, step_deg)
    pts = [(la, lo) for la in lats for lo in lons]
    h = height_m if height_m in (10, 80, 120) else 80
    var_s, var_d = f"wind_speed_{h}m", f"wind_direction_{h}m"
    results: list[dict] = []
    for i in range(0, len(pts), CHUNK):
        chunk = pts[i:i + CHUNK]
        params = {
            "latitude": ",".join(f"{p[0]:.3f}" for p in chunk),
            "longitude": ",".join(f"{p[1]:.3f}" for p in chunk),
            "hourly": f"{var_s},{var_d},boundary_layer_height",
            "forecast_days": 3,
            "timezone": "GMT",
            "wind_speed_unit": "kmh",
        }
        # forecasts go stale: 10-minute cache (the archive helpers above use the long default TTL)
        results.extend(cache.cached(("om-fc", FORECAST, params), lambda p=params: _fetch_list(FORECAST, p), 600))
    times = results[0]["hourly"]["time"]
    T, Y, X = len(times), len(lats), len(lons)
    spd = np.full((T, Y, X), np.nan)
    drc = np.full((T, Y, X), np.nan)
    blh = np.full((T, Y, X), np.nan)
    for k, res in enumerate(results):
        y, x = divmod(k, X)
        spd[:, y, x] = np.array(res["hourly"][var_s], dtype=float)
        drc[:, y, x] = np.array(res["hourly"][var_d], dtype=float)
        blh[:, y, x] = np.array(res["hourly"]["boundary_layer_height"], dtype=float)
    for a in (spd, drc, blh):
        m = np.nanmean(a, axis=0, keepdims=True)
        np.copyto(a, np.broadcast_to(m, a.shape), where=~np.isfinite(a))
    return {
        "times": [t + ":00+00:00" if len(t) == 16 else t for t in times],
        "lats": lats.tolist(), "lons": lons.tolist(),
        "speed_kmh": np.nan_to_num(spd, nan=5.0).tolist(),
        "direction_deg": np.nan_to_num(drc, nan=300.0).tolist(),
        "blh_m": np.clip(np.nan_to_num(blh, nan=1000.0), 200, 3000).tolist(),
        "height_m": h,
        "source": "open-meteo forecast (80 m winds + boundary-layer height)",
    }


def _fetch_list(url: str, params: dict) -> list[dict]:
    with httpx.Client(timeout=settings.http_timeout_s) as c:
        r = c.get(url, params=params)
        r.raise_for_status()
        data = r.json()
        return data if isinstance(data, list) else [data]


def fetch_pm25_daily(lat: float, lon: float, start: date, end: date) -> list[dict]:
    params = {
        "latitude": f"{lat:.3f}", "longitude": f"{lon:.3f}", "hourly": "pm2_5",
        "start_date": start.isoformat(), "end_date": end.isoformat(), "timezone": "Asia/Kolkata",
    }
    res = _get(AIR, params)[0]
    times = res["hourly"]["time"]
    vals = res["hourly"]["pm2_5"]
    by_day: dict[str, list[float]] = {}
    for t, v in zip(times, vals):
        if v is not None:
            by_day.setdefault(t[:10], []).append(float(v))
    return [{"date": d, "pm25": round(float(np.mean(v)), 1), "source": "CAMS via open-meteo"}
            for d, v in sorted(by_day.items())]
