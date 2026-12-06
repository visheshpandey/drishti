"""Sentinel-5P TROPOMI NO2 from Microsoft Planetary Computer (collection sentinel-5p-l2-netcdf; free, no key).

Granules are NetCDF4/HDF5 orbit files (hundreds of MB). We read them with h5py over HTTP range requests (fsspec) and
fetch only the rows that intersect the requested bbox, so a 14-day India window moves tens of MB, not tens of GB.
Needs the optional extras `h5py` and `fsspec` (requirements-geo.txt); without them callers fall back to demo data.

Variables: PRODUCT/nitrogendioxide_tropospheric_column (mol/m2), PRODUCT/qa_value (0-1; keep >= 0.75),
PRODUCT/latitude, PRODUCT/longitude.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import numpy as np

from ..config import settings
from ..engines import no2

STAC = "https://planetarycomputer.microsoft.com/api/stac/v1"
SAS = "https://planetarycomputer.microsoft.com/api/sas/v1/token/sentinel-5p-l2-netcdf"
MAX_ORBITS = 40


class No2Unavailable(RuntimeError):
    pass


def search(bbox, days: int) -> list[dict]:
    """One best granule per orbit (OFFL preferred over NRTI), newest first."""
    end = datetime.now(timezone.utc)
    body = {"collections": ["sentinel-5p-l2-netcdf"], "bbox": list(bbox), "limit": 200,
            "datetime": f"{(end - timedelta(days=days)).strftime('%Y-%m-%dT%H:%M:%SZ')}/{end.strftime('%Y-%m-%dT%H:%M:%SZ')}",
            "query": {"s5p:product_name": {"eq": "no2"}}}
    r = httpx.post(f"{STAC}/search", json=body, timeout=settings.http_timeout_s)
    r.raise_for_status()
    best: dict[str, dict] = {}
    for f in r.json().get("features", []):
        orbit = f["id"].rsplit("_", 1)[-1]
        if orbit not in best or f["properties"].get("s5p:processing_mode") == "OFFL":
            best[orbit] = f
    return sorted(best.values(), key=lambda f: f["properties"].get("datetime", ""), reverse=True)[:MAX_ORBITS]


def _read_orbit(url: str, bbox):
    import fsspec
    import h5py

    w, s, e, n = bbox
    with fsspec.open(url, "rb", block_size=4 * 1024 * 1024) as fh, h5py.File(fh, "r") as h:
        P = h["PRODUCT"]
        lat = P["latitude"][0]
        lon = P["longitude"][0]
        inside = (lat >= s) & (lat < n) & (lon >= w) & (lon < e)
        rows = np.where(inside.any(axis=1))[0]
        if rows.size == 0:
            return None
        sl = slice(int(rows.min()), int(rows.max()) + 1)
        v = P["nitrogendioxide_tropospheric_column"]
        q = P["qa_value"]
        val = v[0, sl].astype(float)
        fill = v.attrs.get("_FillValue")
        if fill is not None:
            val[val == float(np.asarray(fill).ravel()[0])] = np.nan
        qa = q[0, sl].astype(float) * float(np.asarray(q.attrs.get("scale_factor", 1.0)).ravel()[0])
        return lat[sl], lon[sl], val * 1e6, qa  # mol/m2 -> umol/m2


def fetch_mean(bbox, days: int) -> tuple[np.ndarray, int]:
    """Gridded mean NO2 (umol/m2) over the last `days` days, plus the number of orbits used."""
    try:
        import fsspec  # noqa: F401
        import h5py  # noqa: F401
    except ImportError as e:
        raise No2Unavailable(f"h5py/fsspec not installed ({e.name}); pip install -r requirements-geo.txt") from e
    items = search(bbox, days)
    if not items:
        raise No2Unavailable("no Sentinel-5P NO2 granules found for this window")
    token = httpx.get(SAS, timeout=settings.http_timeout_s).json()["token"]
    rows, cols = no2.grid_shape(bbox)
    tot, cnt, used = np.zeros((rows, cols)), np.zeros((rows, cols)), 0
    for it in items:
        try:
            got = _read_orbit(f"{it['assets']['no2']['href']}?{token}", bbox)
        except Exception:  # noqa: BLE001 - one bad granule must not sink the whole window
            continue
        if got is None:
            continue
        t, c = no2.bin_orbit(*got[:3], got[3], bbox)
        tot += t
        cnt += c
        used += 1
    if used == 0:
        raise No2Unavailable("no readable granules")
    return no2.mean_field(tot, cnt), used
