"""Satellite NO2 (Sentinel-5P TROPOMI) gridding, hotspot detection and power-plant context.

* Valid pixels (qa_value >= 0.75, the product's recommended "good" threshold) are binned to a regular 0.05 deg grid and
  averaged over all orbits in the window. TROPOMI pixels are ~5.5 x 3.5 km, i.e. about one grid cell, so binning
  pixel centres is a close stand-in for the polygon-area oversampling of the full "physics-based" method.
* Hotspots = cells that are (a) significant Getis-Ord Gi* hot spots (z > 1.96, same function as City Lens) and
  (b) local maxima within +-0.15 deg. Each is labelled with the nearest WRI power plant inside 15 km, if any.
A tropospheric column is not a surface concentration: it needs no conversion to ug/m3 here and none is claimed.
"""
from __future__ import annotations

import csv
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy import ndimage

from ..geo import haversine_km
from .city_lens import getis_ord_gi_star

RES_DEG = 0.05
QA_MIN = 0.75
PLANT_RADIUS_KM = 15.0
UNIT = "umol/m2"  # 1e-6 mol/m2
DATA = Path(__file__).resolve().parents[2] / "data"
MAX_CELLS = 1_300_000


def grid_shape(bbox, res: float = RES_DEG) -> tuple[int, int]:
    w, s, e, n = bbox
    return int(np.ceil((n - s) / res)), int(np.ceil((e - w) / res))


def bin_orbit(lat, lon, val, qa, bbox, res: float = RES_DEG, qa_min: float = QA_MIN):
    """Return (sum, count) grids (rows south->north) for one orbit's valid pixels inside bbox."""
    w, s, e, n = bbox
    rows, cols = grid_shape(bbox, res)
    lat, lon, val, qa = (np.asarray(a, float).ravel() for a in (lat, lon, val, qa))
    ok = np.isfinite(val) & np.isfinite(qa) & (qa >= qa_min) & (lat >= s) & (lat < n) & (lon >= w) & (lon < e)
    r = ((lat[ok] - s) / res).astype(int)
    c = ((lon[ok] - w) / res).astype(int)
    flat = np.clip(r, 0, rows - 1) * cols + np.clip(c, 0, cols - 1)
    tot = np.bincount(flat, weights=val[ok], minlength=rows * cols).reshape(rows, cols)
    cnt = np.bincount(flat, minlength=rows * cols).reshape(rows, cols).astype(float)
    return tot, cnt


def mean_field(total: np.ndarray, count: np.ndarray, min_count: int = 2) -> np.ndarray:
    with np.errstate(invalid="ignore", divide="ignore"):
        m = total / count
    return np.where(count >= min_count, m, np.nan)


@lru_cache(maxsize=1)
def load_plants() -> list[dict]:
    """WRI GPPD v1.3 India combustion plants (CC BY 4.0). Empty list when data/power_plants_india.csv is absent."""
    p = DATA / "power_plants_india.csv"
    if not p.exists():
        return []
    with p.open(encoding="utf-8", newline="") as f:
        return [{"name": r["name"], "fuel": r["fuel"], "capacity_mw": float(r["capacity_mw"] or 0),
                 "lat": float(r["lat"]), "lon": float(r["lon"])} for r in csv.DictReader(f)]


def nearest_plant(lat: float, lon: float, plants: list[dict], radius_km: float = PLANT_RADIUS_KM) -> dict | None:
    if not plants:
        return None
    d = haversine_km(lat, lon, np.array([p["lat"] for p in plants]), np.array([p["lon"] for p in plants]))
    i = int(np.argmin(d))
    if d[i] > radius_km:
        return None
    p = plants[i]
    return {"name": p["name"], "fuel": p["fuel"], "capacity_mw": p["capacity_mw"], "distance_km": round(float(d[i]), 1)}


def hotspots(field: np.ndarray, bbox, res: float = RES_DEG, plants: list[dict] | None = None, top: int = 12,
             z_min: float = 1.96, window: int = 7) -> list[dict]:
    """Gi* hot spots that are also local maxima, strongest first."""
    if not np.isfinite(field).any():
        return []
    gi = getis_ord_gi_star(field, radius=2)
    filled = np.where(np.isfinite(field), field, -np.inf)
    is_max = (filled == ndimage.maximum_filter(filled, size=window, mode="constant", cval=-np.inf)) & np.isfinite(field)
    floor = 1.5 * float(np.nanmedian(field))  # a hotspot must stand clearly above the regional background
    cand = np.argwhere(is_max & (gi > z_min) & (field > floor))
    w, s, _, _ = bbox
    out = []
    for r, c in sorted(cand.tolist(), key=lambda rc: -field[rc[0], rc[1]]):
        lat, lon = s + (r + 0.5) * res, w + (c + 0.5) * res
        # keep hotspots at least ~4 cells apart (flat plateaus yield several equal maxima)
        if any(abs(h["lat"] - lat) < 4 * res and abs(h["lon"] - lon) < 4 * res for h in out):
            continue
        out.append({"lat": round(lat, 3), "lon": round(lon, 3), "no2_umol_m2": round(float(field[r, c]), 1),
                    "gi_z": round(float(gi[r, c]), 1),
                    "plant": nearest_plant(lat, lon, plants or [])})
        if len(out) >= top:
            break
    return out


_RAMP = np.array([  # NO2 column colour ramp: transparent -> pale yellow -> orange -> red -> purple
    [0.00, 255, 255, 204, 0], [0.12, 255, 237, 160, 120], [0.35, 254, 178, 76, 190],
    [0.60, 240, 59, 32, 220], [0.85, 189, 0, 38, 235], [1.00, 77, 0, 75, 245]])


def colorize(field: np.ndarray, vmax: float) -> np.ndarray:
    """(rows, cols) umol/m2 -> RGBA uint8 with north at the top (rows are stored south->north)."""
    t = np.clip(np.nan_to_num(field, nan=0.0) / max(vmax, 1e-9), 0, 1)
    img = np.stack([np.interp(t, _RAMP[:, 0], _RAMP[:, k]) for k in range(1, 5)], axis=-1)
    img[~np.isfinite(field)] = 0
    return np.flipud(img).astype(np.uint8)


def summarize_field(field: np.ndarray) -> dict:
    v = field[np.isfinite(field)]
    if not v.size:
        return {"mean": None, "p95": None, "max": None, "coverage_pct": 0.0}
    return {"mean": round(float(v.mean()), 1), "p95": round(float(np.percentile(v, 95)), 1),
            "max": round(float(v.max()), 1), "coverage_pct": round(100 * v.size / field.size, 1)}
