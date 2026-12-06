"""Tool registry: thin wrappers over existing services returning compact JSON plus optional UI cards.

Each tool function takes validated kwargs and returns (result_dict, card_or_None).
Every result carries `provenance` (mode demo/mixed/live) so the model can state it.
"""
from __future__ import annotations

from datetime import date, datetime, time, timezone
from typing import Any, Callable

from fastapi import HTTPException

from ..models import (AirTraceRequest, CityLensRequest, CitySimRequest, LandWatchRequest, SmokeForecastRequest,
                      WhatIfRequest)
from ..regions import AOIS, CITIES

CITY_IDS = list(CITIES)
AOI_IDS = list(AOIS)


def _prov(p: Any) -> dict:
    d = p.model_dump(mode="json") if hasattr(p, "model_dump") else dict(p or {})
    return {"mode": d.get("mode"), "notes": (d.get("notes") or [])[:3]}


def _arrival(d: str | None) -> datetime | None:
    if not d:
        return None
    try:
        return datetime.combine(date.fromisoformat(d), time(6, 0), tzinfo=timezone.utc)
    except ValueError as e:
        raise ValueError("date must be YYYY-MM-DD") from e


def _clusters(r: dict, n: int = 5) -> list[dict]:
    out = []
    for c in r["clusters"][:n]:
        c = c if isinstance(c, dict) else c.model_dump()
        out.append({k: c.get(k) for k in ("label", "fire_count", "total_frp_mw", "share_pct", "hit_rate",
                                         "mean_transport_h", "pm25_tonnes")})
    return out


def t_air_trace(city: str, date: str | None = None):
    from ..services import air_service
    r = air_service.run(AirTraceRequest(city=city, arrival=_arrival(date)))
    r = r if isinstance(r, dict) else r.model_dump()
    pm = r["pm25"]
    last = next((i for i in range(len(pm["pm25"]) - 1, -1, -1) if pm["pm25"][i] is not None), None)
    res = {"city": r["city"].get("name", city), "arrival_utc": str(r["arrival"]), "summary": r["summary"],
           "top_sources": _clusters(r),
           "pm25_latest": None if last is None else {"date": pm["days"][last], "ugm3": pm["pm25"][last],
                                                     "health": pm["health"][last]},
           "provenance": _prov(r["provenance"])}
    card = {"type": "sources", "title": f"Air Trace: upwind fire sources for {res['city']}",
            "rows": [{"label": c["label"], "value": f"{c['share_pct']}% of fire influence, {c['fire_count']} fires"}
                     for c in res["top_sources"]],
            "provenance": res["provenance"]["mode"], "show_on_map": {"tab": "air", "state": {"city": city}}}
    return res, card


def t_what_if(city: str, reductions: list[dict]):
    from ..services import air_service
    base = air_service.run(AirTraceRequest(city=city))
    base = base if isinstance(base, dict) else base.model_dump()
    labels = [c["label"] if isinstance(c, dict) else c.label for c in base["clusters"]]
    red: dict[str, float] = {}
    for item in reductions:
        want = str(item.get("source", "")).strip().lower()
        hit = next((l for l in labels if l.lower() == want), None) or next((l for l in labels if want and want in l.lower()), None)
        if hit is None:
            raise ValueError(f"unknown source '{item.get('source')}'. Valid sources: {', '.join(labels[:10])}")
        red[hit] = float(item.get("percent", 0))
    r = air_service.what_if(WhatIfRequest(city=city, reductions=red))
    res = {"city": city, "reductions_pct": red, "result": r["result"], "provenance": _prov(r["provenance"])}
    rr = r["result"]
    card = {"type": "what_if", "title": f"What if burning stopped near {', '.join(red)}",
            "rows": [{"label": "PM2.5 before to after (ug/m3)", "value": f"{rr.get('pm25_before')} to {rr.get('pm25_after')}"}],
            "provenance": res["provenance"]["mode"], "show_on_map": {"tab": "air", "state": {"city": city}}}
    return res, card


def t_smoke_forecast(city: str | None = None):
    from ..services import forecast_service
    r = forecast_service.run(SmokeForecastRequest(hours_ahead=48, cities=[city] if city else None))
    r = r if isinstance(r, dict) else r.model_dump()
    keys = ("id", "name", "peak_t", "peak_risk", "peak_pct_of_ref", "peak_pm25_increment", "peak_cigarettes", "pm25_note")
    cities = [{k: c[k] for k in keys if k in c} for c in r["cities"][:8]]
    res = {"generated_for": str(r["generated_for"]), "hours_ahead": r["hours_ahead"], "cities": cities,
           "sources": r["sources"], "provenance": _prov(r["provenance"])}
    card = {"type": "forecast", "title": "48-hour smoke forecast",
            "rows": [{"label": c.get("name", ""), "value": f"peak {c.get('peak_risk')} at {c.get('peak_t')}"} for c in cities],
            "provenance": res["provenance"]["mode"], "show_on_map": {"tab": "forecast", "state": {}}}
    return res, card


