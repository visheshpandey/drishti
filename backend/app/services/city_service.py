"""City Lens orchestration: Landsat LST + NDVI -> cooling model -> hotspots -> tree simulator."""
from __future__ import annotations

from datetime import date
from functools import lru_cache

import numpy as np
from fastapi import HTTPException

from ..connectors import stac
from ..demo import phase5, synthetic
from ..engines import city_lens as cl
from ..engines import heat_vulnerability as hv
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
    _attach_albedo(hg, city_id, season, tr)
    return hg, model, ids, tr


def _attach_albedo(hg, city_id: str, season: str, tr: Tracker) -> None:
    """Broadband albedo + roof fraction on the heat grid (live Landsat, or demo consistent with demo_heat)."""
    if tr.sources and tr.sources[-1]["mode"] == "demo":
        hg.albedo, hg.built = phase5.demo_albedo(hg, city_id, season)
        tr.notes.append("Albedo and roof fraction are synthetic (demo scene).")
        return
    try:
        alb, built, src = stac.landsat_albedo_built(hg.bbox, _latest_year(season), season)
        if alb.shape != hg.lst_c.shape:
            raise RuntimeError("albedo grid differs from LST grid")
        hg.albedo, hg.built = alb, built
        tr.sources.append({"name": "Landsat albedo (Liang 2001) + roof fraction", "mode": "live", "detail": src})
    except Exception as e:  # noqa: BLE001
        tr.notes.append(f"Albedo/roof fraction unavailable ({type(e).__name__}); cool-roof scenario disabled.")


@lru_cache(maxsize=16)
def _roof_model(city_id: str, season: str) -> dict | None:
    hg = _heat(city_id, season)[0]
    if hg.albedo is None:
        return None
    return hv.fit_albedo_model(hg.lst_c, hg.ndvi, hg.albedo)


def _population(city, tr: Tracker):
    from .pm_service import DATA, _synthetic_pop

    p = DATA / "pop" / f"{city.id}.npz"
    if p.exists():
        z = np.load(p, allow_pickle=False)
        tr.sources.append({"name": "Population (WorldPop 2020)", "mode": "live",
                           "detail": f"{z['source']}; static file in backend/data/pop"})
        return z["pop"].astype(float), z["lats"], z["lons"]
    tr.sources.append({"name": "Population", "mode": "demo", "detail": "SYNTHETIC population grid"})
    tr.notes.append("WorldPop grid for this city not downloaded; a SYNTHETIC population grid is used.")
    return _synthetic_pop(city)


def _hvi(city_id: str, season: str, cell_m: int):
    city = CITIES[city_id]
    hg, _, _, tr0 = _heat(city_id, season)
    tr = Tracker()
    tr.sources, tr.notes = list(tr0.sources), list(tr0.notes)
    agg = cl.aggregate(hg, cell_m)
    pop, plats, plons = _population(city, tr)
    w, s, e, n = hg.bbox
    f, rows, cols = agg["factor"], agg["rows"], agg["cols"]
    H, W = hg.lst_c.shape
    dlon, dlat = (e - w) / W * f, (n - s) / H * f
    clon = w + (np.arange(cols) + 0.5) * dlon
    clat = n - (np.arange(rows) + 0.5) * dlat
    CLON, CLAT = np.meshgrid(clon, clat)
    dens = hv.sample_density(pop, plats, plons, CLAT, CLON)
    out = hv.hvi(agg["lst"], dens, agg["fvc"])
    return agg, out, dens, CLAT, CLON, tr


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
    vuln = _hvi(req.city, req.season, req.cell_m)[1]["index"] if req.target == "vulnerable" else None
    roof_model = _roof_model(req.city, req.season)
    delta, result = cl.simulate(agg, model, req.canopy_add_pct, req.target, req.top_n, req.cell_ids, req.cell_m,
                                cool_roof_pct=req.cool_roof_pct, roof_model=roof_model, vulnerability=vuln)
    gi = cl.getis_ord_gi_star(agg["lst"])
    result["model"] = model
    result["roof_model"] = roof_model
    result["context"] = ("TERI's smart-surfaces study for Bhopal estimated up to 3 deg C of citywide cooling from "
                         "cool roofs and reflective surfaces; this tool reports a city-specific, surface-temperature estimate.")
    return {"cells": cl.cells_geojson(hg, agg, gi, delta), "result": result, "provenance": tr.provenance()}


def vulnerability(req: CityLensRequest) -> dict:
    _check(req.city)
    agg, out, dens, clat, clon, tr = _hvi(req.city, req.season, req.cell_m)
    hg = _heat(req.city, req.season)[0]
    gi = cl.getis_ord_gi_star(agg["lst"])
    cells = cl.cells_geojson(hg, agg, gi)
    for ft in cells["features"]:
        r, c = ft["properties"]["id"][1:].split("c")
        r, c = int(r), int(c)
        p = ft["properties"]
        p["hvi"] = round(float(out["index"][r, c]), 3)
        p["pop_density"] = round(float(dens[r, c]))
        p["hvi_lst"], p["hvi_pop"], p["hvi_nocanopy"] = (round(float(out[k][r, c]), 3) for k in ("lst", "pop_density", "no_canopy"))
    feats = sorted(cells["features"], key=lambda f: -f["properties"]["hvi"])
    top = []
    for i, ft in enumerate(feats[:20], start=1):
        p = ft["properties"]
        r, c = (int(x) for x in p["id"][1:].split("c"))
        top.append({"rank": i, "id": p["id"], "hvi": p["hvi"], "lat": round(float(clat[r, c]), 4), "lon": round(float(clon[r, c]), 4),
                    "lst_c": p["lst_c"], "pop_density": p["pop_density"], "canopy_pct": p["canopy_pct"],
                    "components": {"lst": p["hvi_lst"], "pop_density": p["hvi_pop"], "no_canopy": p["hvi_nocanopy"]}})
    tr.notes.append("Ward boundaries not bundled (datameet licence/offline check); the planning grid "
                    f"({req.cell_m} m cells) is used instead of wards.")
    return {"city": {"id": req.city, "name": CITIES[req.city].name, "bbox": CITIES[req.city].bbox}, "cells": cells,
            "top": top, "unit": "grid_cell",
            "method": "HVI = unweighted mean of min-max normalised [LST, population density, 1 - canopy fraction]",
            "provenance": tr.provenance()}
