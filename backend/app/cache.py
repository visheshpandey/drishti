"""Tiny SQLite-backed TTL cache for upstream API responses.

Satellite and weather APIs are rate-limited (FIRMS: 5000 transactions / 10 min),
and the same query is repeated every time a judge clicks around the demo, so
every connector goes through here.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from typing import Any, Callable

from .config import settings

_lock = threading.Lock()
_conn: sqlite3.Connection | None = None


def _db() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        settings.cache_dir.mkdir(parents=True, exist_ok=True)
        _conn = sqlite3.connect(settings.cache_dir / "cache.sqlite", check_same_thread=False)
        _conn.execute("CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT, exp REAL)")
    return _conn


def make_key(*parts: Any) -> str:
    raw = json.dumps(parts, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def get(key: str) -> Any | None:
    with _lock:
        row = _db().execute("SELECT v, exp FROM kv WHERE k = ?", (key,)).fetchone()
    if not row or row[1] < time.time():
        return None
    return json.loads(row[0])


def put(key: str, value: Any, ttl_s: int | None = None) -> None:
    exp = time.time() + (ttl_s or settings.cache_ttl_s)
    with _lock:
        _db().execute("REPLACE INTO kv (k, v, exp) VALUES (?, ?, ?)", (key, json.dumps(value), exp))
        _db().commit()


def cached(key_parts: tuple, fn: Callable[[], Any], ttl_s: int | None = None) -> Any:
    key = make_key(*key_parts)
    hit = get(key)
    if hit is not None:
        return hit
    value = fn()
    put(key, value, ttl_s)
    return value