def t_pm_map(district: str | None = None, state: str | None = None, date: str | None = None):
    from ..services import pm_service
    r = pm_service.pm_map(date)
    feats = [f["properties"] for f in r["districts"]["features"]]
    if district:
        feats = [p for p in feats if district.lower() in p["name"].lower()]
    if state:
        feats = [p for p in feats if state.lower() in (p.get("state") or "").lower()]
    feats = sorted(feats, key=lambda p: -p["pm25"])
    filtered = bool(district or state)
    keep = ("name", "state", "pm25", "p10", "p90", "cigarettes_per_day", "has_monitor", "nearest_monitor_km")
    rows = [{k: p.get(k) for k in keep} for p in feats[:5]]
    res = {"date": r["date"], "matches": len(feats) if filtered else None, "districts": rows if filtered else None,
           "worst_districts": r["summary"]["worst"], "national_mean_pm25": r["summary"]["mean_pm25"],
           "pct_districts_without_monitor": r["summary"]["pct_without_monitor"],
           "is_demo_model": r["is_demo_model"], "provenance": _prov(r["provenance"])}
    src = rows if filtered else r["summary"]["worst"]
    card = {"type": "pm_districts", "title": f"Estimated PM2.5 on {r['date']}",
            "rows": [{"label": f"{p['name']}, {p.get('state')}", "value": f"{p['pm25']} ug/m3"} for p in src],
            "provenance": res["provenance"]["mode"], "show_on_map": {"tab": "pm", "state": {}}}
    return res, card


def t_land_watch(aoi: str):
    from ..services import land_service
    r = land_service.run(LandWatchRequest(aoi=aoi))
    r = r if isinstance(r, dict) else r.model_dump()
    alerts = []
    for a in r["alerts"][:5]:
        a = a if isinstance(a, dict) else a.model_dump()
        alerts.append({k: a.get(k) for k in ("id", "kind", "area_ha", "priority", "confidence", "inside_lease", "value_estimate")})
    res = {"aoi": r["aoi"].get("name", aoi), "before": str(r["before"]), "after": str(r["after"]),
           "n_alerts": len(r["alerts"]), "top_alerts": alerts, "summary": r["summary"],
           "provenance": _prov(r["provenance"])}
    card = {"type": "alerts", "title": f"Land Watch: {res['aoi']}",
            "rows": [{"label": f"{a['id']} ({a['kind']})", "value": f"{a['area_ha']} ha, {a['priority']}"} for a in alerts],
            "provenance": res["provenance"]["mode"], "show_on_map": {"tab": "land", "state": {"aoi": aoi}}}
    return res, card


def t_city_lens(city: str, season: str = "summer"):
    from ..services import city_service
    r = city_service.run(CityLensRequest(city=city, season=season))
    res = {"city": r["city"]["name"], "season": season, "summary": r["summary"], "model": r["model"],
           "provenance": _prov(r["provenance"])}
    s = r["summary"]
    card = {"type": "heat", "title": f"City Lens: {res['city']} ({season})",
            "rows": [{"label": "Mean land surface temp", "value": f"{s['lst_mean_c']} C"},
                     {"label": "Hotspot cells", "value": f"{s['hotspot_cells']} of {s['cells']}"},
                     {"label": "Canopy in hotspots", "value": f"{s['hotspot_mean_canopy_pct']}%"}],
            "provenance": res["provenance"]["mode"], "show_on_map": {"tab": "city", "state": {"city": city}}}
    return res, card


def t_simulate_trees(city: str, canopy_add_pct: float, top_n: int = 25, season: str = "summer"):
    from ..services import city_service
    r = city_service.simulate(CitySimRequest(city=city, season=season, canopy_add_pct=canopy_add_pct, top_n=top_n))
    res = {"city": city, "season": season, "canopy_add_pct_points": canopy_add_pct, "top_n_hottest_cells": top_n,
           "result": r["result"], "provenance": _prov(r["provenance"])}
    card = {"type": "heat", "title": f"Tree simulation: +{canopy_add_pct} pp canopy in {city}",
            "rows": [{"label": str(k), "value": str(v)} for k, v in list(r["result"].items())[:5]
                     if isinstance(v, (int, float, str))],
            "provenance": res["provenance"]["mode"], "show_on_map": {"tab": "city", "state": {"city": city}}}
    return res, card


def t_list_cities():
    return {"cities": [{"id": c.id, "name": c.name} for c in CITIES.values()], "provenance": {"mode": "static"}}, None


def t_list_aois():
    return {"aois": [{"id": a.id, "name": a.name, "kind": a.kind} for a in AOIS.values()], "provenance": {"mode": "static"}}, None


_CITY = {"type": "string", "enum": CITY_IDS, "description": "City id"}
_DATE = {"type": "string", "description": "YYYY-MM-DD, optional (default today)"}

