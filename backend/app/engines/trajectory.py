"""Ensemble back-trajectories through a gridded, time-varying wind field.

This is a lightweight HYSPLIT-style kinematic model:
  * parcels are advected backwards in time from the receptor city,
  * winds are trilinearly interpolated in (time, lat, lon),
  * integration uses Heun's method (RK2) with 15-minute sub-steps,
  * an ensemble of perturbed start points and winds gives an uncertainty envelope.

It ignores vertical motion and boundary-layer mixing, which is acceptable for
regional (<1000 km, <96 h) smoke transport in the stable, shallow post-monsoon
boundary layer over the Indo-Gangetic Plain. Documented in docs/METHODOLOGY.md.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..geo import move, wind_to_uv


@dataclass
class WindField:
    """Hourly winds on a regular lat/lon grid.

    times_h : (nt,) hours since an arbitrary epoch, strictly increasing
    lats    : (ny,) ascending
    lons    : (nx,) ascending
    u, v    : (nt, ny, nx) eastward/northward wind in km/h
    """

    times_h: np.ndarray
    lats: np.ndarray
    lons: np.ndarray
    u: np.ndarray
    v: np.ndarray

    @classmethod
    def from_speed_dir(cls, times_h, lats, lons, speed_kmh, direction_deg) -> "WindField":
        u, v = wind_to_uv(np.asarray(speed_kmh, float), np.asarray(direction_deg, float))
        return cls(np.asarray(times_h, float), np.asarray(lats, float), np.asarray(lons, float), u, v)

    @staticmethod
    def _frac_index(axis: np.ndarray, x: float) -> tuple[int, float]:
        if len(axis) == 1:
            return 0, 0.0
        x = float(np.clip(x, axis[0], axis[-1]))
        i = int(np.searchsorted(axis, x, side="right") - 1)
        i = min(max(i, 0), len(axis) - 2)
        return i, (x - axis[i]) / (axis[i + 1] - axis[i])

    def sample(self, t_h: float, lat: float, lon: float) -> tuple[float, float]:
        """Trilinear interpolation, clamped to the grid edges."""
        it, ft = self._frac_index(self.times_h, t_h)
        iy, fy = self._frac_index(self.lats, lat)
        ix, fx = self._frac_index(self.lons, lon)
        it1 = min(it + 1, len(self.times_h) - 1)
        iy1 = min(iy + 1, len(self.lats) - 1)
        ix1 = min(ix + 1, len(self.lons) - 1)

        def interp(a: np.ndarray) -> float:
            c00 = a[it, iy, ix] * (1 - fx) + a[it, iy, ix1] * fx
            c01 = a[it, iy1, ix] * (1 - fx) + a[it, iy1, ix1] * fx
            c10 = a[it1, iy, ix] * (1 - fx) + a[it1, iy, ix1] * fx
            c11 = a[it1, iy1, ix] * (1 - fx) + a[it1, iy1, ix1] * fx
            c0 = c00 * (1 - fy) + c01 * fy
            c1 = c10 * (1 - fy) + c11 * fy
            return float(c0 * (1 - ft) + c1 * ft)

        return interp(self.u), interp(self.v)


@dataclass
class Trajectory:
    member: int
    age_h: np.ndarray  # hours before arrival, 0 .. hours_back
    lat: np.ndarray
    lon: np.ndarray


def back_trajectory(
    wind: WindField,
    lat0: float,
    lon0: float,
    t_arrival_h: float,
    hours_back: int,
    speed_scale: float = 1.0,
    rotate_deg: float = 0.0,
    substeps: int = 4,
    member: int = 0,
) -> Trajectory:
    dt = 1.0 / substeps  # hours
    rot = np.radians(rotate_deg)
    cos_r, sin_r = np.cos(rot), np.sin(rot)

    def vel(t, la, lo):
        u, v = wind.sample(t, la, lo)
        u, v = u * cos_r - v * sin_r, u * sin_r + v * cos_r
        return u * speed_scale, v * speed_scale

    lats, lons = [lat0], [lon0]
    la, lo, t = lat0, lon0, t_arrival_h
    for _ in range(hours_back):
        for _ in range(substeps):
            u1, v1 = vel(t, la, lo)
            la_p, lo_p = move(la, lo, -u1 * dt, -v1 * dt)  # backwards in time
            u2, v2 = vel(t - dt, la_p, lo_p)
            la, lo = move(la, lo, -0.5 * (u1 + u2) * dt, -0.5 * (v1 + v2) * dt)
            t -= dt
        lats.append(la)
        lons.append(lo)
    return Trajectory(member, np.arange(hours_back + 1, dtype=float), np.array(lats), np.array(lons))


def ensemble(
    wind: WindField,
    lat0: float,
    lon0: float,
    t_arrival_h: float,
    hours_back: int,
    members: int = 27,
    seed: int = 7,
) -> list[Trajectory]:
    """27 members = 3x3 start-point offsets (±0.08°) x 3 wind perturbations, like HYSPLIT's
    meteorological-grid ensemble. Other sizes use seeded random perturbations."""
    out: list[Trajectory] = []
    if members == 27:
        offsets = [(dy, dx) for dy in (-0.08, 0, 0.08) for dx in (-0.08, 0, 0.08)]
        perturb = [(0.85, -12.0), (1.0, 0.0), (1.15, 12.0)]
        k = 0
        for dy, dx in offsets:
            for s, r in perturb:
                out.append(back_trajectory(wind, lat0 + dy, lon0 + dx, t_arrival_h, hours_back, s, r, member=k))
                k += 1
        return out
    rng = np.random.default_rng(seed)
    for k in range(members):
        if k == 0:
            dy = dx = r = 0.0
            s = 1.0
        else:
            dy, dx = rng.normal(0, 0.06, 2)
            s = float(np.clip(rng.normal(1.0, 0.12), 0.7, 1.3))
            r = float(rng.normal(0, 10))
        out.append(back_trajectory(wind, lat0 + dy, lon0 + dx, t_arrival_h, hours_back, s, r, member=k))
    return out


def to_geojson(trajs: list[Trajectory], arrival_iso: str) -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"member": t.member, "arrival": arrival_iso, "hours_back": int(t.age_h[-1]),
                               "is_central": t.member == (13 if len(trajs) == 27 else 0)},
                "geometry": {"type": "LineString",
                             "coordinates": [[round(float(lo), 4), round(float(la), 4)] for la, lo in zip(t.lat, t.lon)]},
            }
            for t in trajs
        ],
    }
