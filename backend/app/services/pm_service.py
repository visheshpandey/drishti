"""Service layer for the PM2.5 district map (#3) and the monitor-gap optimiser (#14).

Model choice:
  * DRISHTI_MODE=demo            -> synthetic pipeline only (trained offline in a few seconds, labelled DEMO).
  * live / auto + real model     -> models/pm25_model.joblib (trained by scripts/train_pm25.py on OpenAQ + FIRMS
                                    + Open-Meteo data) with live CAMS / weather / fire features.
  * live / auto, no real model   -> falls back to the demo pipeline and says so in `provenance`.
"""
from __future__ import annotations

import json
import threading
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import numpy as np
from fastapi import HTTPException

from .. import cache
from ..config import settings
from ..demo import pm_synthetic as demo
from ..engines import pm_model
from ..engines.monitor_gap import optimise
from ..engines.pm_features import make_matrix, upwind_fire_load_many
from ..geo import haversine_km, point_in_polygon
from ..health import health_fields
from ..regions import CITIES
from .common import Tracker

BACKEND = Path(__file__).resolve().parents[2]
DATA = BACKEND / "data"
MODELS = BACKEND / "models"
CACHE_TTL_S = 600  # 10 minutes
LIVE_SNAP = 0.25  # deg; CAMS is ~0.4 deg and ERA5 0.25 deg, so coarser snapping loses nothing and saves API calls
_lock = threading.Lock()
_demo_bundle: dict | None = None
_real_bundle: dict | None = None


# ---------------------------------------------------------------- static data

@lru_cache(maxsize=1)
def districts() -> dict:
    p = DATA / "districts.geojson"
    if not p.exists():
        raise HTTPException(503, "data/districts.geojson missing: run `python scripts/fetch_districts.py`")
    fc = json.loads(p.read_text(encoding="utf-8"))
    feats = fc["features"]
    lat = np.array([f["properties"]["lat"] for f in feats])
    lon = np.array([f["properties"]["lon"] for f in feats])
    boxes = []
    for f in feats:
        xs = [pt[0] for poly in f["geometry"]["coordinates"] for pt in poly[0]]
        ys = [pt[1] for poly in f["geometry"]["coordinates"] for pt in poly[0]]
        boxes.append((min(xs), min(ys), max(xs), max(ys)))
    return {"features": feats, "lat": lat, "lon": lon, "boxes": boxes, "source": fc.get("source", "")}


# ---------------------------------------------------------------- models

def _demo_paths() -> tuple[Path, Path]:
    return MODELS / "demo" / "pm25_model_demo.joblib", MODELS / "demo" / "model_card_demo.json"


def train_demo(save: bool = True) -> dict:
    """Offline pipeline: synthetic stations -> features -> spatial CV vs CAMS -> final models. Seconds, no network."""
    d = districts()
    sl, so, _ = demo.demo_stations(d["lat"], d["lon"], 110)
    X, y, la, lo, days = demo.demo_training_set(sl, so, n_days=60)
    bundle = pm_model.train(
        X, y, la, lo, data_kind="demo", dates=(days[0].isoformat(), days[-1].isoformat()), n_stations=len(sl),
        sources=["SIMULATED station PM2.5 (smooth field + noise)", "SIMULATED CAMS-like field (biased copy)",
                 "SIMULATED meteorology and fires"], params=pm_model.FAST_PARAMS,
        extra_notes=["Synthetic data: metrics validate the code path only."])
    if save:
        mp, cp = _demo_paths()
        pm_model.save(bundle, mp, cp)
    return bundle


def demo_model() -> dict:
    global _demo_bundle
    with _lock:
        if _demo_bundle is None:
            mp, cp = _demo_paths()
            _demo_bundle = pm_model.load(mp, cp) or train_demo()
        return _demo_bundle


def real_model() -> dict | None:
    """The model trained on real data, or None. Never used in demo mode."""
    global _real_bundle
    if not settings.allow_live:
        return None
    with _lock:
        if _real_bundle is None:
            b = pm_model.load(MODELS / "pm25_model.joblib", MODELS / "model_card.json")
            if b and b["card"].get("data_kind") == "real":
                _real_bundle = b
        return _real_bundle


def model_card(bundle: dict) -> dict:
    return bundle["card"]


# ---------------------------------------------------------------- monitors