TOOLS: dict[str, dict[str, Any]] = {
    "air_trace": {"fn": t_air_trace, "description": "Trace which upwind crop fires fed the air of a city (trajectory ensemble), with PM2.5. Use for 'where did the smoke come from'.",
                  "parameters": {"type": "object", "properties": {"city": _CITY, "date": _DATE}, "required": ["city"]}},
    "what_if": {"fn": t_what_if, "description": "Estimate PM2.5 change if burning stopped (percent) at named fire source districts for a city. Use the source labels returned by air_trace.",
                "parameters": {"type": "object", "properties": {"city": _CITY, "reductions": {"type": "array", "items": {"type": "object", "properties": {"source": {"type": "string", "description": "source label, e.g. 'near Sangrur, Punjab'"}, "percent": {"type": "number", "minimum": 0, "maximum": 100}}, "required": ["source", "percent"]}}}, "required": ["city", "reductions"]}},
    "smoke_forecast": {"fn": t_smoke_forecast, "description": "48-hour smoke risk forecast; for one city or all preset cities.",
                       "parameters": {"type": "object", "properties": {"city": _CITY}}},
    "pm_map": {"fn": t_pm_map, "description": "AI-estimated daily PM2.5 for Indian districts; filter by district or state name, or get the worst districts.",
               "parameters": {"type": "object", "properties": {"district": {"type": "string"}, "state": {"type": "string"}, "date": _DATE}}},
    "land_watch": {"fn": t_land_watch, "description": "Satellite change alerts (illegal mining, deforestation) for an area of interest.",
                   "parameters": {"type": "object", "properties": {"aoi": {"type": "string", "enum": AOI_IDS}}, "required": ["aoi"]}},
    "city_lens": {"fn": t_city_lens, "description": "Urban heat map summary: land surface temperature, hotspots and canopy for a city.",
                  "parameters": {"type": "object", "properties": {"city": _CITY, "season": {"type": "string", "enum": ["summer", "winter"]}}, "required": ["city"]}},
    "simulate_trees": {"fn": t_simulate_trees, "description": "Simulate adding tree canopy (percentage points) to the hottest cells of a city and report cooling.",
                       "parameters": {"type": "object", "properties": {"city": _CITY, "canopy_add_pct": {"type": "number", "minimum": 0, "maximum": 40}, "top_n": {"type": "integer", "minimum": 1, "maximum": 500}, "season": {"type": "string", "enum": ["summer", "winter"]}}, "required": ["city", "canopy_add_pct"]}},
    "list_cities": {"fn": t_list_cities, "description": "List preset city ids.", "parameters": {"type": "object", "properties": {}}},
    "list_aois": {"fn": t_list_aois, "description": "List Land Watch areas of interest.", "parameters": {"type": "object", "properties": {}}},
}


def declarations() -> list[dict]:
    return [{"name": n, "description": t["description"], "parameters": t["parameters"]} for n, t in TOOLS.items()]


_TYPES = {"string": str, "number": (int, float), "integer": int, "boolean": bool, "array": list, "object": dict}


def _check(schema: dict, v: Any, path: str) -> None:
    ty = schema.get("type")
    if ty:
        ok = isinstance(v, _TYPES[ty]) and not (ty in ("number", "integer") and isinstance(v, bool))
        if ty == "integer" and isinstance(v, float) and v.is_integer():
            ok = True
        if not ok:
            raise ValueError(f"{path}: expected {ty}")
    if "enum" in schema and v not in schema["enum"]:
        raise ValueError(f"{path}: must be one of {schema['enum']}")
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if "minimum" in schema and v < schema["minimum"]:
            raise ValueError(f"{path}: must be >= {schema['minimum']}")
        if "maximum" in schema and v > schema["maximum"]:
            raise ValueError(f"{path}: must be <= {schema['maximum']}")
    if ty == "object":
        for r in schema.get("required", []):
            if r not in v:
                raise ValueError(f"{path}.{r}: required")
        for k, sub in schema.get("properties", {}).items():
            if k in v and v[k] is not None:
                _check(sub, v[k], f"{path}.{k}")
    if ty == "array":
        for i, x in enumerate(v):
            _check(schema["items"], x, f"{path}[{i}]")


def validate(name: str, args: dict) -> dict:
    """Return cleaned args or raise ValueError (unknown tool, unknown/invalid argument)."""
    if name not in TOOLS:
        raise ValueError(f"unknown tool '{name}'")
    schema = TOOLS[name]["parameters"]
    extra = set(args) - set(schema["properties"])
    if extra:
        raise ValueError(f"unknown argument(s): {', '.join(sorted(extra))}")
    clean = {k: v for k, v in args.items() if v is not None}
    _check(schema, clean, name)
    for k, v in clean.items():  # Gemini returns whole numbers as floats
        if schema["properties"][k].get("type") == "integer" and isinstance(v, float):
            clean[k] = int(v)
    return clean


def call(name: str, args: dict) -> tuple[dict, dict | None]:
    """Validate and run a tool; errors become {'error': ...} results the model can react to."""
    try:
        clean = validate(name, args)
        return TOOLS[name]["fn"](**clean)
    except HTTPException as e:
        return {"error": str(e.detail)}, None
    except ValueError as e:
        return {"error": str(e)}, None
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {str(e)[:200]}"}, None
