from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Callable, TypeVar

from fastapi import HTTPException

from ..config import settings
from ..models import Provenance

log = logging.getLogger("drishti")
T = TypeVar("T")


class Tracker:
    """Collects which sources were live vs demo for the `provenance` block."""

    def __init__(self) -> None:
        self.sources: list[dict[str, Any]] = []
        self.notes: list[str] = []

    def fetch(self, name: str, live: Callable[[], T], demo: Callable[[], T], can_live: bool = True,
              detail: str = "") -> T:
        if settings.allow_live and can_live:
            try:
                value = live()
                self.sources.append({"name": name, "mode": "live", "detail": detail})
                return value
            except Exception as e:  # noqa: BLE001 - any upstream failure falls back the same way
                log.warning("live source %s failed: %s", name, e)
                if not settings.allow_fallback:
                    raise HTTPException(502, f"{name} unavailable: {e}") from e
                self.notes.append(f"{name}: live fetch failed ({type(e).__name__}: {str(e)[:120]}); demo data used")
        elif settings.mode == "live":
            raise HTTPException(503, f"{name} needs configuration (see .env.example)")
        elif settings.allow_live and not can_live:
            self.notes.append(f"{name}: not configured (missing key or extras); demo data used")
        self.sources.append({"name": name, "mode": "demo", "detail": "seeded synthetic scenario"})
        return demo()

    def provenance(self) -> Provenance:
        modes = {s["mode"] for s in self.sources}
        mode = "live" if modes == {"live"} else "demo" if modes <= {"demo"} else "mixed"
        notes = list(self.notes)
        if mode != "live":
            notes.insert(0, "Some or all numbers come from Drishti's synthetic demo scenario, not real observations.")
        return Provenance(mode=mode, sources=self.sources, generated_at=datetime.now(timezone.utc), notes=notes)
