"""OpenAQ v3: observed PM2.5 from ground monitors (CPCB stations are mirrored there).

Requires a free key in the X-API-Key header (explore.openaq.org/register).
Used in preference to CAMS model PM2.5 when available, because the fire-share
regression should be fitted on observations, not on a model that already
contains fire emissions.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date

import httpx
import numpy as np

from .. import cache
from ..config import settings

BASE = "https://api.openaq.org/v3"
PM25_PARAMETER_ID = 2


class OpenAQError(RuntimeError):
    pass


def _get(path: str, params: dict) -> dict:
    if not settings.openaq_api_key:
        raise OpenAQError("OPENAQ_API_KEY not set")

    def call():
        with httpx.Client(timeout=settings.http_timeout_s, headers={"X-API-Key": settings.openaq_api_key}) as c:
            r = c.get(BASE + path, params=params)
            r.raise_for_status()
            return r.json()

    return cache.cached(("openaq", path, params), call)


def fetch_pm25_daily(lat: float, lon: float, start: date, end: date, radius_m: int = 25000,
                     max_sensors: int = 10) -> list[dict]:
    locs = _get("/locations", {"coordinates": f"{lat:.4f},{lon:.4f}", "radius": radius_m,
                               "parameters_id": PM25_PARAMETER_ID, "limit": 100})
    sensor_ids = []
    for loc in locs.get("results", []):
        for s in loc.get("sensors", []):
            if (s.get("parameter") or {}).get("name") == "pm25":
                sensor_ids.append(s["id"])
    if not sensor_ids:
        raise OpenAQError("no PM2.5 sensors near city")
    per_day: dict[str, list[float]] = defaultdict(list)
    for sid in sensor_ids[:max_sensors]:
        data = _get(f"/sensors/{sid}/days", {"date_from": start.isoformat(), "date_to": end.isoformat(), "limit": 100})
        for r in data.get("results", []):
            v = r.get("value")
            day = ((r.get("period") or {}).get("datetimeFrom") or {}).get("local", "")[:10]
            if v is not None and day and 0 <= v < 2000:
                per_day[day].append(float(v))
    if not per_day:
        raise OpenAQError("no daily PM2.5 values returned")
    return [{"date": d, "pm25": round(float(np.median(v)), 1), "n_sensors": len(v), "source": "OpenAQ (observed)"}
            for d, v in sorted(per_day.items())]
