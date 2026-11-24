"""Seeded synthetic scenario used when DRISHTI_MODE=demo or a live source is unavailable.

The scenario is built to be physically plausible (post-monsoon north-westerly
flow over Punjab/Haryana, VIIRS overpass timing, log-normal FRP, Sentinel-2-like
reflectances, a Delhi-like heat island) so that every engine exercises its real
code path. Every response built from it is labelled `mode: demo`.
"""
from __future__ import annotations

import zlib
from datetime import datetime, timedelta, timezone

import numpy as np

from ..engines.land_watch import Grid, Scene
from ..engines.city_lens import HeatGrid
from ..geo import bbox_grid
from ..regions import AOI, City

# district, lat, lon, relative fire activity (post-monsoon paddy residue burning)
FIRE_HOTSPOTS = [
    ("Sangrur", 30.25, 75.84, 1.0), ("Firozpur", 30.92, 74.61, 0.9), ("Tarn Taran", 31.45, 74.93, 0.8),
    ("Bathinda", 30.21, 74.95, 0.7), ("Moga", 30.82, 75.17, 0.6), ("Patiala", 30.34, 76.39, 0.55),
    ("Mansa", 29.99, 75.40, 0.5), ("Kaithal", 29.80, 76.40, 0.35), ("Fatehabad", 29.52, 75.45, 0.3),
    ("Jind", 29.32, 76.31, 0.2), ("Sri Muktsar Sahib", 30.47, 74.52, 0.45), ("Barnala", 30.38, 75.55, 0.4),
]
OVERPASS_UTC_H = (7.8, 8.6, 20.3)  # NOAA-20/21 + S-NPP afternoon and night passes (approx.)


def _seed(*parts) -> int:
    # crc32, not hash(): Python salts str hashes per process, which would break reproducibility
    return zlib.crc32("|".join(str(p) for p in parts).encode())


def demo_fires(arrival: datetime, days: int = 3, scale: float = 1.0) -> list[dict]:
    rng = np.random.default_rng(_seed("fires", arrival.date()))
    fires = []
    start_day = (arrival - timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0)
    for d in range(days + 1):
        day = start_day + timedelta(days=d)
        day_factor = scale * (0.7 + 0.6 * rng.random())
        for name, lat, lon, act in FIRE_HOTSPOTS:
            for h in OVERPASS_UTC_H:
                n = rng.poisson(14 * act * day_factor * (0.35 if h > 12 else 1.0))
                t = day + timedelta(hours=h)
                if t > arrival:
                    continue
                for _ in range(n):
                    fires.append({
                        "latitude": float(lat + rng.normal(0, 0.18)),
                        "longitude": float(lon + rng.normal(0, 0.22)),
                        "frp": float(np.clip(rng.lognormal(1.3, 0.8), 0.5, 120)),
                        "confidence": rng.choice(["n", "n", "h", "l"]),
                        "acq_datetime": (t + timedelta(minutes=float(rng.uniform(-6, 6)))).isoformat(),
                        "satellite": "N20" if h < 8.2 else ("N21" if h < 12 else "SNPP"),
                        "source": "demo",
                    })
    return fires


def demo_wind(city: City, arrival: datetime, hours_back: int, regime_seed: int = 0,
              base_dir: float | None = None) -> dict:
    """Post-monsoon NW flow (from ~300-320 deg) with diurnal speed cycle and slow veer."""
    w, s, e, n = city.fire_bbox
    lats, lons = bbox_grid((w, s, e, n), 0.5)
    t0 = arrival - timedelta(hours=hours_back + 6)
    times = [t0 + timedelta(hours=i) for i in range(hours_back + 12)]
    rng = np.random.default_rng(_seed("wind", arrival.date(), regime_seed))
    base_dir = 305 + rng.normal(0, 18) if base_dir is None else base_dir + rng.normal(0, 6)
    base_spd = 11 + rng.normal(0, 3)
    T, Y, X = len(times), len(lats), len(lons)
    hours = np.array([(t - t0).total_seconds() / 3600 for t in times])
    local_h = np.array([(t.hour + 5.5) % 24 for t in times])
    diurnal = 1 + 0.35 * np.sin((local_h - 9) / 24 * 2 * np.pi)  # stronger afternoon mixing
    veer = 15 * np.sin(hours / 30)
    yy, xx = np.meshgrid(lats, lons, indexing="ij")
    curvature = 6 * (yy - yy.mean()) - 2 * (xx - xx.mean())  # gentle anticyclonic bend
    direction = (base_dir + veer[:, None, None] + curvature[None] + rng.normal(0, 4, (T, Y, X))) % 360
    speed = np.clip(base_spd * diurnal[:, None, None] + rng.normal(0, 1.2, (T, Y, X)), 2, 40)
    return {
        "times": [t.isoformat() for t in times],
        "lats": lats.tolist(),
        "lons": lons.tolist(),
        "speed_kmh": speed.tolist(),
        "direction_deg": direction.tolist(),
        "height_m": 80,
        "source": "demo",
    }


