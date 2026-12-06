"""Brick kilns on the air path.

Kilns are static point sources, so the fire machinery (emission window, FRP weight) does not apply. We keep the same
plume-corridor geometry: for kiln k and ensemble member m,

    w(k, m) = max_a exp(-d(k, p_m(a))^2 / (2 sigma(a)^2)),   sigma(a) = SIGMA0 + GROWTH * a

(a = hours before arrival), and a kiln is "on the air path" if at least 10% of members pass within 2 sigma of it.
The kiln weight is 1 (no FRP exists) times a type factor and the season flag.

This is a COUNT of kilns upwind, grouped by district. It is deliberately NOT converted to a share of PM2.5: no
emission inventory is attached to individual kilns, so any percentage would be invented.
"""
from __future__ import annotations

import csv
import gzip
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import air_trace as at
from .trajectory import Trajectory

DATA = Path(__file__).resolve().parents[2] / "data"
SEASON_MONTHS = frozenset({11, 12, 1, 2, 3, 4, 5, 6})  # Nov-Jun; kilns shut for the monsoon (Jul-Oct)
# ASSUMPTION (not a measured emission factor): zigzag kilns burn more cleanly than FCBK/CFCBK. Published
# comparisons report roughly 30-70% lower PM for zigzag; we use 0.6 as a middle value for ranking only.
TYPE_FACTOR = {"FCBK": 1.0, "CFCBK": 1.0, "Zigzag": 0.6}
ON_PATH_MIN_HIT = 0.1



@dataclass
class KilnSet:
    lat: np.ndarray
    lon: np.ndarray
    type: np.ndarray  # str
    district: np.ndarray  # str ("" if unknown)
    state: np.ndarray
    source: str
    demo: bool = False

    def __len__(self) -> int:
        return len(self.lat)


