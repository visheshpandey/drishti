"""Fire-to-city smoke attribution.

For every satellite fire detection f and every ensemble trajectory m we ask:
"was the air that reaches the city at arrival time over this fire while it was
burning?" The answer is a soft score

    w(f, m) = max_{a in window(f)} exp(-d(f, p_m(a))^2 / (2 * sigma(a)^2))

where p_m(a) is the parcel position `a` hours before arrival, window(f) is the
period the fire was likely emitting (detection time -2 h .. +4 h), and sigma(a)
is a plume half-width that grows with transport age. Each fire's influence is

    I(f) = FRP(f) * mean_m w(f, m) * exp(-a_f / tau)

FRP (fire radiative power, MW) is proportional to biomass burning rate
(Wooster et al. 2005), and the exp(-a/tau) term stands in for dilution and
deposition along the path. Influences are then grouped by district.

The absolute share of city PM2.5 that comes from fires is estimated separately
(`estimate_fire_share`) by regressing daily PM2.5 on the daily fire-influence
index, so the engine never invents a percentage it cannot support.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

import numpy as np
from scipy.optimize import nnls

from ..geo import haversine_km
from ..regions import nearest_district
from . import emissions
from .trajectory import Trajectory

SIGMA0_KM = 8.0  # plume half-width at the source (VIIRS pixel 375 m + local mixing)
SIGMA_GROWTH_KM_H = 1.5  # lateral spread per hour of transport
TAU_H = 48.0  # e-folding time for dilution + deposition of smoke PM2.5
EMIT_BEFORE_H = 2.0  # fire assumed burning this long before detection
EMIT_AFTER_H = 4.0  # ...and this long after (rice-residue fires last a few hours)
HIT_THRESHOLD = float(np.exp(-2.0))  # within 2 sigma


@dataclass
class Fire:
    lat: float
    lon: float
    age_h: float  # hours before city arrival time
    frp: float  # MW
    confidence: str = "n"
    satellite: str = ""
    acq: str = ""


def attribute(fires: list[Fire], trajs: list[Trajectory]) -> dict:
    if not fires or not trajs:
        return {"per_fire": np.zeros(len(fires)), "hit_rate": np.zeros(len(fires)), "transport_h": np.zeros(len(fires))}

    age = trajs[0].age_h  # (P,)
    T_lat = np.stack([t.lat for t in trajs])  # (M, P)
    T_lon = np.stack([t.lon for t in trajs])
    sigma = SIGMA0_KM + SIGMA_GROWTH_KM_H * age  # (P,)

    f_lat = np.array([f.lat for f in fires])
    f_lon = np.array([f.lon for f in fires])
    f_age = np.array([f.age_h for f in fires])
    f_frp = np.array([max(f.frp, 0.1) for f in fires])

    per_fire = np.zeros(len(fires))
    hit_rate = np.zeros(len(fires))
    transport_h = np.full(len(fires), np.nan)

    chunk = 512  # keeps memory ~ chunk*M*P*8 bytes
    for s in range(0, len(fires), chunk):
        sl = slice(s, s + chunk)
        d = haversine_km(f_lat[sl, None, None], f_lon[sl, None, None], T_lat[None], T_lon[None])  # (F, M, P)
        w = np.exp(-(d ** 2) / (2 * sigma[None, None, :] ** 2))
        lo = f_age[sl, None] - EMIT_AFTER_H
        hi = f_age[sl, None] + EMIT_BEFORE_H
        in_window = (age[None, :] >= lo) & (age[None, :] <= hi)  # (F, P)
        w = np.where(in_window[:, None, :], w, 0.0)
        best = w.max(axis=2)  # (F, M)
        best_idx = w.argmax(axis=2)
        mean_w = best.mean(axis=1)
        hit = (best >= HIT_THRESHOLD).mean(axis=1)
        a_best = age[best_idx]  # (F, M)
        a_mean = np.where(best.sum(1) > 0, (a_best * best).sum(1) / np.maximum(best.sum(1), 1e-12), np.nan)
        per_fire[sl] = f_frp[sl] * mean_w * np.exp(-np.nan_to_num(a_mean, nan=f_age[sl]) / TAU_H)
        hit_rate[sl] = hit
        transport_h[sl] = a_mean
    return {"per_fire": per_fire, "hit_rate": hit_rate, "transport_h": transport_h}


def assign_districts(fires: list[Fire]) -> tuple[list[str], dict[str, dict]]:
    """Cluster label for every fire (nearest district) plus per-label district metadata."""
    keys: list[str] = []
    meta: dict[str, dict] = {}
    for f in fires:
        nd = nearest_district(f.lat, f.lon)
        key = nd["label"] if nd["district"] else f"{round(f.lat * 4) / 4:.2f},{round(f.lon * 4) / 4:.2f}"
        keys.append(key)
        meta.setdefault(key, nd)
    return keys, meta


def cluster_by_district(fires: list[Fire], res: dict, top_k: int = 12, assigned=None) -> list[dict]:
    keys, meta = assigned if assigned is not None else assign_districts(fires)
    groups: dict[str, list[int]] = defaultdict(list)
    for i, key in enumerate(keys):
        groups[key].append(i)

    total = float(res["per_fire"].sum()) or 1.0
    out = []
    for key, idx in groups.items():
        idx_a = np.array(idx)
        infl = res["per_fire"][idx_a]
        frp = np.array([fires[i].frp for i in idx])
        wts = infl if infl.sum() > 0 else frp
        lat = float(np.average([fires[i].lat for i in idx], weights=wts))
        lon = float(np.average([fires[i].lon for i in idx], weights=wts))
        th = res["transport_h"][idx_a]
        out.append({
            "id": key.lower().replace(", ", "-").replace(" ", "-"),
            "label": key,
            "district": meta[key]["district"],
            "state": meta[key]["state"],
            "lat": round(lat, 4),
            "lon": round(lon, 4),
            "fire_count": len(idx),
            "total_frp_mw": round(float(frp.sum()), 1),
            "pm25_tonnes": emissions.pm25_tonnes_range(float(frp.sum())),
            "influence": round(float(infl.sum()), 3),
            "share_pct": round(100 * float(infl.sum()) / total, 1),
            "hit_rate": round(float(np.average(res["hit_rate"][idx_a], weights=np.maximum(frp, 1e-6))), 3),
            "mean_transport_h": round(float(np.nanmean(th)) if np.isfinite(th).any() else -1.0, 1),
        })
    out.sort(key=lambda c: c["influence"], reverse=True)
    return out[:top_k]


def fire_influence_index(per_fire: np.ndarray) -> float:
    """City-level daily index: total FRP-weighted, trajectory-matched influence (MW-equivalent)."""
    return float(per_fire.sum())


def estimate_fire_share(fii: list[float], pm: list[float], min_days: int = 5) -> dict:
    """Non-negative least squares PM = b0 + b1 * FII over recent days.

    b0 is the non-fire baseline, b1 * FII the fire-linked increment. Returns
    today's estimated share with R^2 so the UI can show (or hide) it honestly.
    """
    x = np.asarray(fii, float)
    y = np.asarray(pm, float)
    ok = np.isfinite(x) & np.isfinite(y)
    x, y = x[ok], y[ok]
    if len(x) < min_days or np.ptp(x) == 0:
        return {"reliable": False, "reason": f"need >= {min_days} days with varying fire influence", "n_days": int(len(x))}
    A = np.column_stack([np.ones_like(x), x])
    (b0, b1), _ = nnls(A, y)
    pred = b0 + b1 * x
    ss_res = float(((y - pred) ** 2).sum())
    ss_tot = float(((y - y.mean()) ** 2).sum()) or 1e-9
    r2 = 1 - ss_res / ss_tot
    today_share = float(np.clip(b1 * x[-1] / max(y[-1], 1e-6), 0, 1))
    reliable = r2 >= 0.3 and len(x) >= min_days
    return {
        "reliable": bool(reliable),
        "n_days": int(len(x)),
        "r2": round(r2, 3),
        "baseline_ugm3": round(float(b0), 1),
        "ugm3_per_unit_fii": round(float(b1), 5),
        "b1": float(b1),
        "today_share_pct": round(100 * today_share, 1),
        "today_fire_ugm3": round(float(b1 * x[-1]), 1),
        "reason": None if reliable else "weak statistical link (R^2 < 0.3); share not reported as a finding",
    }


def what_if(per_fire: np.ndarray, labels: list[str], fii_today: float, share: dict,
            reductions: dict[str, float], pm_today: float | None) -> dict:
    """Scale each district's fire influence by (1 - reduction/100) and re-estimate today's PM2.5.

    The fraction of today's fire influence that remains is applied to the day's FII, then the fitted
    slope converts the FII change to ug/m3. Without a reliable fit only the influence change is returned.
    """
    scale = np.array([1.0 - float(np.clip(reductions.get(l, 0.0), 0, 100)) / 100.0 for l in labels])         if len(labels) else np.zeros(0)
    old = float(per_fire.sum())
    new = float((per_fire * scale).sum()) if len(labels) else 0.0
    frac = new / old if old > 0 else 1.0
    fii_new = fii_today * frac
    out = {
        "reliable": bool(share.get("reliable")),
        "influence_change_pct": round(100 * (frac - 1.0), 1),
        "fii_before": round(fii_today, 3),
        "fii_after": round(fii_new, 3),
        "reason": None,
        "delta_pm25": None,
        "pm25_before": None,
        "pm25_after": None,
    }
    if not share.get("reliable"):
        out["reason"] = ("The statistical link between fire influence and PM2.5 is too weak to convert to ug/m3: "
                         + str(share.get("reason") or "unreliable fit") + ". Only the change in fire influence is shown.")
        return out
    delta = float(share["b1"]) * (fii_new - fii_today)
    out["delta_pm25"] = round(delta, 2)
    if pm_today is not None:
        out["pm25_before"] = round(pm_today, 1)
        out["pm25_after"] = round(max(pm_today + delta, 0.0), 1)
    return out
