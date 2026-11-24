from __future__ import annotations

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse

from ..config import settings
from ..models import (AirTraceRequest, AirTraceResponse, CityLensRequest, CityLensResponse, CitySimRequest,
                      CitySimResponse, LandWatchRequest, LandWatchResponse)
from ..regions import AOIS, CITIES
from ..report import build_brief
from ..services import air_service, city_service, land_service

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
