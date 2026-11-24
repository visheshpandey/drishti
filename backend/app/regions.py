"""Preset receptor cities, fire search windows, Land Watch AOIs and a district gazetteer.

District centroids are approximate (±5 km) and are only used to give a fire
cluster a human-readable label ("near Sangrur, Punjab"). They are not
administrative boundaries; swap in a GADM/Survey-of-India shapefile for
production.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .geo import haversine_km


@dataclass(frozen=True)
class City:
    id: str
    name: str
    lat: float
    lon: float
    bbox: tuple[float, float, float, float]  # west, south, east, north (City Lens extent)
    fire_bbox: tuple[float, float, float, float]  # where to look for upwind fires


CITIES: dict[str, City] = {
    c.id: c
    for c in [
        City("delhi", "Delhi", 28.6139, 77.209, (76.84, 28.4, 77.35, 28.88), (72.5, 27.0, 79.5, 32.6)),
        City("gurugram", "Gurugram", 28.4595, 77.0266, (76.88, 28.34, 77.18, 28.58), (72.5, 27.0, 79.5, 32.6)),
        City("noida", "Noida", 28.5355, 77.391, (77.24, 28.42, 77.54, 28.66), (72.5, 27.0, 79.5, 32.6)),
        City("ghaziabad", "Ghaziabad", 28.6692, 77.4538, (77.25, 28.51, 77.65, 28.83), (72.5, 27.0, 79.5, 32.6)),
        City("faridabad", "Faridabad", 28.4089, 77.3178, (77.17, 28.29, 77.47, 28.53), (72.5, 27.0, 79.5, 32.6)),
        City("chandigarh", "Chandigarh", 30.7333, 76.7794, (76.63, 30.61, 76.93, 30.85), (72.5, 27.0, 79.5, 32.6)),
        City("ludhiana", "Ludhiana", 30.901, 75.8573, (75.71, 30.78, 76.01, 31.02), (72.5, 27.0, 79.5, 32.6)),
        City("amritsar", "Amritsar", 31.634, 74.8723, (74.72, 31.51, 75.02, 31.75), (72.5, 27.0, 79.5, 32.6)),
        City("jalandhar", "Jalandhar", 31.326, 75.5762, (75.43, 31.21, 75.73, 31.45), (72.5, 27.0, 79.5, 32.6)),
        City("bathinda", "Bathinda", 30.211, 74.9455, (74.8, 30.09, 75.1, 30.33), (72.5, 27.0, 79.5, 32.6)),
        City("hisar", "Hisar", 29.1492, 75.7217, (75.57, 29.03, 75.87, 29.27), (72.5, 27.0, 79.5, 32.6)),
        City("panipat", "Panipat", 29.3909, 76.9635, (76.81, 29.27, 77.11, 29.51), (72.5, 27.0, 79.5, 32.6)),
        City("meerut", "Meerut", 28.9845, 77.7064, (77.51, 28.82, 77.91, 29.14), (72.5, 27.0, 79.5, 32.6)),
        City("agra", "Agra", 27.1767, 78.0081, (77.81, 27.02, 78.21, 27.34), (72.5, 27.0, 79.5, 32.6)),
        City("lucknow", "Lucknow", 26.8467, 80.9462, (80.75, 26.69, 81.15, 27.01), (74.0, 23.5, 88.5, 31.8)),
        City("kanpur", "Kanpur", 26.4499, 80.3319, (80.13, 26.29, 80.53, 26.61), (74.0, 23.5, 88.5, 31.8)),
        City("patna", "Patna", 25.5941, 85.1376, (84.94, 25.43, 85.34, 25.75), (74.0, 23.5, 88.5, 31.8)),
    ]
}


@dataclass(frozen=True)
class AOI:
    id: str
    name: str
    kind: str  # "riverbed" | "forest" | "quarry"
    bbox: tuple[float, float, float, float]
    note: str
    state: str = "default"  # key into data/royalty_rates.json


AOIS: dict[str, AOI] = {
    a.id: a
    for a in [
        AOI("yamuna-yamunanagar", "Yamuna riverbed, Yamunanagar (HR)", "riverbed",
            (77.30, 30.10, 77.36, 30.15), "Sand/boulder mining pressure on the Yamuna floodplain", "haryana"),
        AOI("aravalli-faridabad", "Aravalli hills, Faridabad (HR)", "quarry",
            (77.18, 28.40, 77.24, 28.45), "Stone quarrying and forest loss in the Aravalli range", "haryana"),
        AOI("hasdeo-chhattisgarh", "Hasdeo Arand forest (CG)", "forest",
            (82.60, 22.80, 82.66, 22.85), "Coal-block clearance inside dense sal forest", "default"),
    ]
}

# name, state, lat, lon — approximate district HQ coordinates
DISTRICTS: list[tuple[str, str, float, float]] = [
    ("Amritsar", "Punjab", 31.63, 74.87), ("Tarn Taran", "Punjab", 31.45, 74.93),
    ("Gurdaspur", "Punjab", 32.04, 75.40), ("Kapurthala", "Punjab", 31.38, 75.38),
    ("Jalandhar", "Punjab", 31.33, 75.58), ("Hoshiarpur", "Punjab", 31.53, 75.91),
    ("Firozpur", "Punjab", 30.92, 74.61), ("Fazilka", "Punjab", 30.40, 74.03),
    ("Sri Muktsar Sahib", "Punjab", 30.47, 74.52), ("Faridkot", "Punjab", 30.67, 74.76),
    ("Moga", "Punjab", 30.82, 75.17), ("Ludhiana", "Punjab", 30.90, 75.85),
    ("Bathinda", "Punjab", 30.21, 74.95), ("Mansa", "Punjab", 29.99, 75.40),
    ("Barnala", "Punjab", 30.38, 75.55), ("Sangrur", "Punjab", 30.25, 75.84),
    ("Patiala", "Punjab", 30.34, 76.39), ("Fatehgarh Sahib", "Punjab", 30.65, 76.39),
    ("Sirsa", "Haryana", 29.53, 75.03), ("Fatehabad", "Haryana", 29.52, 75.45),
    ("Hisar", "Haryana", 29.15, 75.72), ("Jind", "Haryana", 29.32, 76.31),
    ("Kaithal", "Haryana", 29.80, 76.40), ("Kurukshetra", "Haryana", 29.97, 76.88),
    ("Ambala", "Haryana", 30.38, 76.78), ("Yamunanagar", "Haryana", 30.13, 77.29),
    ("Karnal", "Haryana", 29.69, 76.99), ("Panipat", "Haryana", 29.39, 76.97),
    ("Sonipat", "Haryana", 28.99, 77.02), ("Rohtak", "Haryana", 28.90, 76.61),
    ("Saharanpur", "Uttar Pradesh", 29.96, 77.55), ("Shamli", "Uttar Pradesh", 29.45, 77.31),
    ("Muzaffarnagar", "Uttar Pradesh", 29.47, 77.70), ("Meerut", "Uttar Pradesh", 28.98, 77.71),
    ("Bulandshahr", "Uttar Pradesh", 28.41, 77.85), ("Aligarh", "Uttar Pradesh", 27.88, 78.08),
    ("Hanumangarh", "Rajasthan", 29.58, 74.32), ("Sri Ganganagar", "Rajasthan", 29.90, 73.88),
    ("Bharatpur", "Rajasthan", 27.22, 77.49), ("Morena", "Madhya Pradesh", 26.50, 78.00),
]

_D_LAT = np.array([d[2] for d in DISTRICTS])
_D_LON = np.array([d[3] for d in DISTRICTS])


def nearest_district(lat: float, lon: float, max_km: float = 60.0) -> dict:
    d = haversine_km(lat, lon, _D_LAT, _D_LON)
    i = int(np.argmin(d))
    if d[i] > max_km:
        return {"district": None, "state": None, "label": f"{lat:.2f}N, {lon:.2f}E", "distance_km": float(d[i])}
    name, state, _, _ = DISTRICTS[i]
    return {"district": name, "state": state, "label": f"{name}, {state}", "distance_km": round(float(d[i]), 1)}
