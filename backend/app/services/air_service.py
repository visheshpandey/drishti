"""Air Trace orchestration: fires + winds -> ensemble trajectories -> attribution -> PM2.5 link."""
from __future__ import annotations

import threading
from collections import OrderedDict
from datetime import datetime, timedelta, timezone

import numpy as np
from fastapi import HTTPException

from ..config import settings
from ..connectors import firms, openaq, openmeteo
from ..demo import synthetic
from ..engines import air_trace as at
from ..engines.trajectory import WindField, ensemble, to_geojson
from ..health import health_fields
from ..engines import emissions
from ..models import AirTraceRequest, WhatIfRequest
from ..regions import CITIES
from .common import Tracker
from .kiln_service import air_path_kilns

HISTORY_DAYS = 7


def _wind_field(w: dict) -> WindField:
    times_h = np.array([datetime.fromisoformat(t).timestamp() / 3600 for t in w["times"]])
    return WindField.from_speed_dir(times_h, w["lats"], w["lons"], np.array(w["speed_kmh"]), np.array(w["direction_deg"]))


def _to_fires(raw: list[dict], arrival: datetime, max_age_h: float) -> list[at.Fire]:
    out = []
    for f in raw:
        t = datetime.fromisoformat(f["acq_datetime"])
        age = (arrival - t).total_seconds() / 3600
        if -at.EMIT_AFTER_H <= age <= max_age_h:
            out.append(at.Fire(f["latitude"], f["longitude"], age, f["frp"], f.get("confidence", "n"),
                               f.get("satellite", ""), f["acq_datetime"]))
    return out


# In-process LRU of the expensive part of a run, so what-if sliders do not recompute trajectories.
_CACHE: "OrderedDict[tuple, dict]" = OrderedDict()
_CACHE_MAX = 16
_LOCK = threading.Lock()


def _arrival(req) -> datetime:
    a = (req.arrival or (datetime.now(timezone.utc) - timedelta(hours=2))).astimezone(timezone.utc)
    return a.replace(minute=0, second=0, microsecond=0)


def _key(req, arrival: datetime) -> tuple:
    return (req.city, arrival.isoformat(), req.hours_back, req.members, req.height_m)


def _nan_none(v: float):
    return None if v is None or not np.isfinite(v) else float(v)


