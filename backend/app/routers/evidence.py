"""Evidence-pack endpoints. Always answer 200 with a PDF, or the HTML version when no PDF engine is installed."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response

from .. import evidence

router = APIRouter()


def _respond(packed, stem: str) -> Response:
    body, media, note, case, digest = packed
    headers = {"X-Drishti-Case": case, "X-Drishti-SHA256": digest, "Cache-Control": "private, max-age=600"}
    if media == "application/pdf":
        headers["Content-Disposition"] = f'attachment; filename="{stem}.pdf"'
    else:
        headers["X-Drishti-Pdf"] = "unavailable"
    return Response(content=body, media_type=media, headers=headers)


@router.get("/evidence/land/{aoi}/{alert_id}.pdf")
async def evidence_land(aoi: str, alert_id: str, before: date | None = None, after: date | None = None):
    """Complaint-ready evidence pack for one Land Watch alert (PDF; HTML if WeasyPrint is not installed)."""
    packed = await run_in_threadpool(evidence.land_pack, aoi, alert_id, before, after)
    return _respond(packed, f"drishti-land-{aoi}-{alert_id}")


@router.get("/evidence/air/{city}.pdf")
async def evidence_air(city: str):
    """Today's Air Trace summary, source table, what-if and letter (PDF; HTML fallback)."""
    packed = await run_in_threadpool(evidence.air_pack, city)
    return _respond(packed, f"drishti-air-{city}")
