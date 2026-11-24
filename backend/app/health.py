"""Plain-language health helpers for PM2.5 values."""
from __future__ import annotations

# Berkeley Earth rule of thumb: 22 ug/m3 PM2.5 over a day ~ 1 cigarette.
# https://berkeleyearth.org/air-pollution-and-cigarette-equivalence
UGM3_PER_CIGARETTE = 22.0
# WHO 2021 24-hour PM2.5 guideline (ug/m3)
WHO_24H_GUIDELINE = 15.0

# CPCB NAQI PM2.5 24-h breakpoints: (upper bound, category)
_NAQI = [(30, "Good"), (60, "Satisfactory"), (90, "Moderate"), (120, "Poor"), (250, "Very Poor")]


def cigarettes_per_day(pm25_ugm3: float) -> float:
    return pm25_ugm3 / UGM3_PER_CIGARETTE


def aqi_category_india(pm25_24h: float) -> str:
    for upper, name in _NAQI:
        if pm25_24h <= upper:
            return name
    return "Severe"


def guideline_multiple(pm25: float) -> float:
    return pm25 / WHO_24H_GUIDELINE


def health_fields(pm25: float) -> dict:
    """Companion fields attached to every PM2.5 value in API responses."""
    return {
        "cigarettes_per_day": round(cigarettes_per_day(pm25), 2),
        "naqi_category": aqi_category_india(pm25),
        "who_multiple": round(guideline_multiple(pm25), 1),
    }