def _load_monitors_file() -> list[tuple[float, float, str]]:
    p = DATA / "monitors.geojson"
    if not p.exists():
        raise FileNotFoundError("data/monitors.geojson missing: run `python scripts/fetch_monitors.py` (needs OPENAQ_API_KEY)")
    fc = json.loads(p.read_text(encoding="utf-8"))
    return [(f["geometry"]["coordinates"][1], f["geometry"]["coordinates"][0], f["properties"].get("name", ""))
            for f in fc["features"]]


def monitors_india(t: Tracker) -> list[tuple[float, float, str]]:
    def demo_fn():
        d = districts()
        la, lo, idx = demo.demo_stations(d["lat"], d["lon"], 110)
        return [(float(a), float(b), f"Demo station near {d['features'][i]['properties']['name']}")
                for a, b, i in zip(la, lo, idx)]

    return t.fetch("Monitor locations (OpenAQ)", _load_monitors_file, demo_fn, can_live=True,
                   detail="data/monitors.geojson")


def _assign_monitors(mons: list[tuple[float, float, str]]) -> tuple[np.ndarray, list[str | None], np.ndarray]:
    d = districts()
    n = len(d["features"])
    counts = np.zeros(n, int)
    for la, lo, _ in mons:
        for i, (w, s, e, nn) in enumerate(d["boxes"]):
            if w <= lo <= e and s <= la <= nn:
                if any(point_in_polygon(la, lo, poly[0]) for poly in d["features"][i]["geometry"]["coordinates"]):
                    counts[i] += 1
                    break
    names: list[str | None] = [None] * n
    dist = np.full(n, np.nan)
    if mons:
        ml = np.array([m[0] for m in mons])
        mo = np.array([m[1] for m in mons])
        for i in range(n):
            dd = haversine_km(d["lat"][i], d["lon"][i], ml, mo)
            j = int(np.argmin(dd))
            names[i], dist[i] = mons[j][2], float(dd[j])
    return counts, names, dist


# ---------------------------------------------------------------- feature building + prediction

def _live_features(lat: np.ndarray, lon: np.ndarray, day: date, need_fires: bool = True) -> np.ndarray:
    from ..connectors import pm_data

    pts = list(zip(lat.tolist(), lon.tolist()))
    daily = pm_data.fetch_daily(pts, day, day, step=LIVE_SNAP)
    key = day.isoformat()
    fires = pm_data.fetch_fires_daily(day - timedelta(days=1), day) if need_fires else {}
    fl, fo, fp = pm_data.fires_window(fires, day)
    nan = float("nan")

    def col(name):
        return np.array([daily.get(pm_data.snap(a, b, LIVE_SNAP), {}).get(key, {}).get(name, nan) for a, b in pts])

    wfrom = col("wind_from")
    fire = upwind_fire_load_many(lat, lon, np.nan_to_num(wfrom, nan=0.0), fl, fo, fp)
    X = make_matrix(col("cams"), col("temp"), col("rh"), col("wind"), col("blh_mean"), col("blh_min"), fire,
                    lat, lon, [day] * len(lat))
    if np.isnan(X[:, 0]).mean() > 0.2:
        raise RuntimeError("CAMS missing for more than 20% of points")
    return X


def predict_points(lat: np.ndarray, lon: np.ndarray, day: date, t: Tracker) -> tuple[tuple, dict]:
    """(pm, p10, p90) at points plus the model bundle used. Real model on live features, else demo pipeline."""
    rm = real_model()

    def live():
        X = _live_features(lat, lon, day)
        return pm_model.predict_trio(rm["trio"], X), rm

    def demo_fn():
        X, _ = demo.demo_features(lat, lon, day)
        b = demo_model()
        return pm_model.predict_trio(b["trio"], X), b

    out, bundle = t.fetch("PM2.5 model estimate", live, demo_fn, can_live=rm is not None,
                          detail="trained on real stations; live CAMS + weather + FIRMS features")
    if rm is None and settings.allow_live:
        t.notes.append("No real-data model found (models/pm25_model.joblib). Showing the DEMO model: see "
                       "docs/METHODOLOGY.md for the training command.")
    return out, bundle


# ---------------------------------------------------------------- /api/pm-map

def _parse_day(s: str | None) -> date:
    today = datetime.now(timezone.utc).date()
    if not s:
        return today - timedelta(days=1)
    try:
        d = date.fromisoformat(s)
    except ValueError as e:
        raise HTTPException(422, "date must be YYYY-MM-DD") from e
    if d > today:
        raise HTTPException(422, "date is in the future")
    if d < date(2022, 8, 1):
        raise HTTPException(422, "CAMS global PM2.5 is only available from 2022-08")
    return d


