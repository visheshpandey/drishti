"""Live data for the PM2.5 map: Open-Meteo meteorology + CAMS (no key), OpenAQ v3 stations and daily PM2.5
(free key), FIRMS fires (free key, via connectors.firms).

Open-Meteo is called with up to 100 coordinates per request; every request goes through the SQLite cache.
Points are snapped to a 0.1 deg grid first (CAMS is ~0.4 deg, ERA5 0.25 deg, so nothing is lost) so that stations
and districts that share a cell share the request.
"""
from __future__ import annotations

import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

import httpx
import numpy as np

from .. import cache
from ..config import settings
from .firms import fetch_fires

FORECAST = "https://api.open-meteo.com/v1/forecast"
ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
AIR = "https://air-quality-api.open-meteo.com/v1/air-quality"
MET_VARS = "temperature_2m,relative_humidity_2m,wind_speed_10m,wind_direction_10m,boundary_layer_height"
OPENAQ = "https://api.openaq.org/v3"
RECENT_TTL_S = 600  # 10 minutes for anything that includes today/yesterday


class PmDataError(RuntimeError):
    pass


def snap(lat: float, lon: float, step: float = 0.1) -> tuple[float, float]:
    return round(round(lat / step) * step, 3), round(round(lon / step) * step, 3)


def _http_json(url: str, params: dict, headers: dict | None = None, retries: int = 5):
    delay = 5.0
    for i in range(retries):
        with httpx.Client(timeout=max(settings.http_timeout_s, 60), headers=headers) as c:
            r = c.get(url, params=params)
        if r.status_code == 429 and i < retries - 1:
            time.sleep(delay)
            delay *= 2
            continue
        r.raise_for_status()
        return r.json()
    raise PmDataError("rate limited")


def _om(url: str, params: dict, ttl_s: int | None) -> list[dict]:
    def call():
        d = _http_json(url, params)
        # Open-Meteo's free tier counts every coordinate in a request as one call (600 / minute): pace ourselves
        time.sleep(0.12 * params["latitude"].count(",") + 0.12)
        return d if isinstance(d, list) else [d]

    return cache.cached(("pmdata", url, params), call, ttl_s=ttl_s)


def _daily(times: list[str], values: list, fn) -> dict[str, float]:
    by: dict[str, list[float]] = defaultdict(list)
    for t, v in zip(times, values):
        if v is not None:
            by[t[:10]].append(float(v))
    return {d: float(fn(v)) for d, v in by.items() if v}


def fetch_daily(points: list[tuple[float, float]], start: date, end: date,
                step: float = 0.1) -> dict[tuple[float, float], dict[str, dict]]:
    """{(snapped lat, lon): {'YYYY-MM-DD': {cams, temp, rh, wind, wind_from, blh_mean, blh_min}}}
    Daily means over Asia/Kolkata calendar days."""
    pts = sorted({snap(*p, step) for p in points})
    today = datetime.now(timezone.utc).date()
    ttl = RECENT_TTL_S if end >= today - timedelta(days=2) else 7 * 86400
    days = (end - start).days + 1
    per_call = 100 if days <= 3 else 10 if days <= 31 else 4
    out: dict = {p: defaultdict(dict) for p in pts}

    # meteorology: forecast API only holds the last ~92 days, ERA5 archive covers the rest
    cut = today - timedelta(days=88)
    segments = []
    if start < cut:
        segments.append((ARCHIVE, start, min(end, cut - timedelta(days=1))))
    if end >= cut:
        segments.append((FORECAST, max(start, cut), end))
    for i in range(0, len(pts), per_call):
        chunk = pts[i:i + per_call]
        base = {"latitude": ",".join(f"{p[0]:.3f}" for p in chunk), "longitude": ",".join(f"{p[1]:.3f}" for p in chunk),
                "timezone": "Asia/Kolkata"}
        for url, s, e in segments:
            if s > e:
                continue
            res = _om(url, {**base, "hourly": MET_VARS, "start_date": s.isoformat(), "end_date": e.isoformat(),
                            "wind_speed_unit": "kmh"}, ttl)
            for p, r in zip(chunk, res):
                h = r["hourly"]
                t = h["time"]
                spd = np.array([np.nan if v is None else v for v in h["wind_speed_10m"]], float)
                drc = np.radians(np.array([np.nan if v is None else v for v in h["wind_direction_10m"]], float))
                u, v_ = -spd * np.sin(drc), -spd * np.cos(drc)
                cols = {
                    "temp": _daily(t, h["temperature_2m"], np.mean), "rh": _daily(t, h["relative_humidity_2m"], np.mean),
                    "wind": _daily(t, h["wind_speed_10m"], np.mean),
                    "blh_mean": _daily(t, h["boundary_layer_height"], np.mean),
                    "blh_min": _daily(t, h["boundary_layer_height"], np.min),
                    "_u": _daily(t, u.tolist(), np.nanmean), "_v": _daily(t, v_.tolist(), np.nanmean),
                }
                for name, d in cols.items():
                    for day, val in d.items():
                        out[p][day][name] = val
        # CAMS PM2.5 (any date)
        res = _om(AIR, {**base, "hourly": "pm2_5", "start_date": start.isoformat(), "end_date": end.isoformat()}, ttl)
        for p, r in zip(chunk, res):
            for day, val in _daily(r["hourly"]["time"], r["hourly"]["pm2_5"], np.mean).items():
                out[p][day]["cams"] = val
    for p in out:
        for day, d in out[p].items():
            u, v = d.pop("_u", None), d.pop("_v", None)
            if u is not None and v is not None:  # direction wind blows FROM, degrees clockwise from north
                d["wind_from"] = float((np.degrees(np.arctan2(-u, -v)) + 360.0) % 360.0)
    return {p: dict(v) for p, v in out.items()}


