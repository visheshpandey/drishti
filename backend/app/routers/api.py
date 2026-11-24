from __future__ import annotations

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse

from ..config import settings
from ..models import (AirTraceRequest, AirTraceResponse, CityLensRequest, CityLensResponse, CitySimRequest,
                      CitySimResponse, LandWatchRequest, LandWatchResponse, WhatIfRequest, WhatIfResponse)
from ..models import SmokeForecastRequest, SmokeForecastResponse
from ..regions import AOIS, CITIES
from ..report import build_brief
from ..services import air_service, city_service, forecast_service, land_service

router = APIRouter(prefix="/api")


@router.get("/health")
def health():
    return {"ok": True, "mode": settings.mode, "firms_key": bool(settings.firms_map_key),
            "openaq_key": bool(settings.openaq_api_key)}


@router.get("/meta")
def meta():
    return {
        "mode": settings.mode,
        "cities": [{"id": c.id, "name": c.name, "lat": c.lat, "lon": c.lon, "bbox": c.bbox} for c in CITIES.values()],
        "aois": [{"id": a.id, "name": a.name, "kind": a.kind, "bbox": a.bbox, "note": a.note} for a in AOIS.values()],
    }


@router.post("/air-trace", response_model=AirTraceResponse)
async def air_trace(req: AirTraceRequest):
    return await run_in_threadpool(air_service.run, req)


@router.post("/air-trace/what-if", response_model=WhatIfResponse)
async def air_trace_what_if(req: WhatIfRequest):
    return await run_in_threadpool(air_service.what_if, req)


@router.post("/smoke-forecast", response_model=SmokeForecastResponse)
async def smoke_forecast(req: SmokeForecastRequest):
    return await run_in_threadpool(forecast_service.run, req)


@router.post("/land-watch", response_model=LandWatchResponse)
async def land_watch(req: LandWatchRequest):
    return await run_in_threadpool(land_service.run, req)


@router.post("/city-lens", response_model=CityLensResponse)
async def city_lens(req: CityLensRequest):
    return await run_in_threadpool(city_service.run, req)


@router.post("/city-lens/simulate", response_model=CitySimResponse)
async def city_simulate(req: CitySimRequest):
    return await run_in_threadpool(city_service.simulate, req)


@router.get("/brief", response_class=HTMLResponse)
async def brief(city: str = "delhi", aoi: str = "yamuna-yamunanagar"):
    """Printable one-page evidence brief combining all three layers (save as PDF from the browser)."""
    return await run_in_threadpool(build_brief, city, aoi)


# --- Phase 3: AI PM2.5 district map + monitor-gap optimiser ---
from ..pm_models import MonitorGapRequest  # noqa: E402
from ..services import pm_service  # noqa: E402


@router.get("/pm-map")
async def pm_map(date: str | None = None):
    """Estimated daily PM2.5 for every district (GeoJSON) with 80% range, health fields and monitor presence."""
    return await run_in_threadpool(pm_service.pm_map, date)


@router.post("/monitor-gap")
async def monitor_gap(req: MonitorGapRequest):
    """Greedy placement of k new PM2.5 sensors maximising uncovered population x PM2.5."""
    return await run_in_threadpool(pm_service.monitor_gap, req.city, req.k, req.radius_km)
