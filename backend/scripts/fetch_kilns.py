"""Build backend/data/kilns.parquet from SentinelKilnDB (Mondal et al., NeurIPS 2025 D&B; CC BY-NC 4.0).

Reads ONLY the label columns of the three HF parquet files via HTTP range requests (the 3.7 GB of image bytes
are never downloaded). Each label is an oriented box in a 128x128 px, 10 m/px Sentinel-2 patch whose centre is
encoded in the file name (lat_lon.png). Kiln centre = patch centre + offset of the box centroid. Patches overlap by
30 px so the same kiln can appear twice: detections within 60 m are merged.

    python scripts/fetch_kilns.py            # writes data/kilns.parquet (India only)
Columns: lat, lon, type (FCBK|CFCBK|Zigzag), source, district, state.
"""
from __future__ import annotations

import sys
from pathlib import Path

import fsspec
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

BASE = "https://huggingface.co/datasets/SustainabilityLabIITGN/SentinelKilnDB/resolve/main/{s}/{s}.parquet"
PATCH_M = 128 * 10.0
TYPES = {"0": "CFCBK", "1": "FCBK", "2": "Zigzag"}  # class order as listed in the dataset card (assumption)
INDIA = (68.0, 6.5, 97.5, 37.1)  # w, s, e, n; coarse box, Pakistan/Bangladesh overlap is trimmed by district check
OUT = Path(__file__).resolve().parents[1] / "data" / "kilns.parquet"


def tag_india(df: pd.DataFrame) -> pd.DataFrame:
    """Keep only kilns inside a Census-2011 district polygon (drops Pakistan/Bangladesh/Nepal) and add district/state."""
    import json

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from app.geo import point_in_polygon

    gj = json.loads((OUT.parent / "districts.geojson").read_text(encoding="utf-8"))
    polys = []  # (bbox, ring, name, state)
    for ft in gj["features"]:
        g = ft["geometry"]
        parts = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        for poly in parts:
            ring = np.array(poly[0])
            polys.append(((ring[:, 0].min(), ring[:, 1].min(), ring[:, 0].max(), ring[:, 1].max()), poly[0],
                          ft["properties"]["name"], ft["properties"]["state"]))
    dist, state = [], []
    for la, lo in zip(df.lat.values, df.lon.values):
        hit = next(((n, s) for (b, r, n, s) in polys if b[0] <= lo <= b[2] and b[1] <= la <= b[3]
                    and point_in_polygon(la, lo, r)), (None, None))
        dist.append(hit[0]); state.append(hit[1])
    df = df.assign(district=dist, state=state)
    return df[df.district.notna()].reset_index(drop=True)


def main() -> None:
    rows = []
    for split in ("train", "val", "test"):
        with fsspec.open(BASE.format(s=split), "rb") as f:
            t = pq.ParquetFile(f).read(columns=["image_name", "yolo_obb_label"]).to_pandas()
        for name, labs in zip(t.image_name, t.yolo_obb_label):
            if len(labs) == 0:
                continue
            lat_c, lon_c = (float(x) for x in name.removesuffix(".png").split("_")[:2])
            for lab in labs:
                p = lab.split()
                v = np.array(p[1:9], float)
                cx, cy = v[0::2].mean(), v[1::2].mean()
                lat = lat_c - (cy - 0.5) * PATCH_M / 111_320.0
                lon = lon_c + (cx - 0.5) * PATCH_M / (111_320.0 * np.cos(np.radians(lat_c)))
                rows.append((lat, lon, TYPES.get(p[0], "unknown"), f"SentinelKilnDB/{split}"))
        print(split, len(rows), file=sys.stderr)
    df = pd.DataFrame(rows, columns=["lat", "lon", "type", "source"])
    # merge duplicates from overlapping patches (~60 m grid cell)
    df["_k"] = list(zip((df.lat / 0.00055).round().astype(int), (df.lon / 0.00055).round().astype(int)))
    df = df.drop_duplicates("_k").drop(columns="_k")
    w, s, e, n = INDIA
    df = df[(df.lon >= w) & (df.lon <= e) & (df.lat >= s) & (df.lat <= n)].reset_index(drop=True)
    df = tag_india(df)
    OUT.parent.mkdir(exist_ok=True)
    df.to_parquet(OUT, index=False)
    df.to_csv(OUT.with_suffix(".csv.gz"), index=False)  # stdlib-readable fallback when pyarrow is absent
    print(f"{len(df)} kilns -> {OUT} ({OUT.stat().st_size/1e6:.1f} MB)\n{df.type.value_counts()}")


if __name__ == "__main__":
    main()
