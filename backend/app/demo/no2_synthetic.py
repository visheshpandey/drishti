"""Synthetic NO2 field for demo mode: a smooth background plus a few Gaussian point sources and a data gap mask.

Source positions are real industrial/urban locations so the plant labels are meaningful, but the amplitudes are
invented: this is a DEMO field, not an observation.
"""
from __future__ import annotations

import numpy as np

from ..engines import no2

# lat, lon, peak (umol/m2), sigma (deg)
SOURCES = [
    (24.10, 82.67, 85, 0.12),  # Singrauli coal belt
    (22.38, 82.70, 70, 0.12),  # Korba
    (20.95, 85.20, 60, 0.12),  # Talcher
    (20.00, 79.30, 60, 0.12),  # Chandrapur
    (18.75, 79.50, 50, 0.10),  # Ramagundam
    (22.82, 69.55, 45, 0.10),  # Mundra
    (28.62, 77.20, 55, 0.35),  # Delhi NCR (diffuse urban)
    (26.85, 80.95, 40, 0.25),  # Lucknow
    (25.60, 85.14, 40, 0.25),  # Patna
    (19.08, 72.88, 50, 0.25),  # Mumbai
]


def demo_no2_mean(bbox, seed: int = 11) -> tuple[np.ndarray, int]:
    w, s, e, n = bbox
    rows, cols = no2.grid_shape(bbox)
    lat = s + (np.arange(rows) + 0.5) * no2.RES_DEG
    lon = w + (np.arange(cols) + 0.5) * no2.RES_DEG
    LON, LAT = np.meshgrid(lon, lat)
    rng = np.random.default_rng(seed)
    f = 4.0 + 1.5 * np.exp(-((LAT - 27.0) ** 2) / 40)  # IGP background a little higher
    for la, lo, amp, sg in SOURCES:
        f = f + amp * np.exp(-((LAT - la) ** 2 + (LON - lo) ** 2) / (2 * sg ** 2))
    f = f * rng.lognormal(0, 0.05, f.shape) + rng.normal(0, 0.4, f.shape)
    f = np.clip(f, 0.5, None)
    # a few cloud / orbit-gap blobs where qa_value < 0.75
    gap = np.zeros_like(f, bool)
    for _ in range(max(3, rows * cols // 60000)):
        gl, go = rng.uniform(s, n), rng.uniform(w, e)
        gap |= (LAT - gl) ** 2 + (LON - go) ** 2 < rng.uniform(0.15, 0.6) ** 2
    f[gap] = np.nan
    return f, 14
