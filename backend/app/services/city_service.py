"""City Lens orchestration: Landsat LST + NDVI -> cooling model -> hotspots -> tree simulator."""
from __future__ import annotations

from datetime import date
from functools import lru_cache

import numpy as np
from fastapi import HTTPException

from ..connectors import stac
from ..demo import synthetic
from ..engines import city_lens as cl
from ..geo import haversine_km
from ..models import CityLensRequest, CitySimRequest
from ..regions import CITIES
from .common import Tracker


def _latest_year(season: str) -> int:
    today = date.today()
    if season == "summer":
        return today.year if today.month >= 7 else today.year - 1
    return today.year if today.month >= 3 else today.year - 1


@lru_cache(maxsize=16)
def _heat(city_id: str, season: str):
    city = CITIES[city_id]
    tr = Tracker()

    def live():
        lst, ndvi, ids = stac.landsat_heat(city.bbox, _latest_year(season), season)
        res_m = float(haversine_km(city.bbox[1], city.bbox[0], city.bbox[1], city.bbox[2])) * 1000 / lst.shape[1]
        return cl.HeatGrid(city.bbox, lst, ndvi, res_m), ids

    hg, ids = tr.fetch("Landsat 8/9 C2 L2 (Planetary Computer)", live,
                       lambda: (synthetic.demo_heat(city, season), []),
                       detail=f"{season} {_latest_year(season)} median LST + NDVI")
    model = cl.fit_cooling(hg)
    return hg, model, ids, tr


def _check(city_id: str):
    if city_id not in CITIES:
        raise HTTPException(404, f"unknown city '{city_id}'. Options: {', '.join(CITIES)}")


def run(req: CityLensRequest) -> dict:
    _check(req.city)
    hg, model, ids, tr = _heat(req.city, req.season)
    agg = cl.aggregate(hg, req.cell_m)
    gi = cl.getis_ord_gi_star(agg["lst"])
    cells = cl.cells_geojson(hg, agg, gi)
    lst = agg["lst"]
    hot = gi > 1.96
    city = CITIES[req.city]
    summary = {
        "cells": int(np.isfinite(lst).sum()),
        "cell_m": req.cell_m,
        "lst_mean_c": round(float(np.nanmean(lst)), 2),
        "lst_p95_c": round(float(np.nanpercentile(lst, 95)), 2),
        "lst_p5_c": round(float(np.nanpercentile(lst, 5)), 2),
        "hotspot_cells": int(hot.sum()),
        "hotspot_mean_canopy_pct": round(100 * float(np.nanmean(agg["fvc"][hot])), 1) if hot.any() else None,
        "city_mean_canopy_pct": round(100 * float(np.nanmean(agg["fvc"])), 1),
        "scenes": ids,
    }
    return {"city": {"id": city.id, "name": city.name, "bbox": city.bbox}, "cells": cells, "model": model,
            "summary": summary, "provenance": tr.provenance()}


def simulate(req: CitySimRequest) -> dict:
    _check(req.city)
    hg, model, _, tr = _heat(req.city, req.season)
    agg = cl.aggregate(hg, req.cell_m)
    delta, result = cl.simulate(agg, model, req.canopy_add_pct, req.target, req.top_n, req.cell_ids, req.cell_m)
    gi = cl.getis_ord_gi_star(agg["lst"])
    result["model"] = model
    return {"cells": cl.cells_geojson(hg, agg, gi, delta), "result": result, "provenance": tr.provenance()}
