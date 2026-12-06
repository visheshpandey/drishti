"""LLM settings, read lazily so tests and key rotation work without a restart of import-time state.

Values come from the process environment; if a variable is missing there, the project-root `.env`
is parsed (only for the LLM_* / *_API_KEY names below). Keys are never logged.
"""
from __future__ import annotations

import os
from pathlib import Path

_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"
_NAMES = {"LLM_PROVIDER", "LLM_MODEL", "GEMINI_API_KEY", "ANTHROPIC_API_KEY"}
DEFAULT_MODELS = {"gemini": "gemini-2.5-flash", "anthropic": "claude-sonnet-5-5"}


def _dotenv() -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        for line in _ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            if k in _NAMES:
                out[k] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


def get(name: str, default: str = "") -> str:
    v = os.getenv(name)
    if v:
        return v
    return _dotenv().get(name, default)


def provider() -> str:
    return get("LLM_PROVIDER", "gemini").lower()


def model() -> str:
    return get("LLM_MODEL") or DEFAULT_MODELS.get(provider(), "")


def api_key() -> str:
    return get("ANTHROPIC_API_KEY" if provider() == "anthropic" else "GEMINI_API_KEY")


def enabled() -> bool:
    return bool(api_key())
