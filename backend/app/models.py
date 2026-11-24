"""Pydantic request/response schemas shared by routers and the frontend (see frontend/src/types.ts)."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class Provenance(BaseModel):
    """Every response says where its numbers came from. Demo data is never passed off as real."""

    mode: Literal["live", "demo", "mixed"]
    sources: list[dict[str, Any]] = Field(default_factory=list)
    generated_at: datetime
    notes: list[str] = Field(default_factory=list)


# ---------- Air Trace ----------
class AirTraceRequest(BaseModel):
    city: str = "delhi"
    arrival: datetime | None = None  # UTC; default = latest whole hour
    hours_back: int = Field(48, ge=12, le=96)
    members: int = Field(27, ge=1, le=64, description="Trajectory ensemble size")
    height_m: Literal[10, 80, 100, 120] = 80


class FireCluster(BaseModel):
    id: str
    label: str
    district: str | None
    state: str | None
    lat: float
    lon: float
    fire_count: int
    total_frp_mw: float
    influence: float  # unitless, summed over ensemble
    share_pct: float  # share of total fire influence reaching the city
    hit_rate: float  # fraction of ensemble members passing within plume width
    mean_transport_h: float


class AirTraceResponse(BaseModel):
    city: dict[str, Any]
    arrival: datetime
    trajectories: dict[str, Any]  # GeoJSON FeatureCollection (LineStrings, one per member)
    fires: dict[str, Any]  # GeoJSON FeatureCollection (Points) with per-fire influence
    clusters: list[FireCluster]
    summary: dict[str, Any]
    pm25: dict[str, Any]
    provenance: Provenance


# ---------- Land Watch ----------
class LandWatchRequest(BaseModel):
    aoi: str = "yamuna-yamunanagar"
    before: date | None = None
    after: date | None = None
    min_patch_ha: float = Field(0.3, ge=0.05, le=50)
    leases: dict[str, Any] | None = Field(None, description="GeoJSON FeatureCollection of legal lease areas")


class LandAlert(BaseModel):
    id: str
    kind: Literal["deforestation", "excavation", "riverbed_mining", "other_change"]
    area_ha: float
    lat: float
    lon: float
    confidence: float
    priority: Literal["high", "medium", "low"]
    inside_lease: bool | None
    evidence: dict[str, float]


class LandWatchResponse(BaseModel):
    aoi: dict[str, Any]
    before: date
    after: date
    alerts: list[LandAlert]
    patches: dict[str, Any]  # GeoJSON
    images: dict[str, str]  # base64 PNG data URLs: before_rgb, after_rgb, change
    bounds: list[list[float]]  # [[w,s],[e,n]] for image overlays
    summary: dict[str, Any]
    provenance: Provenance


# ---------- City Lens ----------
class CityLensRequest(BaseModel):
    city: str = "delhi"
    season: Literal["summer", "winter"] = "summer"
    cell_m: int = Field(500, ge=200, le=2000)


class CitySimRequest(BaseModel):
    city: str = "delhi"
    season: Literal["summer", "winter"] = "summer"
    cell_m: int = 500
    canopy_add_pct: float = Field(10, ge=0, le=40, description="Percentage points of canopy added")
    target: Literal["hottest", "all", "selected"] = "hottest"
    top_n: int = Field(25, ge=1, le=500)
    cell_ids: list[str] = Field(default_factory=list)


class CityLensResponse(BaseModel):
    city: dict[str, Any]
    cells: dict[str, Any]  # GeoJSON grid with lst_c, canopy_pct, gi_z, hotspot
    model: dict[str, Any]
    summary: dict[str, Any]
    provenance: Provenance


class CitySimResponse(BaseModel):
    cells: dict[str, Any]
    result: dict[str, Any]
    provenance: Provenance
