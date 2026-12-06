"""GET /api/no2: gridded Sentinel-5P NO2 overlay + Gi* hotspots labelled with the nearest power plant."""
from __future__ import annotations

from datetime import date

import numpy as np
from fastapi import HTTPException

from .. import cache
from ..demo import no2_synthetic
from ..engines import no2
from ..imaging import data_url
from .common import Tracker

TTL_S = 600  # 10 minutes
DEFAULT_BBOX = (68.0, 6.5, 97.5, 37.1)


def parse_bbox(s: str | None) -> tuple[float, float, float, float]:
    if not s:
        return DEFAULT_BBOX
    try:
        w, so, e, n = (float(x) for x in s.split(","))
    except ValueError:
        raise HTTPException(400, "bbox must be 'west,south,east,north'")
    if not (-180 <= w < e <= 180 and -90 <= so < n <= 90):
        raise HTTPException(400, "bbox out of range")
    rows, cols = no2.grid_shape((w, so, e, n))
    if rows * cols > no2.MAX_CELLS:
        raise HTTPException(400, "bbox too large for the 0.05 deg grid; use a smaller area")
    return round(w, 2), round(so, 2), round(e, 2), round(n, 2)


def get(bbox_s: str | None, days: int) -> dict:
    bbox = parse_bbox(bbox_s)
    days = max(1, min(int(days), 30))
    tr = Tracker()

    def live():
        from ..connectors import sentinel5p

        return cache.cached(("no2", bbox, days, date.today().isoformat()), lambda: _pack(sentinel5p.fetch_mean(bbox, days)), TTL_S)

    def demo():
        f, n = no2_synthetic.demo_no2_mean(bbox)
        return _pack((f, n))

    def _pack(res):  # JSON-able so it can sit in the SQLite cache
        f, n = res
        return {"field": np.where(np.isfinite(f), np.round(f, 2), None).tolist(), "orbits": n}

    packed = tr.fetch("Sentinel-5P TROPOMI NO2 (Planetary Computer)", live, demo,
                      detail=f"qa_value >= {no2.QA_MIN}, {days}-day mean on a {no2.RES_DEG} deg grid")
    field = np.array(packed["field"], dtype=float)  # None -> nan
    plants = no2.load_plants()
    p = np.nanpercentile(field, 99) if np.isfinite(field).any() else 1.0
    vmax = float(max(20.0, p))
    hs = no2.hotspots(field, bbox, plants=plants)
    if not plants:
        tr.notes.append("WRI power-plant file (data/power_plants_india.csv) absent: hotspots are not labelled.")
    rows, cols = field.shape
    extent = [bbox[0], bbox[1], round(bbox[0] + cols * no2.RES_DEG, 4), round(bbox[1] + rows * no2.RES_DEG, 4)]
    return {
        "bbox": list(bbox), "extent": extent, "resolution_deg": no2.RES_DEG, "days": days, "orbits_used": packed["orbits"],
        "unit": "umol/m2", "vmax": round(vmax, 1), "qa_min": no2.QA_MIN,
        "image": data_url(no2.colorize(field, vmax)),
        "stats": no2.summarize_field(field),
        "hotspots": hs,
        "plants_source": "WRI Global Power Plant Database v1.3 (CC BY 4.0), India combustion plants" if plants else None,
        "note": "Tropospheric NO2 column (satellite), not surface concentration. Hotspots: Getis-Ord Gi* z>1.96 and local maxima; "
                "plant label = nearest WRI plant within 15 km, which suggests but does not prove the source.",
        "provenance": tr.provenance(),
    }
