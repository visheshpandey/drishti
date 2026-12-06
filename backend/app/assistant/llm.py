"""Provider-agnostic LLM client interface with a Gemini adapter (google-genai SDK).

Neutral conversation format (list of dicts):
  {"role": "user", "text": str}
  {"role": "assistant", "text": str, "tool_calls": [{"id","name","args"}], "raw": <provider object>}
  {"role": "tool", "results": [{"id","name","response": dict}]}
Adapters convert this to their SDK. SDKs are imported lazily inside the adapter.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from . import settings


class LLMUnavailable(RuntimeError):
    """No key configured or the SDK is not installed."""


@dataclass
class Step:
    text: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    raw: Any = None


class LLMClient(Protocol):
    def step(self, system: str, messages: list[dict], tools: list[dict] | None) -> Step: ...


class GeminiClient:
    def __init__(self, api_key: str, model: str):
        try:
            from google import genai  # lazy import
            from google.genai import types
        except ImportError as e:  # pragma: no cover
            raise LLMUnavailable("google-genai is not installed (pip install google-genai)") from e
        self._types = types
        self._client = genai.Client(api_key=api_key)
        self.model = model

    def _contents(self, messages: list[dict]):
        t = self._types
        out = []
        for m in messages:
            if m["role"] == "user":
                out.append(t.Content(role="user", parts=[t.Part(text=m["text"])]))
            elif m["role"] == "assistant":
                if m.get("raw") is not None:
                    out.append(m["raw"])  # keeps thought signatures for function calls
                else:
                    out.append(t.Content(role="model", parts=[t.Part(text=m.get("text") or "")]))
            else:  # tool results
                out.append(t.Content(role="user", parts=[
                    t.Part.from_function_response(name=r["name"], response=r["response"]) for r in m["results"]]))
        return out

    def step(self, system: str, messages: list[dict], tools: list[dict] | None) -> Step:
        t = self._types
        cfg = dict(system_instruction=system, temperature=0.2,
                   automatic_function_calling=t.AutomaticFunctionCallingConfig(disable=True))
        if tools:
            cfg["tools"] = [t.Tool(function_declarations=[
                t.FunctionDeclaration(name=x["name"], description=x["description"],
                                      parameters_json_schema=x["parameters"]) for x in tools])]
        resp = self._client.models.generate_content(
            model=self.model, contents=self._contents(messages), config=t.GenerateContentConfig(**cfg))
        cand = resp.candidates[0] if resp.candidates else None
        parts = (cand.content.parts or []) if cand and cand.content else []
        calls = [{"id": f"c{i}", "name": p.function_call.name, "args": dict(p.function_call.args or {})}
                 for i, p in enumerate(p for p in parts if p.function_call)]
        text = "".join(p.text for p in parts if p.text and not getattr(p, "thought", False))
        return Step(text=text.strip(), tool_calls=calls, raw=cand.content if cand else None)


def make_client() -> LLMClient:
    key = settings.api_key()
    if not key:
        raise LLMUnavailable("No LLM API key configured")
    prov = settings.provider()
    if prov == "gemini":
        return GeminiClient(key, settings.model())
    # An Anthropic adapter implements the same one-method interface (step) and plugs in here.
    raise LLMUnavailable(f"LLM_PROVIDER '{prov}' has no adapter yet (available: gemini)")