def demo_blh(city: City, t0: datetime, n_hours: int) -> list:
    """Synthetic boundary-layer height (m), shape (n_hours, ny, nx) on the demo wind grid.

    Post-monsoon IGP: ~250 m overnight, rising to ~1400 m mid-afternoon (IST), small spatial noise.
    """
    lats, lons = bbox_grid(city.fire_bbox, 0.5)
    rng = np.random.default_rng(_seed("blh", t0.date()))
    hrs = np.arange(n_hours)
    local_h = np.array([((t0 + timedelta(hours=int(i))).hour + 5.5) % 24 for i in hrs])
    day = np.clip(np.sin((local_h - 8) / 12 * np.pi), 0, None)  # 0 before 08:00, peak 14:00, 0 after 20:00
    base = 250 + 1150 * day * (0.85 + 0.3 * rng.random())
    field = base[:, None, None] * (1 + 0.08 * rng.normal(0, 1, (n_hours, len(lats), len(lons))))
    return np.clip(field, 200, 3000).tolist()


def demo_pm25_series(fii: list[float], days: list[str], seed: int = 0) -> list[dict]:
    rng = np.random.default_rng(_seed("pm", seed, len(days)))
    x = np.asarray(fii, float)
    xs = x / (np.max(x) or 1)
    pm = 135 + 120 * xs + rng.normal(0, 14, len(x))  # baseline local+regional + fire increment
    return [{"date": d, "pm25": round(float(v), 1), "source": "demo"} for d, v in zip(days, pm)]


# ---------------- Land Watch ----------------
def _smooth_noise(rng, shape, scale=12):
    from scipy import ndimage

    return ndimage.gaussian_filter(rng.normal(0, 1, shape), scale)


def demo_land(aoi: AOI, res_m: float = 10.0) -> tuple[Scene, Scene, Grid, dict]:
    from ..geo import haversine_km

    w, s, e, n = aoi.bbox
    width_km = float(haversine_km(s, w, s, e))
    height_km = float(haversine_km(s, w, n, w))
    H, W = int(height_km * 1000 / res_m), int(width_km * 1000 / res_m)
    rng = np.random.default_rng(_seed("land", aoi.id))
    yy, xx = np.mgrid[0:H, 0:W]

    # river meanders north-south through the middle
    centre = W * 0.5 + W * 0.12 * np.sin(yy / H * 3 * np.pi)
    dist = np.abs(xx - centre)
    river = dist < W * 0.035
    sandbar = (dist >= W * 0.035) & (dist < W * 0.11)
    forest = ((xx - W * 0.82) ** 2 / (W * 0.13) ** 2 + (yy - H * 0.3) ** 2 / (H * 0.18) ** 2) < 1
    fields = ~(river | sandbar | forest)

    def scene(cover: dict[str, np.ndarray], seed: int) -> Scene:
        r = np.random.default_rng(seed)
        bands = {k: np.zeros((H, W)) for k in ("blue", "green", "red", "nir", "swir1", "swir2")}
        spectra = {  # typical Sentinel-2 L2A surface reflectance
            "water": (0.06, 0.07, 0.05, 0.03, 0.02, 0.01),
            "sand": (0.14, 0.18, 0.22, 0.26, 0.34, 0.28),
            "forest": (0.03, 0.06, 0.035, 0.38, 0.18, 0.08),
            "crop": (0.05, 0.09, 0.07, 0.30, 0.22, 0.13),
            "soil": (0.10, 0.14, 0.18, 0.22, 0.32, 0.27),
        }
        for cls, m in cover.items():
            for i, k in enumerate(bands):
                bands[k][m] = spectra[cls][i]
        tex = _smooth_noise(r, (H, W), 6)
        for k in bands:
            bands[k] = np.clip(bands[k] * (1 + 0.06 * tex) + r.normal(0, 0.006, (H, W)), 0.001, 1)
        return Scene(**bands)

    before_cover = {"water": river, "sand": sandbar, "forest": forest, "crop": fields}

    # changes between dates
    pits = np.zeros((H, W), bool)
    for cy, side in ((0.25, -1), (0.55, 1), (0.78, -1)):
        py = int(H * cy)
        px = int(centre[py, 0] + side * W * 0.075)
        pits |= ((yy - py) ** 2 / (H * 0.03) ** 2 + (xx - px) ** 2 / (W * 0.022) ** 2) < 1
    pits &= sandbar
    clearing = forest & (((xx - W * 0.80) ** 2 + (yy - H * 0.26) ** 2) < (W * 0.06) ** 2)
    quarry = fields & (((xx - W * 0.15) ** 2 / (W * 0.05) ** 2 + (yy - H * 0.65) ** 2 / (H * 0.04) ** 2) < 1)

    after_cover = {
        "water": river | pits,
        "sand": sandbar & ~pits,
        "forest": forest & ~clearing,
        "crop": fields & ~quarry,
        "soil": clearing | quarry,
    }
    before = scene(before_cover, 1)
    after = scene(after_cover, 2)

    # a cloud blob in the "after" image, masked as the SCL band would
    cloud = ((xx - W * 0.4) ** 2 + (yy - H * 0.9) ** 2) < (W * 0.05) ** 2
    for k in ("blue", "green", "red", "nir", "swir1", "swir2"):
        getattr(after, k)[cloud] = np.nan

    # a legal lease polygon around the middle pit
    py = int(H * 0.55)
    px = int(centre[py, 0] + W * 0.075)
    lon_c = w + (px + 0.5) * (e - w) / W
    lat_c = n - (py + 0.5) * (n - s) / H
    dl = 0.004
    lease = {"type": "FeatureCollection", "features": [{
        "type": "Feature", "properties": {"lease_id": "DEMO-LEASE-01", "holder": "Demo lease (synthetic)"},
        "geometry": {"type": "Polygon", "coordinates": [[[lon_c - dl, lat_c - dl], [lon_c + dl, lat_c - dl],
                                                          [lon_c + dl, lat_c + dl], [lon_c - dl, lat_c + dl],
                                                          [lon_c - dl, lat_c - dl]]]}}]}
    return before, after, Grid(aoi.bbox, (H, W), res_m), lease


