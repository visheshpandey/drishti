"""Land Watch: bi-temporal change detection for illegal mining and forest loss.

Pipeline (all numpy/scipy):
 1. Cloud-masked median composites before/after (done by the connector or demo).
 2. Indices: NDVI, BSI, MNDWI, NBR for both dates and their differences.
 3. Change Vector Analysis on the 4 index differences, robust-standardised
    (median/MAD), thresholded with Otsu but never below z = 2.5.
 4. Rule-based labelling of changed pixels, in order of precedence:
      riverbed_mining - dry sandbar/bank next to the river becomes water-filled
                        pits (MNDWI jumps from <=0 to >0)
      deforestation   - closed canopy (NDVI_before > 0.7, or a forest mask) loses > 0.25 NDVI
      excavation      - bare soil rises (dBSI > 0.08) and NDVI_after < 0.2
      other_change    - anything else above the change threshold
 5. Morphological opening, connected components, minimum mapping unit.
 6. Each patch gets area, centroid, confidence, a convex-hull polygon, a lease
    check (is it inside a legally leased area?) and a priority.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import ndimage
from scipy.spatial import ConvexHull, QhullError

from ..geo import pixel_area_ha, point_in_any
from .indices import bsi, mndwi, nbr, ndvi, otsu_threshold

KINDS = ("riverbed_mining", "deforestation", "excavation", "other_change")
FOREST_NDVI = 0.7
KIND_COLORS = {
    "riverbed_mining": (37, 99, 235),
    "deforestation": (220, 38, 38),
    "excavation": (217, 119, 6),
    "other_change": (148, 163, 184),
}


@dataclass
class Scene:
    """Surface reflectance (0..1) bands on the same grid. NaN = masked (cloud/no data)."""

    blue: np.ndarray
    green: np.ndarray
    red: np.ndarray
    nir: np.ndarray
    swir1: np.ndarray
    swir2: np.ndarray


@dataclass
class Grid:
    bbox: tuple[float, float, float, float]  # w, s, e, n
    shape: tuple[int, int]  # rows, cols
    res_m: float

    def pixel_to_lonlat(self, rows, cols):
        w, s, e, n = self.bbox
        h, wd = self.shape
        lon = w + (np.asarray(cols) + 0.5) * (e - w) / wd
        lat = n - (np.asarray(rows) + 0.5) * (n - s) / h
        return lon, lat

    def corner_lonlat(self, rows, cols):
        w, s, e, n = self.bbox
        h, wd = self.shape
        return w + np.asarray(cols) * (e - w) / wd, n - np.asarray(rows) * (n - s) / h


def _robust_z(x: np.ndarray) -> np.ndarray:
    med = np.nanmedian(x)
    mad = np.nanmedian(np.abs(x - med)) * 1.4826
    return (x - med) / (mad if mad > 1e-6 else (np.nanstd(x) or 1.0))


def _indices(s: Scene) -> dict[str, np.ndarray]:
    return {
        "ndvi": ndvi(s.nir, s.red),
        "bsi": bsi(s.blue, s.red, s.nir, s.swir1),
        "mndwi": mndwi(s.green, s.swir1),
        "nbr": nbr(s.nir, s.swir2),
    }


def detect(before: Scene, after: Scene, grid: Grid, min_patch_ha: float = 0.3,
           leases: dict | None = None, forest_mask: np.ndarray | None = None) -> dict:
    """forest_mask: optional boolean tree-cover map (e.g. ESA WorldCover class 10). Without it,
    'forest' means NDVI_before > FOREST_NDVI, which separates closed canopy from peak-season crops
    reasonably well when before/after are the same season."""
    ib, ia = _indices(before), _indices(after)
    d = {k: ia[k] - ib[k] for k in ib}
    valid = np.all([np.isfinite(v) for v in (*ib.values(), *ia.values())], axis=0)

    # --- 3. change vector analysis
    z = np.stack([_robust_z(np.where(valid, d[k], np.nan)) for k in ("ndvi", "bsi", "mndwi", "nbr")])
    mag = np.sqrt(np.nansum(z ** 2, axis=0) / z.shape[0])
    mag = np.where(valid, mag, np.nan)
    thr = max(otsu_threshold(mag), 2.5)
    changed = valid & (mag > thr)

    # --- 4. labelling
    water_b = ib["mndwi"] > 0
    near_px = max(1, int(round(500 / grid.res_m)))
    near_water = ndimage.binary_dilation(np.nan_to_num(water_b).astype(bool), iterations=near_px)
    dry_bank = (ib["mndwi"] <= 0) & (ib["ndvi"] < 0.3)

    rb = changed & near_water & dry_bank & (ia["mndwi"] > 0) & (d["mndwi"] > 0.25)
    dense = ib["ndvi"] > FOREST_NDVI if forest_mask is None else (forest_mask & (ib["ndvi"] > 0.4))
    df = changed & ~rb & dense & (d["ndvi"] < -0.25)
    ex = changed & ~rb & ~df & (d["bsi"] > 0.08) & (ia["ndvi"] < 0.2) & (ia["mndwi"] <= 0)
    ot = changed & ~rb & ~df & ~ex
    masks = {"riverbed_mining": rb, "deforestation": df, "excavation": ex, "other_change": ot}

    # --- 5/6. patches
    px_ha = pixel_area_ha(grid.res_m)
    min_px = max(3, int(np.ceil(min_patch_ha / px_ha)))
    structure = np.ones((3, 3), bool)
    lease_feats = (leases or {}).get("features", []) if leases else []
    alerts, features = [], []
    label_img = np.zeros(grid.shape, np.uint8)

    for kind_i, kind in enumerate(KINDS, start=1):
        m = ndimage.binary_opening(masks[kind], structure=structure)
        m = ndimage.binary_closing(m, structure=structure)
        lab, n = ndimage.label(m, structure=structure)
        if n == 0:
            continue
        sizes = ndimage.sum(m, lab, index=np.arange(1, n + 1))
        for pid, size in enumerate(sizes, start=1):
            if size < min_px:
                continue
            rows, cols = np.nonzero(lab == pid)
            label_img[rows, cols] = kind_i
            lon, lat = grid.pixel_to_lonlat(rows, cols)
            clat, clon = float(lat.mean()), float(lon.mean())
            area = float(size * px_ha)
            conf = float(np.clip(np.nanmean(mag[rows, cols]) / (2 * thr), 0, 1))
            if kind != "other_change":
                conf = min(1.0, conf + 0.15)  # a physical rule fired, not just a statistical outlier
            hit = point_in_any(clat, clon, lease_feats) if lease_feats else None
            inside = None if not lease_feats else hit is not None
            priority = _priority(kind, area, conf, inside)
            aid = f"{kind[:3].upper()}-{len(alerts) + 1:03d}"
            evidence = {
                "ndvi_before": round(float(np.nanmean(ib["ndvi"][rows, cols])), 3),
                "ndvi_after": round(float(np.nanmean(ia["ndvi"][rows, cols])), 3),
                "d_ndvi": round(float(np.nanmean(d["ndvi"][rows, cols])), 3),
                "d_bsi": round(float(np.nanmean(d["bsi"][rows, cols])), 3),
                "d_mndwi": round(float(np.nanmean(d["mndwi"][rows, cols])), 3),
                "change_z": round(float(np.nanmean(mag[rows, cols])), 2),
            }
            alerts.append({
                "id": aid, "kind": kind, "area_ha": round(area, 2), "lat": round(clat, 5), "lon": round(clon, 5),
                "confidence": round(conf, 2), "priority": priority, "inside_lease": inside, "evidence": evidence,
            })
            features.append({
                "type": "Feature",
                "properties": {"id": aid, "kind": kind, "area_ha": round(area, 2), "priority": priority,
                               "confidence": round(conf, 2), "inside_lease": inside},
                "geometry": _hull(grid, rows, cols),
            })

    order = {"high": 0, "medium": 1, "low": 2}
    alerts.sort(key=lambda a: (order[a["priority"]], -a["area_ha"]))
    totals = {k: round(sum(a["area_ha"] for a in alerts if a["kind"] == k), 2) for k in KINDS}
    return {
        "alerts": alerts,
        "patches": {"type": "FeatureCollection", "features": features},
        "label_img": label_img,
        "summary": {
            "alerts": len(alerts),
            "high_priority": sum(a["priority"] == "high" for a in alerts),
            "area_ha_by_kind": totals,
            "valid_pixel_pct": round(100 * float(valid.mean()), 1),
            "change_threshold_z": round(thr, 2),
            "min_mapping_unit_ha": round(min_px * px_ha, 2),
            "resolution_m": grid.res_m,
        },
        "ndvi_before": ib["ndvi"],
        "ndvi_after": ia["ndvi"],
    }


def _priority(kind: str, area: float, conf: float, inside_lease: bool | None) -> str:
    if inside_lease:
        return "low"  # permitted activity; logged for lease-boundary audits
    if kind == "other_change":
        return "low" if conf < 0.7 else "medium"
    if area >= 1.0 and conf >= 0.5:
        return "high"
    return "medium"


def _hull(grid: Grid, rows: np.ndarray, cols: np.ndarray) -> dict:
    # pixel corners so even 1-pixel-wide patches get a real polygon
    r = np.concatenate([rows, rows, rows + 1, rows + 1])
    c = np.concatenate([cols, cols + 1, cols, cols + 1])
    lon, lat = grid.corner_lonlat(r, c)
    pts = np.unique(np.column_stack([lon, lat]).round(6), axis=0)
    try:
        hull = ConvexHull(pts)
        ring = pts[hull.vertices].tolist()
    except (QhullError, ValueError):
        w, s = pts.min(0)
        e, n = pts.max(0)
        ring = [[w, s], [e, s], [e, n], [w, n]]
    ring.append(ring[0])
    return {"type": "Polygon", "coordinates": [[[round(x, 6), round(y, 6)] for x, y in ring]]}


def rgb_image(scene: Scene, gain: float = 3.2) -> np.ndarray:
    """True-colour RGBA; masked (cloud / no-data) pixels are transparent so the basemap shows through."""
    rgb = np.stack([scene.red, scene.green, scene.blue], axis=-1)
    alpha = np.all(np.isfinite(rgb), axis=-1)
    rgb = np.clip((np.nan_to_num(rgb, nan=0.0) * gain) ** (1 / 1.4), 0, 1)
    out = np.zeros((*rgb.shape[:2], 4), np.uint8)
    out[..., :3] = (rgb * 255).astype(np.uint8)
    out[..., 3] = np.where(alpha, 255, 0)
    return out


def change_image(label_img: np.ndarray) -> np.ndarray:
    """RGBA overlay: transparent where unchanged, class colour where changed."""
    out = np.zeros((*label_img.shape, 4), np.uint8)
    for i, kind in enumerate(KINDS, start=1):
        m = label_img == i
        out[m, :3] = KIND_COLORS[kind]
        out[m, 3] = 200
    return out
