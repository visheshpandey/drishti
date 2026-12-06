"""Land Watch orchestration: Sentinel-2 composites -> change detection -> alerts + overlays."""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
from fastapi import HTTPException

from ..connectors import stac
from ..demo import phase5, synthetic
from ..engines import land_watch as lw
from ..engines import mining_value, sar_change
from ..geo import haversine_km
from ..imaging import data_url, downsample
from ..models import LandWatchRequest
from ..regions import AOIS
from .common import Tracker


def _live_scenes(aoi, before: date, after: date):
    b, ids_b = stac.sentinel2_composite(aoi.bbox, before)
    a, ids_a = stac.sentinel2_composite(aoi.bbox, after)
    h, w = b["red"].shape
    if a["red"].shape != (h, w):
        raise RuntimeError("before/after grids differ")
    res_m = float(haversine_km(aoi.bbox[1], aoi.bbox[0], aoi.bbox[1], aoi.bbox[2])) * 1000 / w
    return lw.Scene(**b), lw.Scene(**a), lw.Grid(aoi.bbox, (h, w), res_m), None, ids_b + ids_a


def _live_sar(aoi, before: date, after: date, grid):
    b, ids_b = stac.sentinel1_composite(aoi.bbox, before)
    a, ids_a = stac.sentinel1_composite(aoi.bbox, after)
    if b["vv_db"].shape != grid.shape or a["vv_db"].shape != grid.shape:
        raise RuntimeError("SAR grid differs from optical grid")
    return sar_change.SarScene(**b), sar_change.SarScene(**a), ids_b + ids_a


def run(req: LandWatchRequest) -> dict:
    aoi = AOIS.get(req.aoi)
    if not aoi:
        raise HTTPException(404, f"unknown AOI '{req.aoi}'. Options: {', '.join(AOIS)}")
    after = req.after or (date.today() - timedelta(days=15))
    before = req.before or (after - timedelta(days=365))  # same season last year: avoids crop-cycle false alarms
    if before >= after:
        raise HTTPException(422, "'before' must be earlier than 'after'")

    tr = Tracker()

    def demo():
        b, a, g, lease = synthetic.demo_land(aoi)
        return b, a, g, lease, []

    before_s, after_s, grid, demo_lease, scene_ids = tr.fetch(
        "Sentinel-2 L2A (Planetary Computer)", lambda: _live_scenes(aoi, before, after), demo,
        detail="cloud-masked median composites, 10 m")
    leases = req.leases or demo_lease
    if leases is demo_lease and demo_lease:
        tr.notes.append("Lease boundaries are a synthetic example; upload real lease GeoJSON for audits.")

    out = lw.detect(before_s, after_s, grid, req.min_patch_ha, leases)
    optical_valid = out["summary"]["valid_pixel_pct"]
    for a_ in out["alerts"]:
        a_["detected_by"] = "optical"
    for f_ in out["patches"]["features"]:
        f_["properties"]["detected_by"] = "optical"
    use_radar = req.sensor in ("radar", "fusion") or (req.sensor == "auto" and optical_valid < 60)
    radar_summary, sensor_used = None, "optical"
    change_label = out["label_img"]
    if req.sensor == "optical":
        use_radar = False
    if use_radar:
        sb, sa, sar_ids = tr.fetch(
            "Sentinel-1 RTC (Planetary Computer)", lambda: _live_sar(aoi, before, after, grid),
            lambda: (*phase5.demo_sar(before_s, after_s, aoi.id), []),
            detail="median gamma0 VV/VH composites, dB")
        sar = sar_change.detect_sar(sb, sa, grid, req.min_patch_ha, leases)
        radar_summary = {**sar["summary"], "scenes": sar_ids}
        if req.sensor == "radar" or (req.sensor == "auto" and optical_valid < 60 and not out["alerts"]):
            sensor_used = "radar"
            out["alerts"], out["patches"]["features"], change_label = sar["alerts"], sar["features"], sar["label_img"]
        else:
            sensor_used = "optical+radar"
            merged, matched = sar_change.fuse(out["alerts"], sar["alerts"])
            ids_matched = {r["id"] for r in matched}
            for o in out["alerts"]:
                for f_ in out["patches"]["features"]:
                    if f_["properties"]["id"] == o["id"]:
                        f_["properties"]["detected_by"] = o["detected_by"]
                        f_["properties"]["confidence"] = o["confidence"]
            out["patches"]["features"] += [f_ for f_ in sar["features"] if f_["properties"]["id"] not in ids_matched]
            out["alerts"] = merged
            change_label = np.where(out["label_img"] > 0, out["label_img"], sar["label_img"])
        if optical_valid < 60:
            tr.notes.append(f"Only {optical_valid}% of optical pixels are valid (cloud); radar fused in.")
        order = {"high": 0, "medium": 1, "low": 2}
        out["alerts"].sort(key=lambda a_: (order[a_["priority"]], -a_["area_ha"]))
    w, s, e, n = aoi.bbox
    images = {
        "before_rgb": data_url(downsample(lw.rgb_image(before_s))),
        "after_rgb": data_url(downsample(lw.rgb_image(after_s))),
        "change": data_url(downsample(lw.change_image(change_label))),
    }
    summary = dict(out["summary"])
    summary["scenes"] = scene_ids
    summary.update(mining_value.apply(out["alerts"], aoi.state, req.depth_m, req.bulk_density))
    summary["sensor_used"] = sensor_used
    summary["optical_valid_pixel_pct"] = optical_valid
    summary["radar"] = radar_summary
    summary["detected_by_counts"] = {k: sum(a_["detected_by"] == k for a_ in out["alerts"]) for k in ("optical", "radar", "both")}
    summary["alerts"] = len(out["alerts"])
    summary["high_priority"] = sum(a_["priority"] == "high" for a_ in out["alerts"])
    summary["area_ha_by_kind"] = {k: round(sum(a_["area_ha"] for a_ in out["alerts"] if a_["kind"] == k), 2) for k in lw.KINDS}
    summary["leases_checked"] = bool(leases)
    summary["mean_ndvi_before"] = round(float(np.nanmean(out["ndvi_before"])), 3)
    summary["mean_ndvi_after"] = round(float(np.nanmean(out["ndvi_after"])), 3)
    return {
        "aoi": {"id": aoi.id, "name": aoi.name, "kind": aoi.kind, "bbox": aoi.bbox, "note": aoi.note,
                "leases": leases},
        "before": before,
        "after": after,
        "alerts": out["alerts"],
        "patches": out["patches"],
        "images": images,
        "bounds": [[w, s], [e, n]],
        "summary": summary,
        "provenance": tr.provenance(),
    }