def run(req: AirTraceRequest) -> dict:
    city = CITIES.get(req.city)
    if not city:
        raise HTTPException(404, f"unknown city '{req.city}'. Options: {', '.join(CITIES)}")
    arrival = _arrival(req)
    span_h = req.hours_back + 24 * (HISTORY_DAYS - 1) + 6
    t_start = arrival - timedelta(hours=span_h)
    tr = Tracker()

    wind_raw = tr.fetch(
        "Winds (Open-Meteo)",
        lambda: openmeteo.fetch_wind_grid(city.fire_bbox, t_start, arrival + timedelta(hours=1), 0.5, req.height_m),
        lambda: synthetic.demo_wind(city, arrival, span_h),
        detail=f"{req.height_m} m winds on a 0.5 deg grid",
    )
    fires_raw = tr.fetch(
        "Active fires (NASA FIRMS VIIRS)",
        lambda: firms.fetch_fires(city.fire_bbox, t_start.date(), (arrival.date() - t_start.date()).days + 1),
        lambda: synthetic.demo_fires(arrival, days=HISTORY_DAYS + 3),
        can_live=bool(settings.firms_map_key),
        detail=", ".join(settings.firms_sources),
    )
    wind = _wind_field(wind_raw)
    t_arr_h = arrival.timestamp() / 3600

    # ---- today's full ensemble
    trajs = ensemble(wind, city.lat, city.lon, t_arr_h, req.hours_back, req.members)
    fires = _to_fires(fires_raw, arrival, req.hours_back + at.EMIT_BEFORE_H)
    res = at.attribute(fires, trajs)
    assigned = at.assign_districts(fires)
    clusters = at.cluster_by_district(fires, res, assigned=assigned)

    # ---- daily history (lighter 9-member ensemble) for the PM2.5 regression
    days, fii = [], []
    for k in range(HISTORY_DAYS - 1, -1, -1):
        a_k = arrival - timedelta(days=k)
        f_k = _to_fires(fires_raw, a_k, req.hours_back + at.EMIT_BEFORE_H)
        t_k = ensemble(wind, city.lat, city.lon, a_k.timestamp() / 3600, req.hours_back, members=9)
        fii.append(at.fire_influence_index(at.attribute(f_k, t_k)["per_fire"]))
        days.append((a_k + timedelta(hours=5.5)).date().isoformat())

    d0 = datetime.fromisoformat(days[0]).date()
    d1 = datetime.fromisoformat(days[-1]).date()

    def pm_live():
        try:
            return openaq.fetch_pm25_daily(city.lat, city.lon, d0, d1)
        except Exception:  # noqa: BLE001
            return openmeteo.fetch_pm25_daily(city.lat, city.lon, d0, d1)

    pm_series = tr.fetch("PM2.5 (OpenAQ observed, else CAMS)", pm_live,
                         lambda: synthetic.demo_pm25_series(fii, days, seed=arrival.date().toordinal()))
    pm_by_day = {p["date"]: p["pm25"] for p in pm_series}
    pm_aligned = [pm_by_day.get(d, float("nan")) for d in days]
    share = at.estimate_fire_share(fii, pm_aligned)

    # ---- GeoJSON for the map
    max_infl = float(res["per_fire"].max()) if len(fires) else 1.0
    fire_feats = []
    order = np.argsort(-res["per_fire"]) if len(fires) else []
    for i in list(order)[:4000]:
        f = fires[i]
        fire_feats.append({
            "type": "Feature",
            "properties": {"frp": round(f.frp, 1), "age_h": round(f.age_h, 1), "acq": f.acq, "sat": f.satellite,
                           "influence": round(float(res["per_fire"][i]), 4),
                           "influence_norm": round(float(res["per_fire"][i]) / (max_infl or 1), 4),
                           "hit_rate": round(float(res["hit_rate"][i]), 2),
                           "cluster": assigned[0][i]},
            "geometry": {"type": "Point", "coordinates": [round(f.lon, 4), round(f.lat, 4)]},
        })

    central = trajs[13] if len(trajs) == 27 else trajs[0]
    path_km = float(np.sum(np.hypot(np.diff(central.lat) * 111.0,
                                    np.diff(central.lon) * 111.0 * np.cos(np.radians(central.lat[:-1])))))
    contributing = int((res["hit_rate"] > 0.1).sum()) if len(fires) else 0
    pm_vals = [v for v in pm_aligned if np.isfinite(v)]
    pm_today = float(pm_aligned[-1]) if np.isfinite(pm_aligned[-1]) else (pm_vals[-1] if pm_vals else None)
    if share.get("reliable"):
        share["today_fire_health"] = health_fields(share["today_fire_ugm3"])
    summary = {
        "pm25_today": None if pm_today is None else round(pm_today, 1),
        "pm25_today_health": None if pm_today is None else health_fields(pm_today),
        "pm25_emitted_tonnes": emissions.pm25_tonnes_range(float(sum(f.frp for f in fires))),
        "fires_in_window": len(fires),
        "fires_on_path": contributing,
        "total_frp_mw": round(float(sum(f.frp for f in fires)), 1),
        "fire_influence_index": round(fii[-1], 2),
        "top_source": clusters[0]["label"] if clusters else None,
        "top3_share_pct": round(sum(c["share_pct"] for c in clusters[:3]), 1),
        "central_path_km": round(path_km, 0),
        "mean_transport_speed_kmh": round(path_km / req.hours_back, 1),
        "fire_share": {k: v for k, v in share.items() if k != "b1"},
        "interpretation": _interpret(clusters, share, contributing),
    }
    kilns = air_path_kilns(trajs, arrival, tr.notes)
    provenance = tr.provenance()
    with _LOCK:
        _CACHE[_key(req, arrival)] = {
            "per_fire": res["per_fire"], "labels": assigned[0], "fii_today": fii[-1], "share": share,
            "pm_today": pm_today, "provenance": provenance,
            "city": {"id": city.id, "name": city.name, "lat": city.lat, "lon": city.lon},
        }
        _CACHE.move_to_end(_key(req, arrival))
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)
    return {
        "city": {"id": city.id, "name": city.name, "lat": city.lat, "lon": city.lon},
        "arrival": arrival,
        "trajectories": to_geojson(trajs, arrival.isoformat()),
        "fires": {"type": "FeatureCollection", "features": fire_feats},
        "clusters": clusters,
        "summary": summary,
        "kilns": kilns,
        "pm25": {"days": days, "pm25": [_nan_none(v) for v in pm_aligned], "fii": [round(x, 3) for x in fii],
                 "health": [None if not np.isfinite(v) else health_fields(v) for v in pm_aligned]},
        "provenance": provenance,
    }


def what_if(req: WhatIfRequest) -> dict:
    if req.city not in CITIES:
        raise HTTPException(404, f"unknown city '{req.city}'. Options: {', '.join(CITIES)}")
    arrival = _arrival(req)
    key = _key(req, arrival)
    with _LOCK:
        c = _CACHE.get(key)
        if c:
            _CACHE.move_to_end(key)
    if c is None:
        run(AirTraceRequest(city=req.city, arrival=arrival, hours_back=req.hours_back,
                            members=req.members, height_m=req.height_m))
        with _LOCK:
            c = _CACHE[key]
    unknown = [k for k in req.reductions if k not in set(c["labels"])]
    if unknown:
        raise HTTPException(400, f"unknown source label(s): {', '.join(unknown)}")
    r = at.what_if(c["per_fire"], c["labels"], c["fii_today"], c["share"], req.reductions, c["pm_today"])
    if r["pm25_before"] is not None:
        r["health_before"] = health_fields(r["pm25_before"])
        r["health_after"] = health_fields(r["pm25_after"])
        r["delta_cigarettes"] = round(r["health_after"]["cigarettes_per_day"] - r["health_before"]["cigarettes_per_day"], 2)
    return {"city": c["city"], "arrival": arrival, "reductions": req.reductions, "result": r,
            "provenance": c["provenance"]}


def _interpret(clusters: list[dict], share: dict, contributing: int) -> str:
    if not clusters or contributing == 0:
        return "No detected fires lie on the air path reaching the city in this window; local sources dominate."
    top = ", ".join(c["label"] for c in clusters[:3])
    s = f"Air arriving at the city passed over {contributing} active fires. Largest upwind sources: {top}."
    if share.get("reliable"):
        s += (f" Over the last {share['n_days']} days, fire influence explains PM2.5 with R^2 = {share['r2']}; "
              f"estimated fire-linked PM2.5 today is about {share['today_fire_ugm3']} ug/m3 "
              f"({share['today_share_pct']}% of the total).")
    else:
        s += " The statistical link to PM2.5 is too weak to state a percentage share."
    return s
