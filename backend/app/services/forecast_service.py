"""Smoke forecast orchestration: forecast winds + last-24h fires -> puff model -> per-city risk."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

from .. import cache
from ..config import settings
from ..connectors import firms, openaq, openmeteo
from ..demo import synthetic
from ..engines import air_trace as at
from ..engines import smoke_forecast as sf
from ..engines.trajectory import WindField, ensemble
from ..health import cigarettes_per_day
from ..models import SmokeForecastRequest
from ..regions import CITIES
from .common import Tracker

HISTORY_DAYS = 7
HOURS_BACK = 48
HIST_MEMBERS = 5  # lighter than Air Trace (9): history only sets the per-city reference scale
CACHE_TTL_S = 600  # 10 minutes
ENSEMBLE_PERTURB = [(0.85, -12.0), (1.15, 12.0)]
MAX_EXTRAPOLATION = 1.5  # PM2.5 increment shown only up to 1.5x the 7-day max FII
MIN_REF_FII = 1.0  # MW-equivalent; below this a city has no meaningful fire history to rate against

ASSUMPTIONS = [
    "Persistence: every fire detected in the last 24 h is assumed to keep burning for the next 24 h "
    "(grouped into 0.25 deg cells; strength = summed FRP). New fires and fires that go out are not predicted.",
    "Emissions follow a diurnal curve peaking 13:00-16:00 IST (Gaussian, sigma 2.5 h, 10% overnight floor).",
    "One puff per source per hour is advected with forecast 80 m winds; puff mass decays exp(-age/48 h); "
    "horizontal sigma = 8 km + 1.5 km/h x age (same constants as Air Trace).",
    "Smoke index is scaled by (mean forecast boundary-layer height / BLH at that hour), BLH clipped 200-3000 m: shallow night-time mixing concentrates smoke, deep afternoon mixing dilutes it. Normalising by the window mean keeps the index comparable with Air Trace's Fire Influence Index (the 1000 m / BLH form is used if no normalisation is applied).",
    "Risk bands compare the peak index with the city's 7-day maximum Fire Influence Index: "
    "low < 25%, moderate 25-60%, high > 60%.",
    "PM2.5 increment is shown only where Air Trace's recent fire-share regression is reliable (R^2 >= 0.3).",
    "Estimate, not an official forecast.",
]


def _wind_field(w: dict) -> WindField:
    times_h = np.array([datetime.fromisoformat(t).timestamp() / 3600 for t in w["times"]])
    return WindField.from_speed_dir(times_h, w["lats"], w["lons"], np.array(w["speed_kmh"]), np.array(w["direction_deg"]))


def _perturbed(w: WindField, scale: float, rotate_deg: float) -> WindField:
    r = np.radians(rotate_deg)
    return WindField(w.times_h, w.lats, w.lons, scale * (w.u * np.cos(r) - w.v * np.sin(r)),
                     scale * (w.u * np.sin(r) + w.v * np.cos(r)))


def _fire_tuples(raw: list[dict], start: datetime, end: datetime) -> list[tuple[float, float, float]]:
    out = []
    for f in raw:
        t = datetime.fromisoformat(f["acq_datetime"])
        if start <= t <= end:
            out.append((f["latitude"], f["longitude"], f["frp"]))
    return out


def _history_fii(wind: WindField, fires_raw: list[dict], city, now: datetime) -> tuple[list[float], list[str]]:
    """Daily Fire Influence Index for the last 7 days (same engine call pattern as Air Trace)."""
    fii, days = [], []
    for k in range(HISTORY_DAYS - 1, -1, -1):
        a_k = now - timedelta(days=k)
        fires = []
        for f in fires_raw:
            age = (a_k - datetime.fromisoformat(f["acq_datetime"])).total_seconds() / 3600
            if -at.EMIT_AFTER_H <= age <= HOURS_BACK + at.EMIT_BEFORE_H:
                fires.append(at.Fire(f["latitude"], f["longitude"], age, f["frp"]))
        trajs = ensemble(wind, city.lat, city.lon, a_k.timestamp() / 3600, HOURS_BACK, members=HIST_MEMBERS)
        fii.append(at.fire_influence_index(at.attribute(fires, trajs)["per_fire"]))
        days.append((a_k + timedelta(hours=5.5)).date().isoformat())
    return fii, days


def _pm_share(tr: Tracker, city, fii: list[float], days: list[str], seed: int) -> dict:
    d0 = datetime.fromisoformat(days[0]).date()
    d1 = datetime.fromisoformat(days[-1]).date()

    def pm_live():
        try:
            return openaq.fetch_pm25_daily(city.lat, city.lon, d0, d1)
        except Exception:  # noqa: BLE001
            return openmeteo.fetch_pm25_daily(city.lat, city.lon, d0, d1)

    pm_series = tr.fetch("PM2.5 (OpenAQ observed, else CAMS)", pm_live,
                         lambda: synthetic.demo_pm25_series(fii, days, seed=seed))
    by_day = {p["date"]: p["pm25"] for p in pm_series}
    return at.estimate_fire_share(fii, [by_day.get(d, float("nan")) for d in days])


def run(req: SmokeForecastRequest) -> dict:
    ids = req.cities or list(CITIES)
    unknown = [c for c in ids if c not in CITIES]
    if unknown:
        raise HTTPException(404, f"unknown city '{unknown[0]}'. Options: {', '.join(CITIES)}")
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    ck = ("smoke-forecast", "v6", settings.mode, now.isoformat(), req.hours_ahead, sorted(ids))
    hit = cache.get(cache.make_key(*ck))
    if hit is not None:
        return hit
    result = _compute(req, ids, now)
    result = jsonable_encoder(result)
    cache.put(cache.make_key(*ck), result, CACHE_TTL_S)
    return result


def _compute(req: SmokeForecastRequest, ids: list[str], now: datetime) -> dict:
    tr = Tracker()
    hours = req.hours_ahead
    groups: dict[tuple, list] = {}
    for cid in ids:
        groups.setdefault(CITIES[cid].fire_bbox, []).append(CITIES[cid])

    t0_h = now.timestamp() / 3600
    t_hist0 = now - timedelta(hours=HOURS_BACK + 24 * (HISTORY_DAYS - 1) + 6)
    out_cities: list[dict] = []
    puff_acc: dict[int, list] = {}
    n_sources = 0
    all_frp = 0.0
    share_cache: dict[str, dict] = {}

    for bbox, cs in groups.items():
        rep = cs[0]
        fc_raw = tr.fetch(
            "Forecast winds + boundary layer (Open-Meteo)",
            lambda: openmeteo.fetch_wind_forecast(bbox, hours),
            lambda: {**synthetic.demo_wind(rep, now + timedelta(hours=54), 60, regime_seed=1, base_dir=318.0),
                     "blh_m": synthetic.demo_blh(rep, now - timedelta(hours=12), 72)},
            detail="80 m winds + boundary_layer_height, 0.5 deg grid, forecast_days=3",
        )
        wind_hist_raw = tr.fetch(
            "Analysis winds for history (Open-Meteo)",
            lambda: openmeteo.fetch_wind_grid(bbox, t_hist0, now + timedelta(hours=1), 0.5, 80),
            lambda: synthetic.demo_wind(rep, now, int((now - t_hist0).total_seconds() / 3600), base_dir=318.0),
            detail="80 m winds, last 7 days",
        )
        fires_raw = tr.fetch(
            "Active fires (NASA FIRMS VIIRS)",
            lambda: firms.fetch_fires(bbox, t_hist0.date(), (now.date() - t_hist0.date()).days + 1),
            lambda: synthetic.demo_fires(now, days=HISTORY_DAYS + 1),
            can_live=bool(settings.firms_map_key),
            detail=", ".join(settings.firms_sources),
        )
        wind = _wind_field(fc_raw)
        blh = np.array(fc_raw["blh_m"]) if fc_raw.get("blh_m") is not None else None
        wind_hist = _wind_field(wind_hist_raw)

        fires24 = _fire_tuples(fires_raw, now - timedelta(hours=24), now)
        src = sf.group_sources(fires24)
        n_sources += len(src)
        all_frp += float(src.strength.sum()) if len(src) else 0.0
        pts = [sf.CityPoint(c.id, c.lat, c.lon) for c in cs]
        res = sf.simulate(wind, src, pts, t0_h, hours, blh, normalise_blh=True)
        # wind-uncertainty members (speed x0.85 / x1.15 with -12 / +12 deg veer, as in Air Trace's ensemble);
        # the index is the 3-member mean, the animated cloud is the central member
        for sc, rot in ENSEMBLE_PERTURB:
            r2 = sf.simulate(_perturbed(wind, sc, rot), src, pts, t0_h, hours, blh, normalise_blh=True, thin_cells=0)
            for cid in res["index"]:
                res["index"][cid] = res["index"][cid] + r2["index"][cid]
        for cid in res["index"]:
            res["index"][cid] = res["index"][cid] / (1 + len(ENSEMBLE_PERTURB))
        for j, p in enumerate(res["puffs_by_hour"]):
            # puffs of different bbox groups are merged per hour
            puff_acc.setdefault(j, []).extend(p)

        for c in cs:
            fii, days = _history_fii(wind_hist, fires_raw, c, now)
            ref = max(fii) if fii and max(fii) >= MIN_REF_FII else None  # too little fire history to calibrate
            share = share_cache[c.id] = _pm_share(tr, c, fii, days, seed=now.date().toordinal())
            peak_idx = float(np.max(res["index"][c.id]))
            b1 = share.get("ugm3_per_unit_fii") if (share.get("reliable") and ref is not None) else None
            out_of_range = b1 is not None and peak_idx > MAX_EXTRAPOLATION * ref
            if out_of_range:
                b1 = None  # do not extrapolate the regression far beyond the fire influence it was fitted on
            series = []
            for j, t_h in enumerate(res["t_h"]):
                idx = float(res["index"][c.id][j])
                row = {"t": datetime.fromtimestamp(t_h * 3600, tz=timezone.utc).isoformat(), "index": round(idx, 3),
                       "risk": sf.risk_band(idx, ref)}
                if b1 is not None:
                    row["pm25_increment"] = round(float(b1) * idx, 1)
                series.append(row)
            arr = res["index"][c.id]
            pk = int(np.argmax(arr))
            peak = series[pk]
            entry = {
                "id": c.id, "name": c.name, "lat": c.lat, "lon": c.lon,
                "series": series, "peak_t": peak["t"], "peak_index": peak["index"], "peak_risk": peak["risk"],
                "reference_fii_7d_max": round(float(ref), 3) if ref is not None else None,
                "peak_pct_of_ref": round(100 * peak["index"] / ref, 1) if ref else None,
                "pm25_available": b1 is not None,
            }
            if b1 is not None:
                inc = peak["pm25_increment"]
                entry["peak_pm25_increment"] = inc
                entry["peak_cigarettes"] = round(cigarettes_per_day(inc), 2)
            else:
                entry["pm25_note"] = (
                    f"forecast index exceeds {MAX_EXTRAPOLATION}x the 7-day maximum the PM2.5 fit was calibrated on"
                    if out_of_range else (share.get("reason") if not share.get("reliable") else None)
                    or "no reliable fire-share fit")
            out_cities.append(entry)

    rank = {"high": 0, "moderate": 1, "low": 2, "unrated": 3}
    out_cities.sort(key=lambda c: (rank[c["peak_risk"]], -(c["peak_pct_of_ref"] or 0)))
    t_grid = [datetime.fromtimestamp((t0_h + j) * 3600, tz=timezone.utc) for j in range(hours + 1)]
    puffs_by_hour = []
    for j, t in enumerate(t_grid):
        cells = sorted(puff_acc.get(j, []), key=lambda p: -p[2])[:260]
        puffs_by_hour.append({"h": j, "t": t.isoformat(), "puffs": cells})
    return {
        "generated_for": now,
        "hours_ahead": hours,
        "cities": out_cities,
        "puffs_by_hour": puffs_by_hour,
        "sources": {"count": n_sources, "total_frp_mw": round(all_frp, 1)},
        "assumptions": ASSUMPTIONS,
        "provenance": _dedupe(tr.provenance()),
    }


def _dedupe(prov):
    seen, uniq = set(), []
    for s in prov.sources:
        k = (s["name"], s["mode"])
        if k not in seen:
            seen.add(k)
            uniq.append(s)
    prov.sources = uniq
    prov.notes = list(dict.fromkeys(prov.notes))
    return prov
