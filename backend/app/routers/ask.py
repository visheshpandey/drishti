"""POST /api/ask: Ask Drishti assistant. 503 when no LLM key is configured."""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from ..assistant import agent, settings
from ..assistant.llm import LLMUnavailable, make_client

log = logging.getLogger("drishti")
router = APIRouter(prefix="/api")


class Turn(BaseModel):
    role: str
    content: str = Field(max_length=2000)


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    history: list[Turn] = Field(default_factory=list, max_length=20)


@router.get("/ask/status")
def ask_status():
    return {"enabled": settings.enabled(), "provider": settings.provider() if settings.enabled() else None}


def _answer(req: AskRequest) -> dict:
    return agent.run(req.question, [t.model_dump() for t in req.history], make_client())


@router.post("/ask")
async def ask(req: AskRequest):
    if not settings.enabled():
        raise HTTPException(503, "Ask Drishti is not configured: set GEMINI_API_KEY (LLM_PROVIDER=gemini) in .env.")
    try:
        return await run_in_threadpool(_answer, req)
    except LLMUnavailable as e:
        raise HTTPException(503, f"Ask Drishti is unavailable: {e}") from e
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001 - upstream LLM failure (quota, network)
        log.warning("ask failed: %s", type(e).__name__)
        raise HTTPException(502, "The AI service did not respond (quota or network). Please try again shortly.") from e
