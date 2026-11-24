"""Spectral indices and thresholding utilities (numpy only)."""
from __future__ import annotations

import numpy as np


def _nd(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        out = (a - b) / (a + b)
    return np.where(np.isfinite(out), out, np.nan)


def ndvi(nir, red):
    """Vegetation greenness (Rouse et al. 1974)."""
    return _nd(nir, red)


def mndwi(green, swir1):
    """Modified normalised difference water index (Xu 2006): water > 0."""
    return _nd(green, swir1)


def nbr(nir, swir2):
    """Normalised burn ratio; drops sharply on cleared or burnt land."""
    return _nd(nir, swir2)


def bsi(blue, red, nir, swir1):
    """Bare soil index (Rikimaru et al. 2002): bare soil / excavated ground > 0."""
    return _nd(swir1 + red, nir + blue)


def fvc_from_ndvi(ndvi_arr, ndvi_soil: float = 0.15, ndvi_veg: float = 0.75):
    """Fractional vegetation cover (Carlson & Ripley 1997): scaled NDVI squared."""
    s = np.clip((ndvi_arr - ndvi_soil) / (ndvi_veg - ndvi_soil), 0, 1)
    return s ** 2


def otsu_threshold(values: np.ndarray, bins: int = 256) -> float:
    """Otsu (1979) threshold on the finite values of an array."""
    v = values[np.isfinite(values)]
    if v.size == 0:
        return float("nan")
    hist, edges = np.histogram(v, bins=bins)
    centers = (edges[:-1] + edges[1:]) / 2
    w0 = np.cumsum(hist)
    w1 = w0[-1] - w0
    m0 = np.cumsum(hist * centers) / np.maximum(w0, 1)
    m1 = (np.sum(hist * centers) - np.cumsum(hist * centers)) / np.maximum(w1, 1)
    between = w0 * w1 * (m0 - m1) ** 2
    return float(centers[int(np.argmax(between))])
