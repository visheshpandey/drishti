"""Land Watch orchestration: Sentinel-2 composites -> change detection -> alerts + overlays."""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
from fastapi import HTTPException

from ..connectors import stac
from ..demo import synthetic
from ..engines import land_watch as lw
from ..engines import mining_value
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
    w, s, e, n = aoi.bbox
    images = {
        "before_rgb": data_url(downsample(lw.rgb_image(before_s))),
        "after_rgb": data_url(downsample(lw.rgb_image(after_s))),
        "change": data_url(downsample(lw.change_image(out["label_img"]))),
    }
    summary = dict(out["summary"])
    summary["scenes"] = scene_ids
    summary.update(mining_value.apply(out["alerts"], aoi.state, req.depth_m, req.bulk_density))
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
