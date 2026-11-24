"""Sentinel-2 L2A and Landsat C2 L2 from Microsoft Planetary Computer (STAC, free, no key).

Heavy geospatial libraries are imported lazily so the API and demo mode run
without them. Install with:  pip install -r requirements-geo.txt

Scaling facts used here:
  * Sentinel-2 L2A: reflectance = DN / 10000, minus 0.1 for processing baseline
    >= 04.00 (Jan 2022 onwards, BOA_ADD_OFFSET = -1000).
  * SCL classes masked: 0 no-data, 1 saturated, 3 cloud shadow, 8/9 cloud,
    10 cirrus.
  * Landsat C2 L2 surface reflectance: DN * 0.0000275 - 0.2.
  * Landsat C2 L2 surface temperature (ST_B10 / lwir11): DN * 0.00341802 + 149.0 K.
  * Landsat QA_PIXEL bits masked: 1 dilated cloud, 2 cirrus, 3 cloud, 4 shadow.
"""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np

PC_STAC = "https://planetarycomputer.microsoft.com/api/stac/v1"
S2_BANDS = {"blue": "B02", "green": "B03", "red": "B04", "nir": "B08", "swir1": "B11", "swir2": "B12"}
S2_BAD_SCL = (0, 1, 3, 8, 9, 10)


class StacUnavailable(RuntimeError):
    pass


def _deps():
    try:
        import odc.stac  # noqa: F401
        import planetary_computer  # noqa: F401
        import pystac_client  # noqa: F401
    except ImportError as e:  # pragma: no cover - depends on optional install
        raise StacUnavailable(f"geospatial extras not installed ({e.name}); pip install -r requirements-geo.txt")
    import odc.stac
    import planetary_computer
    import pystac_client

    return odc.stac, planetary_computer, pystac_client


def _search(collection: str, bbox, start: date, end: date, cloud_lt: float, max_items: int, extra_query=None):
    odc_stac, pc, pystac_client = _deps()
    cat = pystac_client.Client.open(PC_STAC, modifier=pc.sign_inplace)
    query = {"eo:cloud_cover": {"lt": cloud_lt}}
    query.update(extra_query or {})
    items = list(cat.search(collections=[collection], bbox=list(bbox),
                            datetime=f"{start.isoformat()}/{end.isoformat()}", query=query).items())
    if not items:
        raise StacUnavailable(f"no {collection} scenes with cloud < {cloud_lt}% in {start}..{end}")
    items.sort(key=lambda it: it.properties.get("eo:cloud_cover", 100))
    return odc_stac, items[:max_items]


def sentinel2_composite(bbox, center: date, window_days: int = 30, res_deg: float = 0.0001,
                        cloud_lt: float = 30, max_items: int = 8) -> tuple[dict, list[str]]:
    """Cloud-masked median composite around `center`. Returns band dict (0..1 reflectance, NaN masked)."""
    odc_stac, items = _search("sentinel-2-l2a", bbox, center - timedelta(days=window_days // 2),
                              center + timedelta(days=window_days // 2), cloud_lt, max_items)
    ds = odc_stac.load(items, bands=[*S2_BANDS.values(), "SCL"], bbox=list(bbox), crs="EPSG:4326",
                       resolution=res_deg, groupby="solar_day", resampling={"SCL": "nearest", "*": "bilinear"})
    baselines = []
    for it in items:
        try:
            baselines.append(float(it.properties.get("s2:processing_baseline", "0")))
        except ValueError:
            baselines.append(0.0)
    offset = 0.1 if max(baselines) >= 4.0 else 0.0
    scl = ds["SCL"].values
    bad = np.isin(scl, S2_BAD_SCL)
    out = {}
    for name, band in S2_BANDS.items():
        v = ds[band].values.astype("float32") / 10000.0 - offset
        v[bad | (ds[band].values == 0)] = np.nan
        out[name] = np.nanmedian(v, axis=0)
    return out, [it.id for it in items]


def landsat_heat(bbox, year: int, season: str = "summer", res_deg: float = 0.0009,
                 cloud_lt: float = 20, max_items: int = 10) -> tuple[np.ndarray, np.ndarray, list[str]]:
    """Median LST (deg C) and NDVI for a season (summer = Apr-Jun, winter = Dec-Feb)."""
    if season == "summer":
        start, end = date(year, 4, 1), date(year, 6, 30)
    else:
        start, end = date(year - 1, 12, 1), date(year, 2, 28)
    odc_stac, items = _search("landsat-c2-l2", bbox, start, end, cloud_lt, max_items,
                              {"platform": {"in": ["landsat-8", "landsat-9"]}})
    ds = odc_stac.load(items, bands=["red", "nir08", "lwir11", "qa_pixel"], bbox=list(bbox), crs="EPSG:4326",
                       resolution=res_deg, groupby="solar_day", resampling={"qa_pixel": "nearest", "*": "bilinear"})
    qa = ds["qa_pixel"].values.astype("uint16")
    bad = ((qa >> 1) & 1) | ((qa >> 2) & 1) | ((qa >> 3) & 1) | ((qa >> 4) & 1)
    bad = bad.astype(bool) | (qa == 1)
    red = ds["red"].values * 0.0000275 - 0.2
    nir = ds["nir08"].values * 0.0000275 - 0.2
    lst = ds["lwir11"].values * 0.00341802 + 149.0 - 273.15
    for a in (red, nir, lst):
        a[bad] = np.nan
    lst[(lst < -20) | (lst > 75)] = np.nan
    with np.errstate(invalid="ignore", divide="ignore"):
        ndvi = (nir - red) / (nir + red)
    return np.nanmedian(lst, axis=0), np.nanmedian(ndvi, axis=0), [it.id for it in items]
