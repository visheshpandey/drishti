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
    pm25_tonnes: dict[str, float] | None = None  # {low, central, high} PM2.5 emitted (t), from FRP


class AirTraceResponse(BaseModel):
    city: dict[str, Any]
    arrival: datetime
    trajectories: dict[str, Any]  # GeoJSON FeatureCollection (LineStrings, one per member)
    fires: dict[str, Any]  # GeoJSON FeatureCollection (Points) with per-fire influence
    clusters: list[FireCluster]
    summary: dict[str, Any]
    kilns: dict[str, Any] | None = None  # brick kilns on the air path (count by district + GeoJSON)
    pm25: dict[str, Any]
    provenance: Provenance


class WhatIfRequest(BaseModel):
    city: str = "delhi"
    arrival: datetime | None = None
    hours_back: int = Field(48, ge=12, le=96)
    members: int = Field(27, ge=1, le=64)
    height_m: Literal[10, 80, 100, 120] = 80
    reductions: dict[str, float] = Field(default_factory=dict, description="cluster label -> % of burning stopped (0-100)")


class WhatIfResponse(BaseModel):
    city: dict[str, Any]
    arrival: datetime
    reductions: dict[str, float]
    result: dict[str, Any]
    provenance: Provenance


# ---------- Land Watch ----------
class LandWatchRequest(BaseModel):
    aoi: str = "yamuna-yamunanagar"
    before: date | None = None
    after: date | None = None
    min_patch_ha: float = Field(0.3, ge=0.05, le=50)
    leases: dict[str, Any] | None = Field(None, description="GeoJSON FeatureCollection of legal lease areas")
    depth_m: float | None = Field(None, ge=0.5, le=10, description="Override pit depth for rupee estimate")
    bulk_density: float = Field(1.6, ge=1.4, le=1.8)
    sensor: Literal["auto", "optical", "radar", "fusion"] = Field(
        "auto", description="auto: optical, plus Sentinel-1 radar when <60% of optical pixels are valid")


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
    detected_by: Literal["optical", "radar", "both"] = "optical"
    value_estimate: dict[str, Any] | None = None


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
    target: Literal["hottest", "all", "selected", "vulnerable"] = "hottest"
    top_n: int = Field(25, ge=1, le=500)
    cell_ids: list[str] = Field(default_factory=list)
    cool_roof_pct: float = Field(0, ge=0, le=100, description="Percent of roofs in treated cells painted cool")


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


# ---------- Smoke forecast ----------
class SmokeForecastRequest(BaseModel):
    hours_ahead: Literal[24, 48] = 48
    cities: list[str] | None = Field(None, description="City ids; default all preset cities")


class SmokeForecastResponse(BaseModel):
    generated_for: datetime
    hours_ahead: int
    cities: list[dict[str, Any]]  # id, name, series[{t,index,risk,pm25_increment?}], peak_t, peak_risk, ...
    puffs_by_hour: list[dict[str, Any]]  # {h, t, puffs: [[lat, lon, weight 0..1, sigma_km], ...]}
    sources: dict[str, Any]
    assumptions: list[str]
    provenance: Provenance
