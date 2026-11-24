"""Crop WorldPop 2020 population to each Drishti city bbox and save a 500 m grid to data/pop/<city>.npz.

    pip install rasterio                       # requirements-geo.txt
    python scripts/fetch_population.py         # 1 km Aggregated raster (19 MB), 1 km cells split into 4 x 500 m
    python scripts/fetch_population.py --full  # 100 m constrained raster (531 MB download), summed to 500 m

Source: WorldPop (www.worldpop.org), Global 2000-2020 population counts, India, licence CC BY 4.0.
  1 km:  .../Global_2000_2020_1km/2020/IND/ind_ppp_2020_1km_Aggregated.tif
  100 m: .../Global_2000_2020_Constrained/2020/BSGM/IND/ind_ppp_2020_constrained.tif
The server does not support HTTP range requests, so the whole file is downloaded once into data/raw/.
The 1 km mode spreads each cell's people evenly over four 500 m cells: it keeps totals but not within-cell detail.
"""
from __future__ import annotations

import argparse
import sys
import urllib.request
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.regions import CITIES  # noqa: E402

WP = "https://data.worldpop.org/GIS/Population/"
FILES = {
    False: ("ind_ppp_2020_1km_Aggregated.tif", WP + "Global_2000_2020_1km/2020/IND/ind_ppp_2020_1km_Aggregated.tif"),
    True: ("ind_ppp_2020_constrained.tif", WP + "Global_2000_2020_Constrained/2020/BSGM/IND/ind_ppp_2020_constrained.tif"),
}
CELL_DEG = 0.5 / 111.32  # ~500 m in latitude; longitude spacing is corrected per city


def main() -> None:
    import rasterio
    from rasterio.windows import from_bounds

    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true")
    a = ap.parse_args()
    name, url = FILES[a.full]
    raw = ROOT / "data" / "raw" / name
    raw.parent.mkdir(parents=True, exist_ok=True)
    if not raw.exists():
        print("downloading", url, file=sys.stderr)
        urllib.request.urlretrieve(url, raw)
    out_dir = ROOT / "data" / "pop"
    out_dir.mkdir(parents=True, exist_ok=True)
    with rasterio.open(raw) as ds:
        for c in CITIES.values():
            w, s, e, n = c.bbox
            win = from_bounds(w, s, e, n, ds.transform)
            arr = ds.read(1, window=win, masked=True).filled(0).astype("float64")
            arr = np.where(np.isfinite(arr) & (arr > 0), arr, 0.0)
            res_km = ds.res[1] * 111.32
            if not a.full:  # 1 km -> 500 m by splitting each cell into 4 equal parts
                arr = np.kron(arr, np.ones((2, 2))) / 4.0
                res_km /= 2
            f = max(1, int(round(0.5 / res_km)))
            if f > 1:  # 100 m -> 500 m by summing blocks
                h, wd = (arr.shape[0] // f) * f, (arr.shape[1] // f) * f
                arr = arr[:h, :wd].reshape(h // f, f, wd // f, f).sum(axis=(1, 3))
            ny, nx = arr.shape
            lats = n - (np.arange(ny) + 0.5) * (n - s) / ny
            lons = w + (np.arange(nx) + 0.5) * (e - w) / nx
            np.savez_compressed(out_dir / f"{c.id}.npz", pop=arr.astype("float32"), lats=lats, lons=lons,
                                source=f"WorldPop 2020 {'100 m constrained' if a.full else '1 km aggregated'} (CC BY 4.0)")
            print(f"{c.id}: {ny}x{nx} cells, {arr.sum():,.0f} people in bbox")


if __name__ == "__main__":
    main()