def pm_map(day_s: str | None) -> dict:
    day = _parse_day(day_s)
    key = ("pm-map", settings.mode, day.isoformat(), real_model() is not None)
    return cache.cached(key, lambda: _pm_map(day), ttl_s=CACHE_TTL_S)


def _pm_map(day: date) -> dict:
    t = Tracker()
    d = districts()
    (pm, p10, p90), bundle = predict_points(d["lat"], d["lon"], day, t)
    mons = monitors_india(t)
    counts, names, dist = _assign_monitors(mons)
    feats = []
    for i, f in enumerate(d["features"]):
        pr = f["properties"]
        v = float(pm[i])
        feats.append({"type": "Feature", "geometry": f["geometry"], "properties": {
            "id": pr["id"], "name": pr["name"], "state": pr["state"], "pm25": round(v, 1),
            "p10": round(float(p10[i]), 1), "p90": round(float(p90[i]), 1), **health_fields(v),
            "has_monitor": bool(counts[i] > 0), "n_monitors": int(counts[i]), "nearest_monitor": names[i],
            "nearest_monitor_km": None if np.isnan(dist[i]) else round(float(dist[i]), 0)}})
    without = int((counts == 0).sum())
    order = np.argsort(-pm)[:5]
    card = model_card(bundle)
    return {
        "date": day.isoformat(),
        "districts": {"type": "FeatureCollection", "features": feats},
        "summary": {
            "n_districts": len(feats), "n_without_monitor": without,
            "pct_without_monitor": round(100.0 * without / len(feats), 1),
            "mean_pm25": round(float(pm.mean()), 1),
            "worst": [{"name": feats[i]["properties"]["name"], "state": feats[i]["properties"]["state"],
                       "pm25": feats[i]["properties"]["pm25"],
                       "has_monitor": feats[i]["properties"]["has_monitor"]} for i in order],
            "boundaries": "Census-2011 districts (641), datameet/maps, MIT licence",
        },
        "model_card": card,
        "is_demo_model": card.get("data_kind") != "real",
        "provenance": t.provenance().model_dump(mode="json"),
    }


# ---------------------------------------------------------------- /api/monitor-gap

def _synthetic_pop(city) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    w, s, e, n = city.bbox
    lats = n - (np.arange(116) + 0.5) * (n - s) / 116
    lons = w + (np.arange(122) + 0.5) * (e - w) / 122
    X, Y = np.meshgrid(lons, lats)
    r = np.random.default_rng(sum(map(ord, city.id)))
    pop = np.zeros_like(X)
    for _ in range(6):
        cx, cy = r.uniform(w, e), r.uniform(s, n)
        sg = r.uniform(0.02, 0.06)
        pop += r.uniform(2000, 9000) * np.exp(-(((X - cx) ** 2 + (Y - cy) ** 2) / (2 * sg ** 2)))
    return pop, lats, lons


def _population(city, t: Tracker) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    p = DATA / "pop" / f"{city.id}.npz"
    if p.exists():
        z = np.load(p, allow_pickle=False)
        t.sources.append({"name": "Population (WorldPop 2020)", "mode": "live",
                          "detail": f"{z['source']}; real data, static file"})
        return z["pop"].astype(float), z["lats"], z["lons"]
    t.sources.append({"name": "Population", "mode": "demo", "detail": "SYNTHETIC population grid"})
    t.notes.append("WorldPop grid for this city not downloaded (python scripts/fetch_population.py); "
                   "a SYNTHETIC population grid is used.")
    return _synthetic_pop(city)


def monitor_gap(city_id: str, k: int, radius_km: float) -> dict:
    city = CITIES.get(city_id)
    if not city:
        raise HTTPException(404, f"unknown city {city_id}")
    day = _parse_day(None)
    key = ("monitor-gap", settings.mode, city_id, k, round(radius_km, 2), day.isoformat(), real_model() is not None)
    return cache.cached(key, lambda: _monitor_gap(city, k, radius_km, day), ttl_s=CACHE_TTL_S)


