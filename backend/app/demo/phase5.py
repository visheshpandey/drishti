"""Synthetic inputs for Phase 5 (cool roofs and Sentinel-1), derived from the existing demo scenes so that
optical, radar and thermal demos describe the same place."""
from __future__ import annotations

import numpy as np

from ..engines.city_lens import HeatGrid
from ..engines.heat_vulnerability import minmax
from ..engines.indices import fvc_from_ndvi
from ..engines.land_watch import Scene, mndwi, ndvi  # noqa: F401  (re-exported names are fine)
from ..engines.sar_change import SarScene
from .synthetic import _seed


def demo_albedo(hg: HeatGrid, city_id: str, season: str) -> tuple[np.ndarray, np.ndarray]:
    """(albedo, built fraction) consistent with demo_heat: built-up where vegetation is sparse, and
    brighter roofs run a little cooler (so the fit has a physical signal to recover)."""
    rng = np.random.default_rng(_seed("albedo", city_id, season))
    ndvi_ = hg.ndvi
    water = ndvi_ < 0.02
    built = np.where(water, 0.0, np.clip((0.5 - ndvi_) / 0.45, 0, 1))
    ok = np.isfinite(hg.lst_c) & ~water
    x = fvc_from_ndvi(ndvi_)
    A = np.column_stack([np.ones(ok.sum()), x[ok]])
    beta = np.linalg.lstsq(A, hg.lst_c[ok], rcond=None)[0]
    resid = np.where(ok, hg.lst_c - (beta[0] + beta[1] * x), 0.0)
    z = resid / (resid[ok].std() or 1.0)
    albedo = 0.16 + 0.05 * built - 0.09 * z + rng.normal(0, 0.01, ndvi_.shape)
    albedo = np.where(water, 0.06, np.clip(albedo, 0.04, 0.6))
    return albedo, built


# backscatter (dB) per land class: (VV, VH); chosen from typical C-band values
_SAR_CLASS = {"water": (-22.0, -28.0), "sand": (-14.0, -21.0), "forest": (-7.0, -9.0),
              "crop": (-12.0, -19.0), "bare": (-12.0, -13.0)}


def _classify(sc: Scene) -> np.ndarray:
    nd = (sc.nir - sc.red) / (sc.nir + sc.red)
    mn = (sc.green - sc.swir1) / (sc.green + sc.swir1)
    cls = np.full(nd.shape, "bare", dtype="<U6")
    cls[(sc.swir1 > 0.3) & (nd < 0.2) & (sc.blue > 0.12)] = "sand"
    cls[nd > 0.7] = "forest"
    cls[(nd > 0.4) & (nd <= 0.7)] = "crop"
    cls[mn > 0.0] = "water"
    return cls


def demo_sar(before: Scene, after: Scene, seed_key: str) -> tuple[SarScene, SarScene]:
    """Radar scenes for the optical demo. Radar is cloud-blind, so pixels the optical scene masked as cloud
    take their class from the before scene."""
    cb = _classify(before)
    ca = _classify(after)
    cloud = ~np.isfinite(after.red)
    ca = np.where(cloud, cb, ca)

    def render(cls: np.ndarray, tag: str) -> SarScene:
        rng = np.random.default_rng(_seed("sar", seed_key, tag))
        vv = np.zeros(cls.shape)
        vh = np.zeros(cls.shape)
        for k, (a, b) in _SAR_CLASS.items():
            vv[cls == k], vh[cls == k] = a, b
        # median-of-composite speckle residual (~0.8 dB) plus rough texture on bare/excavated ground
        rough = np.where(cls == "bare", 2.2, 0.0)
        return SarScene(vv + rng.normal(0, 0.8, cls.shape) + rng.normal(0, 1, cls.shape) * rough,
                        vh + rng.normal(0, 0.8, cls.shape) + rng.normal(0, 1, cls.shape) * rough)

    return render(cb, "before"), render(ca, "after")
