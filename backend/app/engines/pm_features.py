"""Feature engineering for the district PM2.5 model (pure numpy, no I/O).

Feature order is fixed by FEATURES; the trained model and every predictor use it.
"""
from __future__ import annotations

from datetime import date
from typing import Sequence

import numpy as np

from ..geo import haversine_km

FEATURES = [
    "cams_pm25",      # CAMS PM2.5 daily mean at the point (Open-Meteo air-quality API), ug/m3
    "temp_c",         # 2 m temperature daily mean
    "rh_pct",         # 2 m relative humidity daily mean
    "wind_kmh",       # 10 m wind speed daily mean
    "blh_mean_m",     # boundary-layer height daily mean
    "blh_min_m",      # boundary-layer height daily minimum
    "fire_load",      # upwind FIRMS fire load (see upwind_fire_load)
    "lat", "lon",
    "doy_sin", "doy_cos",
    "weekday",
]

FIRE_RADIUS_KM = 400.0
FIRE_MIN_DIST_KM = 10.0  # floor so a fire on top of the point does not give an infinite weight


def bearing_deg(lat1, lon1, lat2, lon2):
    """Initial bearing from point 1 to point 2 (degrees clockwise from north); broadcasts."""
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dl = np.radians(lon2 - lon1)
    y = np.sin(dl) * np.cos(p2)
    x = np.cos(p1) * np.sin(p2) - np.sin(p1) * np.cos(p2) * np.cos(dl)
    return (np.degrees(np.arctan2(y, x)) + 360.0) % 360.0


def upwind_fire_load(lat: float, lon: float, wind_from_deg: float, fire_lat: np.ndarray, fire_lon: np.ndarray,
                     fire_frp: np.ndarray, radius_km: float = FIRE_RADIUS_KM) -> float:
    """Sum of FRP (MW) of fires within `radius_km`, weighted by cos(angle between the fire's bearing and the
    direction the wind blows FROM), clipped at 0, divided by distance (km, floored at 10 km).

    Units: MW per km. A fire due upwind counts fully; one crosswind or downwind counts zero.
    """
    if len(fire_lat) == 0:
        return 0.0
    d = haversine_km(lat, lon, fire_lat, fire_lon)
    m = d <= radius_km
    if not m.any():
        return 0.0
    b = bearing_deg(lat, lon, fire_lat[m], fire_lon[m])
    w = np.clip(np.cos(np.radians(b - wind_from_deg)), 0.0, None)
    return float(np.sum(fire_frp[m] * w / np.maximum(d[m], FIRE_MIN_DIST_KM)))


def upwind_fire_load_many(lats: np.ndarray, lons: np.ndarray, wind_from_deg: np.ndarray, fire_lat, fire_lon,
                          fire_frp, radius_km: float = FIRE_RADIUS_KM) -> np.ndarray:
    """Vectorised over points (loops over points; fires are broadcast)."""
    fl, fo, fp = (np.asarray(a, float) for a in (fire_lat, fire_lon, fire_frp))
    return np.array([upwind_fire_load(float(a), float(b), float(w), fl, fo, fp, radius_km)
                     for a, b, w in zip(lats, lons, wind_from_deg)])


def time_features(days: Sequence[date]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    doy = np.array([d.timetuple().tm_yday for d in days], float)
    ang = 2 * np.pi * doy / 365.25
    wd = np.array([d.weekday() for d in days], float)
    return np.sin(ang), np.cos(ang), wd


def make_matrix(cams, temp, rh, wind, blh_mean, blh_min, fire, lat, lon, days: Sequence[date]) -> np.ndarray:
    s, c, wd = time_features(days)
    cols = [cams, temp, rh, wind, blh_mean, blh_min, fire, lat, lon, s, c, wd]
    X = np.column_stack([np.asarray(v, float) for v in cols])
    assert X.shape[1] == len(FEATURES)
    return X


def block_groups(lat: np.ndarray, lon: np.ndarray, size_deg: float = 1.0) -> np.ndarray:
    """Group id of the size_deg x size_deg cell each point falls in (for spatial block CV)."""
    gi = np.floor(np.asarray(lat) / size_deg).astype(int)
    gj = np.floor(np.asarray(lon) / size_deg).astype(int)
    return gi * 1000 + gj