# ---------------- City Lens ----------------
def demo_heat(city: City, season: str = "summer", res_m: float = 100.0) -> HeatGrid:
    from ..geo import haversine_km

    w, s, e, n = city.bbox
    W = int(float(haversine_km(s, w, s, e)) * 1000 / res_m)
    H = int(float(haversine_km(s, w, n, w)) * 1000 / res_m)
    rng = np.random.default_rng(_seed("heat", city.id, season))
    yy, xx = np.mgrid[0:H, 0:W] / np.array([H, W])[:, None, None]

    core = np.exp(-(((xx - 0.55) / 0.28) ** 2 + ((yy - 0.5) / 0.3) ** 2))  # dense built core
    ridge = np.exp(-(((xx - 0.42 - 0.25 * (yy - 0.5)) / 0.035) ** 2)) * (yy > 0.2) * (yy < 0.85)
    river = np.abs(xx - (0.72 + 0.04 * np.sin(yy * 9))) < 0.012
    parks = np.zeros((H, W))
    for _ in range(26):
        px, py, r = rng.random(), rng.random(), rng.uniform(0.008, 0.03)
        parks = np.maximum(parks, np.exp(-(((xx - px) ** 2 + (yy - py) ** 2) / r ** 2)))
    industrial = np.zeros((H, W))
    for px, py in ((0.18, 0.3), (0.82, 0.78), (0.3, 0.82), (0.65, 0.2)):
        industrial = np.maximum(industrial, np.exp(-(((xx - px) ** 2 + (yy - py) ** 2) / 0.05 ** 2)))

    texture = _smooth_noise(rng, (H, W), 3)
    veg = np.clip(0.18 + 0.45 * ridge + 0.4 * parks + 0.12 * (1 - core) - 0.12 * industrial + 0.04 * texture, 0.03, 0.82)
    ndvi = np.where(river, -0.15, veg)
    base = 39.0 if season == "summer" else 24.0
    amp = 1.0 if season == "summer" else 0.55
    lst = (base + amp * (6.5 * core + 4.0 * industrial - 18.0 * np.clip(veg - 0.15, 0, None) + 1.2 * texture)
           + rng.normal(0, 0.5, (H, W)))
    lst = np.where(river, base - 7 * amp, lst)
    return HeatGrid(city.bbox, lst, ndvi, res_m)


def utcnow_hour() -> datetime:
    return datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
