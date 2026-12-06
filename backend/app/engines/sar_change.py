"""Sentinel-1 radar change detection for Land Watch (works through cloud).

Inputs: before/after median composites of Sentinel-1 RTC gamma0 (VV, VH) in dB, on a common grid.
 1. Log-ratio per band = after_dB - before_dB (a ratio in linear power is a difference in dB), smoothed with
    a 3x3 boxcar against speckle.
 2. Change magnitude = sqrt((dVV^2 + dVH^2)/2); threshold = Otsu on the magnitude, floored at MIN_CHANGE_DB.
 3. Rules on changed pixels (first match wins). All thresholds are documented in METHODOLOGY.md:
      riverbed_mining - new water pit: VV_after < -18 dB, dVV < -3 dB, VV_before >= -18 dB (was not open
                        water), within 500 m of before-scene water (VV_before < -18 dB)
      deforestation   - dense vegetation before (VH_before > -13 dB) and dVH < -3 dB
      excavation      - dVH > +2 dB, VV_after in [-16, -6] dB (rough, not water/smooth), and local VH texture
                        (5x5 std) in the top quartile of the scene
      other_change    - anything else above the threshold
 4. Same morphology / minimum mapping unit / lease check / priority as the optical pipeline.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import ndimage

from ..geo import pixel_area_ha, point_in_any
from .indices import otsu_threshold
from .land_watch import KINDS, Grid, _hull, _priority

WATER_DB = -18.0
MIN_CHANGE_DB = 2.0
PIT_DVV_DB = -3.0
EXC_DVH_DB = 2.0
FOREST_VH_DB = -13.0
DEFOR_DVH_DB = -3.0


@dataclass
class SarScene:
    vv_db: np.ndarray
    vh_db: np.ndarray


def to_db(linear: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        out = 10.0 * np.log10(linear)
    return np.where(np.isfinite(out), out, np.nan)


def detect_sar(before: SarScene, after: SarScene, grid: Grid, min_patch_ha: float = 0.3,
               leases: dict | None = None) -> dict:
    # 3x3 boxcar on the dB log-ratios suppresses residual speckle (NaN-safe: invalid pixels are excluded below)
    d_vv = ndimage.uniform_filter(np.nan_to_num(after.vv_db - before.vv_db), 3)
    d_vh = ndimage.uniform_filter(np.nan_to_num(after.vh_db - before.vh_db), 3)
    valid = np.all([np.isfinite(x) for x in (before.vv_db, before.vh_db, after.vv_db, after.vh_db)], axis=0)
    mag = np.where(valid, np.sqrt((np.nan_to_num(d_vv) ** 2 + np.nan_to_num(d_vh) ** 2) / 2), np.nan)
    thr = max(otsu_threshold(mag), MIN_CHANGE_DB)
    changed = valid & (mag > thr)

    water_b = before.vv_db < WATER_DB
    near_px = max(1, int(round(500 / grid.res_m)))
    near_water = ndimage.binary_dilation(np.nan_to_num(water_b).astype(bool), iterations=near_px)
    vh = np.nan_to_num(after.vh_db, nan=-30.0)
    mean = ndimage.uniform_filter(vh, 5)
    texture = np.sqrt(np.maximum(ndimage.uniform_filter(vh ** 2, 5) - mean ** 2, 0))
    tex_thr = float(np.nanpercentile(texture[valid], 75)) if valid.any() else 0.0

    rb = changed & near_water & ~water_b & (after.vv_db < WATER_DB) & (d_vv < PIT_DVV_DB)
    df = changed & ~rb & (before.vh_db > FOREST_VH_DB) & (d_vh < DEFOR_DVH_DB)
    ex = (changed & ~rb & ~df & (d_vh > EXC_DVH_DB) & (after.vv_db > -16) & (after.vv_db < -6)
          & (texture >= tex_thr))
    ot = changed & ~rb & ~df & ~ex
    masks = {"riverbed_mining": rb, "deforestation": df, "excavation": ex, "other_change": ot}

    px_ha = pixel_area_ha(grid.res_m)
    min_px = max(3, int(np.ceil(min_patch_ha / px_ha)))
    structure = np.ones((3, 3), bool)
    lease_feats = (leases or {}).get("features", []) if leases else []
    alerts, features = [], []
    label_img = np.zeros(grid.shape, np.uint8)
    for kind_i, kind in enumerate(KINDS, start=1):
        m = ndimage.binary_closing(ndimage.binary_opening(masks[kind], structure=structure), structure=structure)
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
                conf = min(1.0, conf + 0.15)
            inside = None if not lease_feats else point_in_any(clat, clon, lease_feats) is not None
            priority = _priority(kind, area, conf, inside)
            aid = f"R{kind[:2].upper()}-{len(alerts) + 1:03d}"
            alerts.append({
                "id": aid, "kind": kind, "area_ha": round(area, 2), "lat": round(clat, 5), "lon": round(clon, 5),
                "confidence": round(conf, 2), "priority": priority, "inside_lease": inside,
                "detected_by": "radar",
                "evidence": {
                    "vv_before_db": round(float(np.nanmean(before.vv_db[rows, cols])), 1),
                    "vv_after_db": round(float(np.nanmean(after.vv_db[rows, cols])), 1),
                    "d_vv_db": round(float(np.nanmean(d_vv[rows, cols])), 1),
                    "d_vh_db": round(float(np.nanmean(d_vh[rows, cols])), 1),
                    "change_db": round(float(np.nanmean(mag[rows, cols])), 2),
                },
            })
            features.append({"type": "Feature", "properties": {
                "id": aid, "kind": kind, "area_ha": round(area, 2), "priority": priority,
                "confidence": round(conf, 2), "inside_lease": inside, "detected_by": "radar"},
                "geometry": _hull(grid, rows, cols)})
    return {"alerts": alerts, "features": features, "label_img": label_img,
            "summary": {"threshold_db": round(thr, 2), "valid_pixel_pct": round(100 * float(valid.mean()), 1)}}


def _radius_m(area_ha: float) -> float:
    return float(np.sqrt(area_ha * 1e4 / np.pi))


def fuse(optical: list[dict], radar: list[dict]) -> tuple[list[dict], list[dict]]:
    """Mark alerts seen by both sensors. Returns (merged alerts, radar alerts that matched an optical one).

    Match = centroid distance < sum of equivalent radii + 30 m (one radar pixel or so of slack).
    Matched optical alerts become detected_by='both' with confidence boosted by 0.15 (capped at 1).
    Unmatched radar alerts are appended as 'radar'; unmatched optical stay 'optical'."""
    from ..geo import haversine_km

    used: set[str] = set()
    for o in optical:
        o["detected_by"] = "optical"
        for r in radar:
            if r["id"] in used:
                continue
            dist = float(haversine_km(o["lat"], o["lon"], r["lat"], r["lon"])) * 1000
            if dist < _radius_m(o["area_ha"]) + _radius_m(r["area_ha"]) + 30:
                o["detected_by"] = "both"
                o["confidence"] = round(min(1.0, o["confidence"] + 0.15), 2)
                o["evidence"] = {**o["evidence"], **{k: v for k, v in r["evidence"].items()}}
                used.add(r["id"])
                break
    extra = [r for r in radar if r["id"] not in used]
    return optical + extra, [r for r in radar if r["id"] in used]
