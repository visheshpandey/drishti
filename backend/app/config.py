"""Runtime configuration, read once from environment variables.

DRISHTI_MODE:
  demo  - never call external APIs; use the seeded synthetic scenario
  live  - call real APIs; fail loudly if a source is unavailable
  auto  - try live, fall back to demo per source, and say so in `provenance`
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _list(value: str) -> list[str]:
    return [v.strip() for v in value.split(",") if v.strip()]


@dataclass(frozen=True)
class Settings:
    mode: str = field(default_factory=lambda: os.getenv("DRISHTI_MODE", "auto").lower())
    firms_map_key: str = field(default_factory=lambda: os.getenv("FIRMS_MAP_KEY", ""))
    openaq_api_key: str = field(default_factory=lambda: os.getenv("OPENAQ_API_KEY", ""))
    cache_dir: Path = field(default_factory=lambda: Path(os.getenv("CACHE_DIR", ".cache")))
    cache_ttl_s: int = field(default_factory=lambda: int(os.getenv("CACHE_TTL_S", "21600")))
    http_timeout_s: float = field(default_factory=lambda: float(os.getenv("HTTP_TIMEOUT_S", "30")))
    cors_origins: list[str] = field(
        default_factory=lambda: _list(os.getenv("CORS_ORIGINS", "http://localhost:5173,http://localhost:8080"))
    )
    # FIRMS products merged for Air Trace. NOAA-20/21 + S-NPP give ~3 VIIRS passes a day.
    firms_sources: list[str] = field(
        default_factory=lambda: _list(
            os.getenv("FIRMS_SOURCES", "VIIRS_SNPP_NRT,VIIRS_NOAA20_NRT,VIIRS_NOAA21_NRT")
        )
    )

    @property
    def allow_live(self) -> bool:
        return self.mode in ("live", "auto")

    @property
    def allow_fallback(self) -> bool:
        return self.mode in ("demo", "auto")


settings = Settings()