def load_kilns() -> KilnSet | None:
    """data/kilns.parquet (SentinelKilnDB, India) or its .csv.gz twin; None when neither file is present."""
    pq_path, csv_path = DATA / "kilns.parquet", DATA / "kilns.csv.gz"
    cols: dict[str, list] | None = None
    if pq_path.exists():
        try:
            import pyarrow.parquet as pq

            t = pq.read_table(pq_path)
            cols = {k: t.column(k).to_numpy(zero_copy_only=False) for k in t.column_names}
        except Exception:  # noqa: BLE001 - pyarrow absent or file unreadable: try the csv twin
            cols = None
    if cols is None and csv_path.exists():
        with gzip.open(csv_path, "rt", encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        cols = {k: [r[k] for r in rows] for k in (rows[0] if rows else {})}
    if not cols or "lat" not in cols:
        return None
    n = len(cols["lat"])
    return KilnSet(
        np.asarray(cols["lat"], float), np.asarray(cols["lon"], float),
        np.asarray(cols.get("type", ["FCBK"] * n), dtype=object),
        np.asarray(cols.get("district", [""] * n), dtype=object),
        np.asarray(cols.get("state", [""] * n), dtype=object),
        "SentinelKilnDB (Mondal et al., NeurIPS 2025 D&B; CC BY-NC 4.0)",
    )


def demo_kilns(seed: int = 7) -> KilnSet:
    """Small DEMO kiln set (NOT real kiln locations) so the feature works when the data file is absent."""
    from ..regions import DISTRICTS

    rng = np.random.default_rng(seed)
    pts = [d for d in DISTRICTS if d[1] in ("Punjab", "Haryana", "Uttar Pradesh", "Bihar")]
    lat, lon, typ, dist, st = [], [], [], [], []
    for name, state, la, lo in pts:
        for _ in range(int(rng.integers(3, 9))):
            lat.append(la + rng.normal(0, 0.12)); lon.append(lo + rng.normal(0, 0.12))
            typ.append(rng.choice(["FCBK", "Zigzag", "CFCBK"], p=[.5, .45, .05])); dist.append(name); st.append(state)
    return KilnSet(np.array(lat), np.array(lon), np.array(typ, dtype=object), np.array(dist, dtype=object),
                   np.array(st, dtype=object), "DEMO synthetic kilns (not real locations)", demo=True)


def in_season(month: int) -> bool:
    return month in SEASON_MONTHS


def score(kilns: KilnSet, trajs: list[Trajectory]) -> dict:
    """Per-kiln corridor weight and hit rate. Only kilns near some trajectory point are evaluated."""
    n = len(kilns)
    zero = {"weight": np.zeros(n), "hit_rate": np.zeros(n), "idx": np.array([], int)}
    if n == 0 or not trajs:
        return zero
    age = trajs[0].age_h
    T_lat = np.stack([t.lat for t in trajs])
    T_lon = np.stack([t.lon for t in trajs])
    sigma = at.SIGMA0_KM + at.SIGMA_GROWTH_KM_H * age
    pad = np.degrees(2.0 * sigma.max() / 6371.0) * 1.05  # 2 sigma at the oldest point, in degrees latitude
    cand = np.where((kilns.lat > T_lat.min() - pad) & (kilns.lat < T_lat.max() + pad)
                    & (kilns.lon > T_lon.min() - pad * 1.3) & (kilns.lon < T_lon.max() + pad * 1.3))[0]
    weight = np.zeros(n)
    hit_rate = np.zeros(n)
    tau = np.exp(-age / at.TAU_H)
    inv2s2 = (1.0 / (2 * sigma ** 2)).astype(np.float32)
    km_lat = np.float32(111.19)
    for s in range(0, len(cand), 1024):
        ix = cand[s:s + 1024]
        # equirectangular distance: <1% error at plume scales (<= ~150 km), 10x cheaper than haversine
        cosl = np.cos(np.radians(kilns.lat[ix]))[:, None, None].astype(np.float32)
        dy = (kilns.lat[ix, None, None] - T_lat[None]).astype(np.float32) * km_lat
        dx = (kilns.lon[ix, None, None] - T_lon[None]).astype(np.float32) * km_lat * cosl
        w = np.exp(-(dx * dx + dy * dy) * inv2s2[None, None, :])  # (K, M, P)
        weight[ix] = (w * tau[None, None, :]).max(axis=2).mean(axis=1)  # decayed with transport age like fire influence
        hit_rate[ix] = (w.max(axis=2) >= at.HIT_THRESHOLD).mean(axis=1)
    return {"weight": weight, "hit_rate": hit_rate, "idx": cand}


def summarize(kilns: KilnSet, res: dict, month: int, top_k: int = 8, max_features: int = 3000) -> dict:
    """On-path kilns by district + map GeoJSON. No PM2.5 percentage is ever produced here."""
    on = np.where(res["hit_rate"] >= ON_PATH_MIN_HIT)[0]
    season = in_season(month)
    factor = np.array([TYPE_FACTOR.get(t, 1.0) for t in kilns.type[on]]) if len(on) else np.array([])
    groups: dict[str, list[int]] = defaultdict(list)
    for j, i in enumerate(on):
        key = f"{kilns.district[i]}, {kilns.state[i]}" if kilns.district[i] else "Unassigned"
        groups[key].append(j)
    top = []
    for key, js in groups.items():
        ji = np.array(js)
        idx = on[ji]
        top.append({
            "label": key, "district": str(kilns.district[idx[0]]) or None, "state": str(kilns.state[idx[0]]) or None,
            "kilns_on_path": len(js),
            "weighted_kilns": round(float((factor[ji] * res["hit_rate"][idx]).sum()), 1),
            "by_type": {t: int((kilns.type[idx] == t).sum()) for t in sorted(set(kilns.type[idx]))},
            "lat": round(float(kilns.lat[idx].mean()), 3), "lon": round(float(kilns.lon[idx].mean()), 3),
        })
    top.sort(key=lambda c: c["weighted_kilns"], reverse=True)
    keep = on[np.argsort(-res["weight"][on])][:max_features] if len(on) else on
    feats = [{
        "type": "Feature",
        "properties": {"type": str(kilns.type[i]), "district": str(kilns.district[i]),
                       "hit_rate": round(float(res["hit_rate"][i]), 2), "weight": round(float(res["weight"][i]), 3)},
        "geometry": {"type": "Point", "coordinates": [round(float(kilns.lon[i]), 4), round(float(kilns.lat[i]), 4)]},
    } for i in keep]
    return {
        "available": True,
        "demo_set": kilns.demo,
        "source": kilns.source,
        "kilns_total": len(kilns),
        "kilns_on_path": int(len(on)),
        "season_active": season,
        "season_note": ("Operating season (Nov-Jun): kilns are expected to be firing."
                        if season else "Outside the Nov-Jun operating season: most kilns are shut for the monsoon, "
                                       "so the count shows where kilns stand, not active emission."),
        "top_districts": top[:top_k],
        "geojson": {"type": "FeatureCollection", "features": feats},
        "caveat": ("A count of kilns upwind, not a share of PM2.5. No per-kiln emission data exists; "
                   "type factors are ranking assumptions."),
    }


def unavailable(reason: str) -> dict:
    return {"available": False, "reason": reason, "kilns_on_path": 0, "top_districts": [],
            "geojson": {"type": "FeatureCollection", "features": []}}
