"""Brick kilns on the air path: loads the (optional) SentinelKilnDB extract and scores it against trajectories."""
from __future__ import annotations

import functools
import logging
from datetime import datetime

from ..engines import kilns as k

log = logging.getLogger("drishti")


@functools.lru_cache(maxsize=1)
def _kilns():
    try:
        real = k.load_kilns()
    except Exception as e:  # noqa: BLE001 - never let a data-file problem break Air Trace
        log.warning("kiln data unreadable: %s", e)
        real = None
    return real if real is not None else k.demo_kilns()


def air_path_kilns(trajs, arrival: datetime, notes: list[str]) -> dict:
    try:
        ks = _kilns()
        if ks.demo:
            notes.append("Brick kilns: data/kilns.parquet absent; a small synthetic DEMO kiln set is shown "
                         "(run backend/scripts/fetch_kilns.py for the real SentinelKilnDB extract).")
        return k.summarize(ks, k.score(ks, trajs), arrival.month)
    except Exception as e:  # noqa: BLE001
        log.warning("kiln scoring failed: %s", e)
        return k.unavailable(f"kiln layer unavailable ({type(e).__name__})")
