"""48-hour smoke forecast: a puff model driven by forecast winds.

Idea: today's detected fires are the sources. Each source (fires grouped into 0.25 deg cells, strength =
sum of FRP in MW) is assumed to KEEP BURNING for the next 24 h with a diurnal emission shape (persistence
assumption, stated in every response). Every hour a source releases one puff; the puff is advected
downwind with the forecast wind field (Heun RK2, the same scheme as engines/trajectory.py) and loses
mass as it ages. A city's smoke index at hour t is the sum over puffs of

    mass * exp(-age / TAU_H) * exp(-d^2 / (2 sigma(age)^2)) * dilution(BLH)

with sigma(age) = 8 km + 1.5 km/h * age and TAU_H = 48 h, i.e. exactly the constants Air Trace uses, so
the index is in the same MW-equivalent units as Air Trace's Fire Influence Index (FII). Dilution =
1000 m / BLH (or mean-BLH / BLH when `normalise_blh`, used by the service) with BLH clipped to 200-3000 m (a shallow boundary layer concentrates smoke).

This is a transparent screening model, not a dispersion model: no plume rise, chemistry, or deposition
beyond the e-folding decay. See docs/METHODOLOGY.md.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..geo import haversine_km
from . import air_trace as _at
from .trajectory import WindField, advect_many

# Same plume constants as Air Trace; read defensively in case that module is being reworked.
SIGMA0_KM = float(getattr(_at, "SIGMA0_KM", 8.0))
SIGMA_GROWTH_KM_H = float(getattr(_at, "SIGMA_GROWTH_KM_H", 1.5))
TAU_H = float(getattr(_at, "TAU_H", 48.0))

CELL_DEG = 0.25
MAX_SOURCES = 250
RELEASE_HOURS = 24
BLH_MIN_M, BLH_MAX_M, BLH_REF_M = 200.0, 3000.0, 1000.0
IST_OFFSET_H = 5.5
# risk bands: smoke index relative to the city's 7-day max FII
RISK_MODERATE, RISK_HIGH = 0.25, 0.60


def diurnal_weights() -> np.ndarray:
    """Normalised (sum = 1) emission weight for each IST hour 0..23.

    Open crop-residue burning peaks in the afternoon (satellite and ground studies of Punjab/Haryana put
    most activity between ~12:00 and ~17:00 local). Model: Gaussian centred on 14:30 IST, sigma 2.5 h,
    plus a 10% overnight floor. Peak hours are 13:00-16:00 IST. Assumption, not a measurement.
    """
    h = np.arange(24) + 0.5
    d = np.minimum(np.abs(h - 14.5), 24 - np.abs(h - 14.5))
    w = 0.10 + np.exp(-0.5 * (d / 2.5) ** 2)
    return w / w.sum()


@dataclass
class Sources:
    lat: np.ndarray
    lon: np.ndarray
    strength: np.ndarray  # summed FRP, MW

    def __len__(self) -> int:
        return len(self.lat)


def group_sources(fires: list[tuple[float, float, float]], cell_deg: float = CELL_DEG,
                  max_sources: int = MAX_SOURCES) -> Sources:
    """Group (lat, lon, frp) fires into cells; strength = sum FRP, position = FRP-weighted centroid."""
    if not fires:
        z = np.zeros(0)
        return Sources(z, z, z)
    a = np.asarray(fires, float)
    frp = np.maximum(a[:, 2], 0.1)
    key = np.floor(a[:, 0] / cell_deg).astype(np.int64) * 100000 + np.floor(a[:, 1] / cell_deg).astype(np.int64)
    uniq, inv = np.unique(key, return_inverse=True)
    strength = np.bincount(inv, weights=frp)
    lat = np.bincount(inv, weights=frp * a[:, 0]) / strength
    lon = np.bincount(inv, weights=frp * a[:, 1]) / strength
    order = np.argsort(-strength)[:max_sources]
    return Sources(lat[order], lon[order], strength[order])


@dataclass
class CityPoint:
    id: str
    lat: float
    lon: float


def risk_band(index: float, ref: float | None) -> str:
    """low < 25% of the city's 7-day max FII, moderate 25-60%, high > 60%. 'unrated' without a reference."""
    if ref is None or not np.isfinite(ref) or ref <= 0:
        return "unrated"
    r = index / ref
    return "high" if r > RISK_HIGH else "moderate" if r >= RISK_MODERATE else "low"


