"""Synthetic stations, CAMS-like field, meteorology and fires for the PM2.5 map in DRISHTI_MODE=demo.

Everything here is SIMULATED. The "truth" field is a smooth function of location, season, boundary-layer height,
wind and upwind fires; the CAMS-like copy is deliberately biased and noisy. Any metric computed from it is a
pipeline check, never a measure of real accuracy, and the model card says so.
"""
from __future__ import annotations

import zlib
from datetime import date, timedelta

import numpy as np

from ..engines.pm_features import make_matrix, upwind_fire_load_many
from .synthetic import FIRE_HOTSPOTS

DEMO_END = date(2026, 11, 19)
DEMO_DAYS = 90


def _rng(*parts) -> np.random.Generator:
    return np.random.default_rng(zlib.crc32("|".join(str(p) for p in parts).encode()))


def _field(lat, lon, day: date, amp: float, tag: str):
    """Smooth spatially-correlated pseudo-random field, different every day."""
    r = _rng(tag, day)
    out = np.zeros_like(np.asarray(lat, float))
    for _ in range(4):
        k1, k2 = r.uniform(0.2, 0.7, 2) * r.choice([-1, 1], 2)
        out += np.sin(k1 * lat + k2 * lon + r.uniform(0, 6.28))
    return amp * out / 2.0


def _igp(lat, lon):
    return np.exp(-(((lat - 27.5) / 3.5) ** 2 + ((lon - 80.0) / 6.0) ** 2))


def demo_fires(day: date) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Fires in the 48 h to the end of `day`: post-monsoon paddy burning around Punjab/Haryana."""
    doy = day.timetuple().tm_yday
    season = np.exp(-(((doy - 310) / 22.0) ** 2))  # Oct-Nov peak
    la, lo, fr = [], [], []
    for back in (0, 1):
        r = _rng("pmfires", day - timedelta(days=back))
        for _, hl, hn, act in FIRE_HOTSPOTS:
            n = r.poisson(10 * act * season * (0.6 + 0.8 * r.random()))
            la += list(hl + r.normal(0, 0.2, n))
            lo += list(hn + r.normal(0, 0.2, n))
            fr += list(r.lognormal(2.3, 0.7, n))
    return np.array(la), np.array(lo), np.array(fr)


def demo_met(lat, lon, day: date) -> dict[str, np.ndarray]:
    lat, lon = np.asarray(lat, float), np.asarray(lon, float)
    doy = day.timetuple().tm_yday
    r = _rng("pmmet", day)
    winter = np.cos(2 * np.pi * (doy - 15) / 365.25)  # +1 mid-January
    temp = 27 - 11 * winter * (0.5 + 0.5 * (lat - 8) / 28) - 0.15 * (lat - 20) + _field(lat, lon, day, 1.5, "t")
    rh = np.clip(55 + 10 * np.cos(2 * np.pi * (doy - 230) / 365.25) + _field(lat, lon, day, 8, "rh"), 15, 98)
    wind = np.clip(8 + 3 * r.normal() + _field(lat, lon, day, 2.5, "w"), 1.0, 30)
    blh_mean = np.clip(750 - 300 * winter + _field(lat, lon, day, 150, "blh") + 60 * r.normal(), 150, 2500)
    blh_min = np.clip(blh_mean * 0.25 + 20 * r.normal(), 30, None)
    wind_from = (305 + 35 * r.normal() + _field(lat, lon, day, 25, "wd")) % 360
    return {"temp": temp, "rh": rh, "wind": wind, "blh_mean": blh_mean, "blh_min": blh_min, "wind_from": wind_from}


def demo_features(lat, lon, day: date) -> tuple[np.ndarray, np.ndarray]:
    """Feature matrix for points on one day, plus the simulated true PM2.5 (used only to make training labels)."""
    lat, lon = np.asarray(lat, float), np.asarray(lon, float)
    met = demo_met(lat, lon, day)
    fl, fo, fp = demo_fires(day)
    fire = upwind_fire_load_many(lat, lon, met["wind_from"], fl, fo, fp)
    doy = day.timetuple().tm_yday
    r = _rng("pmtruth", day)
    seasonal = 0.55 * np.cos(2 * np.pi * (doy - 320) / 365.25)
    log_true = (3.0 + 0.9 * _igp(lat, lon) + seasonal - 0.45 * np.log(met["blh_mean"] / 800.0)
                - 0.15 * np.log(met["wind"] / 8.0) + 0.12 * np.log1p(fire) + _field(lat, lon, day, 0.18, "tr")
                + 0.10 * r.normal(size=lat.shape))
    true = np.clip(np.exp(log_true), 2.0, 600.0)
    # CAMS-like: smoothed (loses local variation), biased low in the IGP, noisy
    log_cams = (0.7 * log_true + 0.3 * 3.4 - 0.25 * _igp(lat, lon) + _field(lat, lon, day, 0.22, "cm")
                + 0.08 * r.normal(size=lat.shape))
    cams = np.clip(np.exp(log_cams), 1.0, 600.0)
    X = make_matrix(cams, met["temp"], met["rh"], met["wind"], met["blh_mean"], met["blh_min"], fire, lat, lon,
                    [day] * len(lat))
    return X, true


def demo_stations(cent_lat: np.ndarray, cent_lon: np.ndarray, n: int = 140) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Synthetic monitor network: mostly in the Indo-Gangetic plain, jittered around district centroids.
    Returns (lat, lon, district_index)."""
    r = _rng("pmstations")
    w = 0.15 + _igp(cent_lat, cent_lon)
    idx = r.choice(len(cent_lat), size=min(n, len(cent_lat)), replace=False, p=w / w.sum())
    return cent_lat[idx] + r.normal(0, 0.08, len(idx)), cent_lon[idx] + r.normal(0, 0.08, len(idx)), idx


def demo_training_set(st_lat, st_lon, end: date = DEMO_END, n_days: int = DEMO_DAYS):
    days = [end - timedelta(days=i) for i in range(n_days - 1, -1, -1)]
    Xs, ys, las, los = [], [], [], []
    for d in days:
        X, y = demo_features(st_lat, st_lon, d)
        Xs.append(X), ys.append(y), las.append(st_lat), los.append(st_lon)
    return np.vstack(Xs), np.concatenate(ys), np.concatenate(las), np.concatenate(los), days


def demo_city_monitors(city_id: str, bbox, n: int = 5) -> list[tuple[float, float, str]]:
    r = _rng("pmcitymon", city_id)
    w, s, e, nn = bbox
    return [(float(s + (nn - s) * r.uniform(0.15, 0.85)), float(w + (e - w) * r.uniform(0.15, 0.85)),
             f"Demo monitor {i + 1}") for i in range(n)]
