from __future__ import annotations

from pydantic import BaseModel, Field


class MonitorGapRequest(BaseModel):
    city: str = "delhi"
    k: int = Field(5, ge=1, le=20, description="number of new sensors to place")
    radius_km: float = Field(2.0, ge=1.0, le=5.0, description="a sensor 'covers' cells within this distance")