def blh_series(wind: WindField, blh: np.ndarray | None, lat: float, lon: float, t_grid_h: np.ndarray) -> np.ndarray:
    """Boundary-layer height (m) at the nearest grid point, interpolated to the output hours, clipped."""
    if blh is None:
        return np.full(len(t_grid_h), BLH_REF_M)
    iy = int(np.argmin(np.abs(wind.lats - lat)))
    ix = int(np.argmin(np.abs(wind.lons - lon)))
    s = np.interp(t_grid_h, wind.times_h, np.asarray(blh)[:, iy, ix])
    return np.clip(s, BLH_MIN_M, BLH_MAX_M)


def simulate(
    wind: WindField,
    sources: Sources,
    cities: list[CityPoint],
    t0_h: float,
    hours_ahead: int = 48,
    blh: np.ndarray | None = None,
    release_hours: int = RELEASE_HOURS,
    thin_cells: int = 220,
    normalise_blh: bool = False,
) -> dict:
    """Run the puff model. `t0_h` is the forecast start (hours, same epoch as wind.times_h).

    Returns {"t_h": (H+1,), "index": {city_id: (H+1,) array}, "puffs_by_hour": [...], "n_puffs": int}.
    """
    t_grid = t0_h + np.arange(hours_ahead + 1, dtype=float)
    out_index = {c.id: np.zeros(len(t_grid)) for c in cities}
    if len(sources) == 0:
        return {"t_h": t_grid, "index": out_index, "puffs_by_hour": [[] for _ in t_grid], "n_puffs": 0}

    wts = diurnal_weights()
    n_rel = min(release_hours, hours_ahead + 1)
    rel_k = np.arange(n_rel)
    local_hr = (((t0_h + rel_k) % 24) + IST_OFFSET_H) % 24
    rel_w = wts[np.floor(local_hr).astype(int) % 24]  # (R,)

    S = len(sources)
    p_lat0 = np.repeat(sources.lat, n_rel)
    p_lon0 = np.repeat(sources.lon, n_rel)
    p_rel = np.tile(t0_h + rel_k, S)
    mass = np.repeat(sources.strength, n_rel) * np.tile(rel_w, S)  # (P,)

    lat, lon = advect_many(wind, p_lat0, p_lon0, p_rel, t_grid)  # (P, H+1)
    age = t_grid[None, :] - p_rel[:, None]
    alive = np.isfinite(lat) & (age >= 0)
    age_c = np.where(alive, age, 0.0)
    decay = np.where(alive, np.exp(-age_c / TAU_H), 0.0)
    sigma = SIGMA0_KM + SIGMA_GROWTH_KM_H * age_c  # (P, H+1)
    w_eff = mass[:, None] * decay  # (P, H+1)

    for c in cities:
        d = haversine_km(c.lat, c.lon, np.where(alive, lat, c.lat), np.where(alive, lon, c.lon))
        kernel = np.exp(-(d ** 2) / (2 * sigma ** 2))
        raw = (w_eff * kernel).sum(axis=0)  # (H+1,)
        b = blh_series(wind, blh, c.lat, c.lon, t_grid)
        # normalise_blh: divide by the city's mean forecast BLH instead of 1000 m so the factor averages ~1 over
        # the window and the index stays comparable with Air Trace's FII (which has no mixing-height term).
        dil = (float(b.mean()) if normalise_blh else BLH_REF_M) / b
        out_index[c.id] = raw * dil

    if thin_cells <= 0:
        return {"t_h": t_grid, "index": out_index, "puffs_by_hour": [], "n_puffs": int(alive.any(axis=1).sum())}

    # thinned puff cloud per hour: aggregate onto a 0.1 deg grid, keep the heaviest cells
    puffs_by_hour: list[list[list[float]]] = []
    vmax = float(w_eff.max()) or 1.0
    for j in range(len(t_grid)):
        m = alive[:, j]
        if not m.any():
            puffs_by_hour.append([])
            continue
        la, lo, w, sg = lat[m, j], lon[m, j], w_eff[m, j], sigma[m, j]
        key = np.round(la / 0.1).astype(np.int64) * 100000 + np.round(lo / 0.1).astype(np.int64)
        uniq, inv = np.unique(key, return_inverse=True)
        wsum = np.bincount(inv, weights=w)
        keep = np.argsort(-wsum)[:thin_cells]
        cla = np.bincount(inv, weights=w * la)[keep] / wsum[keep]
        clo = np.bincount(inv, weights=w * lo)[keep] / wsum[keep]
        csg = np.bincount(inv, weights=w * sg)[keep] / wsum[keep]
        puffs_by_hour.append([[round(float(a), 3), round(float(b), 3), round(float(x) / vmax, 4), round(float(s), 1)]
                              for a, b, x, s in zip(cla, clo, wsum[keep], csg)])
    return {"t_h": t_grid, "index": out_index, "puffs_by_hour": puffs_by_hour, "n_puffs": int(alive.any(axis=1).sum())}
