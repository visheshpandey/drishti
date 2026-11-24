"""Monitor-gap optimiser: where would k new PM2.5 sensors protect the most people from the worst air?

Grid in a local flat projection (km). A cell is "covered" if it lies within `radius_km` of a monitor.
Greedy maximum coverage: each step places a sensor on the cell that maximises
    sum over still-uncovered cells within radius of  population x PM2.5
(exposure-weighted population), then marks that disc covered. Greedy is within (1 - 1/e) ~ 63% of the optimum
for this submodular objective (Nemhauser, Wolsey & Fisher 1978).
"""
from __future__ import annotations

from typing import Sequence

import numpy as np
from scipy.signal import fftconvolve

KM_PER_DEG = 111.32


def grid_km(lats: np.ndarray, lons: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Cell-centre coordinates in km (x east, y north) relative to the grid's south-west corner, as 2-D arrays."""
    lat0 = float(np.mean(lats))
    y = (np.asarray(lats) - np.min(lats)) * KM_PER_DEG
    x = (np.asarray(lons) - np.min(lons)) * KM_PER_DEG * np.cos(np.radians(lat0))
    return np.meshgrid(x, y)


def _project(lat, lon, lats, lons):
    lat0 = float(np.mean(lats))
    return ((np.asarray(lon) - np.min(lons)) * KM_PER_DEG * np.cos(np.radians(lat0)),
            (np.asarray(lat) - np.min(lats)) * KM_PER_DEG)


def covered_mask(lats: np.ndarray, lons: np.ndarray, sites: Sequence[tuple[float, float]], radius_km: float) -> np.ndarray:
    X, Y = grid_km(lats, lons)
    m = np.zeros(X.shape, bool)
    for la, lo in sites:
        sx, sy = _project(la, lo, lats, lons)
        m |= (X - sx) ** 2 + (Y - sy) ** 2 <= radius_km ** 2
    return m


def _disc_kernel(dx_km: float, dy_km: float, radius_km: float) -> np.ndarray:
    ry, rx = int(np.ceil(radius_km / dy_km)), int(np.ceil(radius_km / dx_km))
    yy, xx = np.mgrid[-ry:ry + 1, -rx:rx + 1]
    return (((xx * dx_km) ** 2 + (yy * dy_km) ** 2) <= radius_km ** 2).astype(float)


def optimise(pop: np.ndarray, pm: np.ndarray, lats: np.ndarray, lons: np.ndarray,
             monitors: Sequence[tuple[float, float]], k: int = 5, radius_km: float = 2.0) -> dict:
    """pop, pm: (ny, nx) arrays with row i at lats[i], column j at lons[j]. Returns proposed sites and coverage stats.

    Rows may run north->south or south->north; both work.
    """
    pop = np.nan_to_num(np.asarray(pop, float), nan=0.0).clip(min=0)
    pm = np.asarray(pm, float)
    lats, lons = np.asarray(lats, float), np.asarray(lons, float)
    dy = abs(float(np.mean(np.diff(lats)))) * KM_PER_DEG
    dx = abs(float(np.mean(np.diff(lons)))) * KM_PER_DEG * np.cos(np.radians(lats.mean()))
    kernel = _disc_kernel(dx, dy, radius_km)  # symmetric, so correlation == convolution
    total_pop = float(pop.sum()) or 1e-12
    covered = covered_mask(lats, lons, monitors, radius_km)
    before = covered.copy()
    before_pct = 100.0 * float(pop[covered].sum()) / total_pop
    weight = pop * pm
    sites = []
    for rank in range(1, int(k) + 1):
        free = np.where(covered, 0.0, weight)
        if free.sum() <= 0:
            break
        gain = np.maximum(fftconvolve(free, kernel, mode="same"), 0.0)
        iy, ix = np.unravel_index(int(np.argmax(gain)), gain.shape)
        disc = np.zeros(pop.shape, bool)
        y0, x0 = iy - kernel.shape[0] // 2, ix - kernel.shape[1] // 2
        y1, x1 = y0 + kernel.shape[0], x0 + kernel.shape[1]
        ky0, kx0 = max(0, -y0), max(0, -x0)
        sy0, sx0 = max(0, y0), max(0, x0)
        sy1, sx1 = min(pop.shape[0], y1), min(pop.shape[1], x1)
        disc[sy0:sy1, sx0:sx1] = kernel[ky0:ky0 + (sy1 - sy0), kx0:kx0 + (sx1 - sx0)] > 0
        new = disc & ~covered
        people = float(pop[new].sum())
        sites.append({
            "rank": rank, "lat": float(lats[iy]), "lon": float(lons[ix]),
            "people_newly_covered": round(people),
            "mean_pm25": round(float(np.average(pm[new], weights=pop[new])) if people > 0 else float(pm[iy, ix]), 1),
            "exposure_score": float(weight[new].sum()),
        })
        covered |= disc
    after_pct = 100.0 * float(pop[covered].sum()) / total_pop
    return {"sites": sites, "coverage_before_pct": round(before_pct, 1), "coverage_after_pct": round(after_pct, 1),
            "total_population": round(total_pop), "people_newly_covered": sum(s["people_newly_covered"] for s in sites),
            "covered_before": before, "covered_after": covered}