def fetch_fires_daily(start: date, end: date, bbox=(67.0, 6.0, 98.0, 37.5)) -> dict[str, tuple[np.ndarray, ...]]:
    """FIRMS fires over India grouped by UTC acquisition date: {'YYYY-MM-DD': (lat, lon, frp)}. Needs FIRMS_MAP_KEY."""
    rows = fetch_fires(bbox, start, (end - start).days + 1)
    by: dict[str, list] = defaultdict(list)
    for r in rows:
        by[r["acq_datetime"][:10]].append((r["latitude"], r["longitude"], r["frp"]))
    return {d: tuple(np.array(c, float) for c in zip(*v)) for d, v in by.items()}


def fires_window(by_day: dict, day: date, hours: int = 48) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Fires in the 48 h (2 UTC calendar days) ending on `day`."""
    parts = [by_day.get((day - timedelta(days=i)).isoformat()) for i in range(max(1, hours // 24))]
    parts = [p for p in parts if p]
    if not parts:
        z = np.array([], float)
        return z, z, z
    return tuple(np.concatenate([p[i] for p in parts]) for i in range(3))  # type: ignore[return-value]


# ---------------- OpenAQ v3 ----------------

def _aq(path: str, params: dict) -> dict:
    if not settings.openaq_api_key:
        raise PmDataError("OPENAQ_API_KEY not set")
    return cache.cached(("pmdata-openaq", path, params),
                        lambda: _http_json(OPENAQ + path, params, headers={"X-API-Key": settings.openaq_api_key}),
                        ttl_s=RECENT_TTL_S)


def openaq_india_pm25_locations() -> list[dict]:
    """All Indian OpenAQ locations with a PM2.5 sensor: [{id, name, lat, lon, sensor_id}]."""
    out, page = [], 1
    while True:
        d = _aq("/locations", {"iso": "IN", "parameters_id": 2, "limit": 1000, "page": page})
        res = d.get("results", [])
        for loc in res:
            sid = next((s["id"] for s in loc.get("sensors", []) if (s.get("parameter") or {}).get("id") == 2), None)
            c = loc.get("coordinates") or {}
            if sid and c.get("latitude") is not None:
                out.append({"id": loc["id"], "name": loc.get("name") or str(loc["id"]), "lat": c["latitude"],
                            "lon": c["longitude"], "sensor_id": sid})
        if len(res) < 1000:
            return out
        page += 1


def openaq_sensor_days(sensor_id: int, start: date, end: date, min_hours: int = 18) -> dict[str, float]:
    """Daily mean PM2.5 for one sensor. Days with fewer than `min_hours` hourly values are dropped when OpenAQ
    reports coverage; values outside [2, 1000] ug/m3 are dropped."""
    d = _aq(f"/sensors/{sensor_id}/days", {"date_from": start.isoformat(), "date_to": end.isoformat(), "limit": 1000})
    out = {}
    for r in d.get("results", []):
        v = r.get("value")
        day = ((r.get("period") or {}).get("datetimeFrom") or {}).get("local", "")[:10]
        cov = (r.get("coverage") or {}).get("observedCount")
        if v is None or not day or not (2 <= v <= 1000):
            continue
        if cov is not None and cov < min_hours:
            continue
        out[day] = float(v)
    return out
