"""The tool loop behind POST /api/ask."""
from __future__ import annotations

import json
import time
from typing import Any

from . import tools
from .llm import LLMClient

MAX_TOOL_CALLS = 6
MAX_HISTORY = 10

SYSTEM_PROMPT = """You are Ask Drishti, an assistant for Drishti, an Indian environmental-forensics app (crop-fire smoke tracing, PM2.5 district map, smoke forecast, illegal-mining/land-change alerts, urban heat).
Rules:
- Answer ONLY from tool results. Never invent numbers. If tools cannot answer, say you don't know.
- Quote numbers with units and the date they refer to (PM2.5 in ug/m3, areas in ha, temperatures in C).
- Every tool result has a provenance mode. If it is "demo" or "mixed", say clearly that the figures come from Drishti's synthetic demo data, not real observations.
- Reply in the user's language: Hindi (Devanagari), English or Hinglish, matching how they write.
- Use at most 6 tool calls, call independent tools together, keep answers to 2-5 short sentences plus an optional short bullet list, then suggest one follow-up question.
- Map the user's place names to the city ids and area ids the tools accept (use list_cities / list_aois if unsure). If the city is not available, say so.
- Fire-source labels for what_if must come from a prior air_trace result.
- Plain text only: write units as ug/m3 (no LaTeX), at most **bold** and '-' bullets.
- Attribution to fires is a statistical estimate, not proof; do not accuse any person or group."""


def _history_messages(history: list[dict] | None) -> list[dict]:
    out = []
    for h in (history or [])[-MAX_HISTORY:]:
        role = "assistant" if h.get("role") in ("assistant", "model") else "user"
        text = str(h.get("content") or h.get("text") or "").strip()
        if text:
            out.append({"role": role, "text": text})
    return out


def _json_safe(d: dict) -> dict:
    return json.loads(json.dumps(d, default=str))


def run(question: str, history: list[dict] | None, client: LLMClient) -> dict[str, Any]:
    msgs = _history_messages(history) + [{"role": "user", "text": question}]
    log: list[dict] = []
    cards: list[dict] = []
    modes: list[str] = []
    n_calls = 0
    answer = ""
    for _ in range(MAX_TOOL_CALLS + 2):
        capped = n_calls >= MAX_TOOL_CALLS
        step = client.step(SYSTEM_PROMPT, msgs, None if capped else tools.declarations())
        if not step.tool_calls or capped:
            answer = step.text
            break
        msgs.append({"role": "assistant", "text": step.text, "tool_calls": step.tool_calls, "raw": step.raw})
        results = []
        for tc in step.tool_calls:
            if n_calls >= MAX_TOOL_CALLS:
                res, card, ms = {"error": "tool-call limit reached; answer with what you have"}, None, 0
            else:
                n_calls += 1
                t0 = time.perf_counter()
                res, card = tools.call(tc["name"], tc["args"])
                ms = round((time.perf_counter() - t0) * 1000)
                log.append({"name": tc["name"], "args": tc["args"], "ms": ms, **({"error": res["error"]} if "error" in res else {})})
                if card:
                    cards.append(card)
                m = (res.get("provenance") or {}).get("mode")
                if m:
                    modes.append(m)
            results.append({"id": tc["id"], "name": tc["name"], "response": _json_safe(res)})
        msgs.append({"role": "tool", "results": results})
    if not answer:
        answer = "I could not produce an answer. Please try rephrasing."
    live = [m for m in modes if m in ("demo", "mixed", "live")]
    prov = "demo" if live and all(m == "demo" for m in live) else "live" if live and all(m == "live" for m in live) else "mixed" if live else None
    return {"answer": answer, "tool_calls": log, "cards": cards, "provenance": prov}
