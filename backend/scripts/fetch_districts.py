"""Download India district boundaries (datameet/maps, Census 2011, MIT licence) and write data/districts.geojson.

    pip install pyshp
    python scripts/fetch_districts.py

Source: https://github.com/datameet/maps (Districts/Census_2011/2011_Dist.*), MIT licence.
NOTE: Census-2011 boundaries (641 districts). India now has ~742 districts; newer districts are merged into
their 2011 parents. Boundaries are simplified (Douglas-Peucker, 0.01 deg) and are not an official map.
"""
from __future__ import annotations

import json
import sys
import tempfile
import urllib.request
from pathlib import Path

import numpy as np

BASE = "https://raw.githubusercontent.com/datameet/maps/master/Districts/Census_2011/2011_Dist."
OUT = Path(__file__).resolve().parents[1] / "data" / "districts.geojson"
TOL = 0.01
MIN_PART_AREA = 0.004  # sq deg; drops tiny islands unless it is the district's largest part


def rdp(pts: np.ndarray, tol: float) -> np.ndarray:
    """Iterative Douglas-Peucker."""
    n = len(pts)
    if n < 4:
        return pts
    keep = np.zeros(n, bool)
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        a, b = stack.pop()
        if b <= a + 1:
            continue
        p, q = pts[a], pts[b]
        seg = pts[a + 1:b]
        d = q - p
        norm = np.hypot(*d)
        if norm == 0:
            dist = np.hypot(*(seg - p).T)
        else:
            dist = np.abs(d[0] * (seg[:, 1] - p[1]) - d[1] * (seg[:, 0] - p[0])) / norm
        i = int(np.argmax(dist))
        if dist[i] > tol:
            k = a + 1 + i
            keep[k] = True
            stack += [(a, k), (k, b)]
    return pts[keep]


def ring_area_centroid(r: np.ndarray) -> tuple[float, float, float]:
    x, y = r[:, 0], r[:, 1]
    x1, y1 = np.roll(x, -1), np.roll(y, -1)
    cr = x * y1 - x1 * y
    a = cr.sum() / 2
    if abs(a) < 1e-12:
        return 0.0, float(x.mean()), float(y.mean())
    return a, float(((x + x1) * cr).sum() / (6 * a)), float(((y + y1) * cr).sum() / (6 * a))


def main() -> None:
    import shapefile  # pyshp

    tmp = Path(tempfile.mkdtemp(prefix="districts-"))
    for ext in ("shp", "shx", "dbf"):
        print("downloading", ext, file=sys.stderr)
        urllib.request.urlretrieve(BASE + ext, tmp / f"d.{ext}")
    rd = shapefile.Reader(str(tmp / "d"))
    feats = []
    for sr in rd.iterShapeRecords():
        rec = sr.record.as_dict()
        pts = np.array(sr.shape.points, float)
        parts = list(sr.shape.parts) + [len(pts)]
        rings = []
        for a, b in zip(parts[:-1], parts[1:]):
            r = pts[a:b]
            ar, cx, cy = ring_area_centroid(r)
            rings.append((ar, cx, cy, r))
        outer = [x for x in rings if x[0] < 0]  # shapefile exterior rings are clockwise (negative area)
        if not outer:
            outer = rings
        outer.sort(key=lambda x: -abs(x[0]))
        big = abs(outer[0][0])
        polys = []
        for ar, _, _, r in outer:
            if abs(ar) < MIN_PART_AREA and abs(ar) != big:
                continue
            s = rdp(r, TOL)
            if len(s) < 4:
                continue
            s = s[::-1] if ring_area_centroid(s)[0] < 0 else s  # GeoJSON exterior = counter-clockwise
            polys.append([[[round(float(x), 3), round(float(y), 3)] for x, y in s]])
        if not polys:
            continue
        feats.append({
            "type": "Feature",
            "properties": {"id": str(rec["censuscode"]), "name": str(rec["DISTRICT"]).title(),
                           "state": str(rec["ST_NM"]).title(),
                           "lon": round(outer[0][1], 3), "lat": round(outer[0][2], 3)},
            "geometry": {"type": "MultiPolygon", "coordinates": polys},
        })
    OUT.parent.mkdir(parents=True, exist_ok=True)
    fc = {"type": "FeatureCollection",
          "name": "India districts (Census 2011), simplified",
          "source": "datameet/maps, MIT licence, https://github.com/datameet/maps",
          "features": feats}
    OUT.write_text(json.dumps(fc, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {OUT} ({len(feats)} districts, {OUT.stat().st_size / 1e6:.2f} MB)")


if __name__ == "__main__":
    main()
