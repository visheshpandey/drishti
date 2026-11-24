"""Small, dependency-free geodesy helpers (spherical Earth, good to <0.5% at these scales)."""
from __future__ import annotations

import math
from typing import Iterable, Sequence

import numpy as np

EARTH_R_KM = 6371.0088


def haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle distance. Works on scalars or numpy arrays (broadcasting)."""
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = np.sin(dlat / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlon / 2) ** 2
    return 2 * EARTH_R_KM * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


def move(lat: float, lon: float, dx_km: float, dy_km: float) -> tuple[float, float]:
    """Displace a point by dx (east) / dy (north) kilometres. Fine for steps of < ~50 km."""
    dlat = dy_km / EARTH_R_KM
    dlon = dx_km / (EARTH_R_KM * math.cos(math.radians(lat)))
    return lat + math.degrees(dlat), lon + math.degrees(dlon)


def wind_to_uv(speed: np.ndarray, direction_deg: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Meteorological convention: direction is where wind comes FROM, clockwise from north.

    Returns (u, v) = (eastward, northward) components in the same unit as `speed`.
    """
    rad = np.radians(direction_deg)
    return -speed * np.sin(rad), -speed * np.cos(rad)


def bbox_grid(bbox: Sequence[float], step_deg: float) -> tuple[np.ndarray, np.ndarray]:
    """Regular lat/lon grid covering bbox = (west, south, east, north)."""
    w, s, e, n = bbox
    lats = np.arange(s, n + 1e-9, step_deg)
    lons = np.arange(w, e + 1e-9, step_deg)
    return lats, lons


def point_in_polygon(lat: float, lon: float, ring: Sequence[Sequence[float]]) -> bool:
    """Ray casting. `ring` is a GeoJSON linear ring of [lon, lat] pairs."""
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > lat) != (yj > lat):
            x_cross = (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi
            if lon < x_cross:
                inside = not inside
        j = i
    return inside


def point_in_any(lat: float, lon: float, features: Iterable[dict]) -> dict | None:
    """Return the first GeoJSON Polygon/MultiPolygon feature containing the point."""
    for f in features:
        geom = f.get("geometry") or {}
        polys = []
        if geom.get("type") == "Polygon":
            polys = [geom["coordinates"]]
        elif geom.get("type") == "MultiPolygon":
            polys = geom["coordinates"]
        for poly in polys:
            if poly and point_in_polygon(lat, lon, poly[0]) and not any(
                point_in_polygon(lat, lon, hole) for hole in poly[1:]
            ):
                return f
    return None


def pixel_area_ha(res_m: float) -> float:
    return (res_m * res_m) / 10_000.0
