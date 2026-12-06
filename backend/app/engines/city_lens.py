"""City Lens: urban heat hotspots and a tree-planting cooling simulator.

 1. Inputs: land surface temperature (LST, deg C) and NDVI on the same grid
    (Landsat 8/9 Collection 2 Level-2, 30 m; resampled to ~100 m).
 2. Canopy proxy: fractional vegetation cover FVC = scaled NDVI^2
    (Carlson & Ripley 1997). Water pixels (very low NDVI, very low LST) are
    excluded from the fit.
 3. A city-specific cooling coefficient b (deg C of LST per unit FVC) is fitted
    by robust (Huber-IRLS) regression LST = a + b * FVC + c * NDBI-proxy. Using
    the city's own data rather than a literature constant matters: canopy
    cooling varies a lot between cities and land-use types.
 4. Pixels are aggregated to planning cells (default 500 m) and hotspots are
    found with Getis-Ord Gi* (z > 1.96 = statistically significant hot spot).
 5. Simulation: adding X percentage points of canopy to the selected cells
    lowers their LST by b * X/100, capped at the cell's gap to the coolest
    10% of cells (you cannot cool below a park). Results are also reported as
    an approximate air-temperature change, using the literature finding that
    surface-temperature cooling is roughly 2-3x the air-temperature cooling.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .indices import fvc_from_ndvi

LST_TO_AIR_RATIO = 0.4  # ~ air-temperature cooling per degree of LST cooling (see METHODOLOGY.md)
CROWN_M2_PER_TREE = 30.0  # mature street tree crown area assumption (configurable in UI copy)


@dataclass
class HeatGrid:
    bbox: tuple[float, float, float, float]
    lst_c: np.ndarray
    ndvi: np.ndarray
    res_m: float
    albedo: np.ndarray | None = None  # broadband shortwave albedo (Liang 2001), same grid; optional
    built: np.ndarray | None = None  # roof/built-up fraction 0..1 (WorldCover class 50 or NDBI proxy)


def huber_irls(X: np.ndarray, y: np.ndarray, k: float = 1.345, iters: int = 30) -> np.ndarray:
    beta = np.linalg.lstsq(X, y, rcond=None)[0]
    for _ in range(iters):
        r = y - X @ beta
        s = np.median(np.abs(r)) / 0.6745 or 1.0
        u = np.abs(r / s)
        w = np.where(u <= k, 1.0, k / u)
        Xw = X * w[:, None]
        new = np.linalg.solve(X.T @ Xw + 1e-9 * np.eye(X.shape[1]), Xw.T @ y)
        if np.allclose(new, beta, atol=1e-6):
            break
        beta = new
    return beta


def fit_cooling(hg: HeatGrid, sample: int = 60000, seed: int = 0) -> dict:
    fvc = fvc_from_ndvi(hg.ndvi)
    ok = np.isfinite(hg.lst_c) & np.isfinite(hg.ndvi) & (hg.ndvi > 0.02)  # drop water
    y = hg.lst_c[ok]
    x = fvc[ok]
    if y.size > sample:
        idx = np.random.default_rng(seed).choice(y.size, sample, replace=False)
        y, x = y[idx], x[idx]
    X = np.column_stack([np.ones_like(x), x])
    a, b = huber_irls(X, y)
    pred = a + b * x
    r2 = 1 - ((y - pred) ** 2).sum() / max(((y - y.mean()) ** 2).sum(), 1e-9)
    return {
        "intercept_c": round(float(a), 2),
        "cooling_c_per_unit_fvc": round(float(b), 3),
        "cooling_c_per_10pct_canopy": round(float(b) / 10, 3),
        "r2": round(float(r2), 3),
        "n_pixels": int(y.size),
        "method": "Huber-IRLS LST ~ FVC (Carlson & Ripley FVC from NDVI)",
    }


def aggregate(hg: HeatGrid, cell_m: int) -> dict:
    f = max(1, int(round(cell_m / hg.res_m)))
    H, W = hg.lst_c.shape
    rows, cols = H // f, W // f
    lst = hg.lst_c[: rows * f, : cols * f].reshape(rows, f, cols, f)
    fvc = fvc_from_ndvi(hg.ndvi)[: rows * f, : cols * f].reshape(rows, f, cols, f)
    with np.errstate(invalid="ignore"):
        lst_m = np.nanmean(lst, axis=(1, 3))
        fvc_m = np.nanmean(fvc, axis=(1, 3))
    out = {"lst": lst_m, "fvc": fvc_m, "factor": f, "rows": rows, "cols": cols}
    for key, arr in (("albedo", hg.albedo), ("built", hg.built)):
        if arr is not None:
            with np.errstate(invalid="ignore"):
                out[key] = np.nanmean(arr[: rows * f, : cols * f].reshape(rows, f, cols, f), axis=(1, 3))
    return out


def getis_ord_gi_star(values: np.ndarray, radius: int = 1) -> np.ndarray:
    """Gi* z-scores on a raster with a (2r+1)^2 binary neighbourhood (incl. self)."""
    from scipy import ndimage

    v = np.where(np.isfinite(values), values, np.nan)
    ok = np.isfinite(v)
    n = ok.sum()
    xbar = np.nanmean(v)
    s = np.sqrt(np.nanmean(v ** 2) - xbar ** 2) or 1.0
    k = np.ones((2 * radius + 1, 2 * radius + 1))
    filled = np.where(ok, v, 0.0)
    sum_w_x = ndimage.convolve(filled, k, mode="constant")
    w_sum = ndimage.convolve(ok.astype(float), k, mode="constant")
    num = sum_w_x - xbar * w_sum
    den = s * np.sqrt(np.maximum((n * w_sum - w_sum ** 2) / max(n - 1, 1), 1e-12))
    z = num / den
    return np.where(ok, z, np.nan)


def cells_geojson(hg: HeatGrid, agg: dict, gi: np.ndarray, delta: np.ndarray | None = None) -> dict:
    w, s, e, n = hg.bbox
    H, W = hg.lst_c.shape
    f = agg["factor"]
    dlon = (e - w) / W * f
    dlat = (n - s) / H * f
    feats = []
    for r in range(agg["rows"]):
        for c in range(agg["cols"]):
            lst = agg["lst"][r, c]
            if not np.isfinite(lst):
                continue
            x0, y1 = w + c * dlon, n - r * dlat
            x1, y0 = x0 + dlon, y1 - dlat
            props = {
                "id": f"r{r}c{c}",
                "lst_c": round(float(lst), 2),
                "canopy_pct": round(100 * float(np.nan_to_num(agg["fvc"][r, c])), 1),
                "gi_z": round(float(np.nan_to_num(gi[r, c])), 2),
                "hotspot": bool(gi[r, c] > 1.96),
                "coldspot": bool(gi[r, c] < -1.96),
            }
            if delta is not None:
                props["delta_c"] = round(float(delta[r, c]), 2)
                props["lst_after_c"] = round(float(lst + delta[r, c]), 2)
            feats.append({
                "type": "Feature",
                "properties": props,
                "geometry": {"type": "Polygon", "coordinates": [[[round(x0, 5), round(y0, 5)], [round(x1, 5), round(y0, 5)],
                                                                  [round(x1, 5), round(y1, 5)], [round(x0, 5), round(y1, 5)],
                                                                  [round(x0, 5), round(y0, 5)]]]},
            })
    return {"type": "FeatureCollection", "features": feats}


def simulate(agg: dict, model: dict, canopy_add_pct: float, target: str, top_n: int,
             cell_ids: list[str], cell_m: int, cool_roof_pct: float = 0.0, roof_model: dict | None = None,
             vulnerability: np.ndarray | None = None) -> tuple[np.ndarray, dict]:
    lst, fvc = agg["lst"], agg["fvc"]
    b = model["cooling_c_per_unit_fvc"]
    finite = np.isfinite(lst)
    sel = np.zeros_like(finite)
    if target == "all":
        sel = finite.copy()
    elif target == "selected":
        for cid in cell_ids:
            try:
                r, c = cid[1:].split("c")
                sel[int(r), int(c)] = True
            except (ValueError, IndexError):
                continue
        sel &= finite
    elif target == "vulnerable" and vulnerability is not None:
        flat = np.where(finite & np.isfinite(vulnerability), vulnerability, -np.inf).ravel()
        idx = np.argsort(flat)[::-1][:top_n]
        sel.ravel()[idx] = True
        sel &= finite
    else:
        flat = np.where(finite, lst, -np.inf).ravel()
        idx = np.argsort(flat)[::-1][:top_n]
        sel.ravel()[idx] = True
        sel &= finite

    add = np.where(sel, np.minimum(canopy_add_pct / 100.0, 1.0 - np.nan_to_num(fvc)), 0.0)
    floor = np.nanpercentile(lst[finite], 10)
    d_trees = np.where(sel, b * add, 0.0)  # b < 0 => cooling
    d_roofs = np.zeros_like(d_trees)
    painted = np.zeros_like(d_trees)
    roofs_on = (cool_roof_pct > 0 and roof_model is not None and roof_model.get("usable")
                and "albedo" in agg and "built" in agg)
    if roofs_on:
        from .heat_vulnerability import cool_roof_delta

        d_roofs, painted = cool_roof_delta(agg["albedo"], agg["built"],
                                           roof_model["cooling_c_per_unit_albedo"], cool_roof_pct, sel)
    delta = np.where(sel, np.maximum(d_trees + d_roofs, floor - lst), 0.0)
    delta = np.where(finite, delta, 0.0)

    cell_area_m2 = cell_m * cell_m
    canopy_m2 = float((add * cell_area_m2).sum())
    n_sel = int(sel.sum())
    mean_cool_sel = float(-delta[sel].mean()) if n_sel else 0.0
    city_mean_before = float(np.nanmean(lst))
    city_mean_after = float(np.nanmean(lst + delta))
    return delta, {
        "cells_treated": n_sel,
        "canopy_added_ha": round(canopy_m2 / 10_000, 1),
        "trees_needed_est": int(round(canopy_m2 / CROWN_M2_PER_TREE)),
        "mean_lst_cooling_treated_c": round(mean_cool_sel, 2),
        "max_lst_cooling_c": round(float(-delta.min()) if n_sel else 0.0, 2),
        "approx_air_cooling_treated_c": round(mean_cool_sel * LST_TO_AIR_RATIO, 2),
        "treated_mean_lst_before_c": round(float(lst[sel].mean()), 2) if n_sel else None,
        "treated_mean_lst_after_c": round(float((lst + delta)[sel].mean()), 2) if n_sel else None,
        "city_mean_lst_before_c": round(city_mean_before, 2),
        "city_mean_lst_after_c": round(city_mean_after, 2),
        # fixed absolute threshold (today's 90th percentile) so before/after are comparable
        "extreme_heat_threshold_c": round(float(np.nanpercentile(lst[finite], 90)), 2),
        "extreme_heat_cells_before": int((lst[finite] > np.nanpercentile(lst[finite], 90)).sum()),
        "extreme_heat_cells_after": int(((lst + delta)[finite] > np.nanpercentile(lst[finite], 90)).sum()),
        "components": {
            "trees_mean_c": round(float(d_trees[sel].mean()), 2) if n_sel else 0.0,
            "roofs_mean_c": round(float(d_roofs[sel].mean()), 2) if n_sel else 0.0,
            "combined_mean_c": round(float(delta[sel].mean()), 2) if n_sel else 0.0,  # after the cooling floor
            "roofs_available": bool(roofs_on or (roof_model or {}).get("usable", False)),
            "roof_area_painted_ha": round(float((painted * cell_area_m2).sum()) / 10_000, 1),
        },
        "assumptions": {
            "crown_m2_per_tree": CROWN_M2_PER_TREE,
            "lst_to_air_ratio": LST_TO_AIR_RATIO,
            "cooling_floor_c": round(float(floor), 2),
        },
    }