def _monitor_gap(city, k: int, radius_km: float, day: date) -> dict:
    t = Tracker()
    pop, lats, lons = _population(city, t)
    w, s, e, n = city.bbox
    margin = radius_km / 111.0

    def live_mons():
        return [m for m in _load_monitors_file() if w - margin <= m[1] <= e + margin and s - margin <= m[0] <= n + margin]

    mons = t.fetch("Monitor locations (OpenAQ)", live_mons, lambda: demo.demo_city_monitors(city.id, city.bbox),
                   detail="data/monitors.geojson")
    # PM2.5 on a coarse 0.05 deg grid, bilinearly interpolated to the 500 m cells
    clats = np.arange(s, n + 0.05, 0.05)
    clons = np.arange(w, e + 0.05, 0.05)
    CLA, CLO = np.meshgrid(clats, clons, indexing="ij")
    rm = real_model()
    if rm is None and settings.allow_live:
        # spec fallback: CAMS alone when no trained model exists
        def live_cams():
            from ..connectors import pm_data
            dd = pm_data.fetch_daily(list(zip(CLA.ravel().tolist(), CLO.ravel().tolist())), day, day, step=LIVE_SNAP)
            v = [dd.get(pm_data.snap(a, b, LIVE_SNAP), {}).get(day.isoformat(), {}).get("cams", np.nan)
                 for a, b in zip(CLA.ravel(), CLO.ravel())]
            return np.array(v, float)

        def demo_cams():
            return demo.demo_features(CLA.ravel(), CLO.ravel(), day)[0][:, 0]

        pm_pts = t.fetch("PM2.5 (CAMS, no trained model available)", live_cams, demo_cams)
        label = "CAMS PM2.5 (no trained model)"
        pm_pts = np.where(np.isnan(pm_pts), np.nanmean(pm_pts), pm_pts)
    else:
        (pm_pts, _, _), bundle = predict_points(CLA.ravel(), CLO.ravel(), day, t)
        label = "model estimate (DEMO)" if bundle["card"]["data_kind"] != "real" else "model estimate"
    from scipy.ndimage import map_coordinates

    pm_grid_c = pm_pts.reshape(CLA.shape)
    ri = (lats - s) / 0.05
    ci = (lons - w) / 0.05
    RI, CI = np.meshgrid(ri, ci, indexing="ij")
    pm_cells = map_coordinates(pm_grid_c, [RI, CI], order=1, mode="nearest")

    res = optimise(pop, pm_cells, lats, lons, [(m[0], m[1]) for m in mons], k=k, radius_km=radius_km)
    before, after = res.pop("covered_before"), res.pop("covered_after")

    # uncovered-area shading: aggregate 2x2 cells (~1 km) to keep the payload small
    ny, nx = pop.shape
    dy = abs(lats[1] - lats[0])
    dx = abs(lons[1] - lons[0])
    feats = []
    for i in range(0, ny - 1, 2):
        for j in range(0, nx - 1, 2):
            sl = (slice(i, i + 2), slice(j, j + 2))
            people = float(pop[sl].sum())
            if people < 50 or before[sl].all():
                continue
            la0, lo0 = lats[i:i + 2].mean(), lons[j:j + 2].mean()
            hy, hx = dy, dx
            ring = [[round(lo0 - hx, 4), round(la0 - hy, 4)], [round(lo0 + hx, 4), round(la0 - hy, 4)],
                    [round(lo0 + hx, 4), round(la0 + hy, 4)], [round(lo0 - hx, 4), round(la0 + hy, 4)],
                    [round(lo0 - hx, 4), round(la0 - hy, 4)]]
            feats.append({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring]},
                          "properties": {"pop": round(people), "pm25": round(float(pm_cells[sl].mean()), 1),
                                         "covered_after": bool(after[sl].mean() > 0.5)}})
    for st in res["sites"]:
        st.update(health_fields(st["mean_pm25"]))
        st["exposure_score"] = round(st["exposure_score"])
    return {
        "city": {"id": city.id, "name": city.name, "lat": city.lat, "lon": city.lon, "bbox": list(city.bbox)},
        "date": day.isoformat(), "k": k, "radius_km": radius_km, "pm25_source": label,
        "sites": res["sites"],
        "coverage_before_pct": res["coverage_before_pct"], "coverage_after_pct": res["coverage_after_pct"],
        "people_newly_covered": res["people_newly_covered"], "total_population": res["total_population"],
        "monitors": [{"lat": m[0], "lon": m[1], "name": m[2]} for m in mons],
        "uncovered": {"type": "FeatureCollection", "features": feats},
        "method": ("Greedy maximum coverage on a 500 m grid: each sensor maximises uncovered population x PM2.5 "
                   f"within {radius_km:g} km. Coverage radius is an assumption of representativeness, not a measured value."),
        "provenance": t.provenance().model_dump(mode="json"),
    }
