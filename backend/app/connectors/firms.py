"""NASA FIRMS active-fire detections (VIIRS 375 m).

Endpoint: /api/area/csv/{MAP_KEY}/{SOURCE}/{west,south,east,north}/{DAY_RANGE}/{YYYY-MM-DD}
returns detections for [DATE, DATE + DAY_RANGE - 1]; DAY_RANGE is 1..10.
Free MAP_KEY: https://firms.modaps.eosdis.nasa.gov/api/map_key/
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, timedelta, timezone

import httpx

from .. import cache
from ..config import settings

BASE = "https://firms.modaps.eosdis.nasa.gov/api/area/csv"


class FirmsError(RuntimeError):
    pass


def _parse(text: str, source: str) -> list[dict]:
    if text.lstrip().lower().startswith(("invalid", "error", "<")):
        raise FirmsError(text.strip()[:200])
    rows = []
    for r in csv.DictReader(io.StringIO(text)):
        try:
            t = r.get("acq_time", "0000").zfill(4)
            acq = datetime.strptime(f"{r['acq_date']} {t}", "%Y-%m-%d %H%M").replace(tzinfo=timezone.utc)
            rows.append({
                "latitude": float(r["latitude"]),
                "longitude": float(r["longitude"]),
                "frp": float(r.get("frp") or 0.0),
                "confidence": (r.get("confidence") or "n").lower()[:1],
                "acq_datetime": acq.isoformat(),
                "satellite": r.get("satellite", ""),
                "daynight": r.get("daynight", ""),
                "source": source,
            })
        except (KeyError, ValueError):
            continue
    return rows


def fetch_fires(bbox: tuple[float, float, float, float], start: date, days: int,
                sources: list[str] | None = None) -> list[dict]:
    if not settings.firms_map_key:
        raise FirmsError("FIRMS_MAP_KEY not set")
    sources = sources or settings.firms_sources
    area = ",".join(f"{v:.3f}" for v in bbox)
    out: list[dict] = []
    with httpx.Client(timeout=settings.http_timeout_s) as client:
        for src in sources:
            d0 = start
            remaining = days
            while remaining > 0:
                n = min(5, remaining)  # FIRMS API: day range must be 1..5
                url = f"{BASE}/{settings.firms_map_key}/{src}/{area}/{n}/{d0.isoformat()}"

                def get(url=url, src=src):
                    r = client.get(url)
                    r.raise_for_status()
                    return _parse(r.text, src)

                out.extend(cache.cached(("firms", src, area, n, d0.isoformat()), get, ttl_s=3 * 3600))
                d0 += timedelta(days=n)
                remaining -= n
    # drop low-confidence detections; they are mostly hot surfaces, not fires
    return [f for f in out if f["confidence"] != "l"]
