"""Rupee value of illegally extracted material (pure functions).

volume_m3 = area_m2 * depth_m;  tonnes = volume_m3 * bulk_density
royalty_loss = tonnes * (royalty + emf + dmf);  market_value = tonnes * price (if known)
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

DEPTHS_M = {"low": 1.5, "central": 3.0, "high": 6.0}
ELIGIBLE_KINDS = ("riverbed_mining", "excavation")
DEFAULT_DENSITY = 1.6  # t/m3, adjustable 1.4-1.8
_RATES = Path(__file__).resolve().parents[1] / "data" / "royalty_rates.json"


@lru_cache(maxsize=1)
def load_rates() -> dict:
    return json.loads(_RATES.read_text(encoding="utf-8"))


def rates_for(state: str | None) -> dict:
    rates = load_rates()
    key = (state or "default").lower()
    return {**rates.get(key, rates["default"]), "state_key": key if key in rates else "default"}


def tonnes(area_ha: float, depth_m: float, density: float = DEFAULT_DENSITY) -> float:
    return area_ha * 10_000 * depth_m * density


def estimate(area_ha: float, rate: dict, depth_m: float, density: float = DEFAULT_DENSITY) -> dict:
    t = tonnes(area_ha, depth_m, density)
    royalty = t * (rate["royalty"] + rate.get("emf", 0) + rate.get("dmf", 0))
    return {"depth_m": depth_m, "tonnes": round(t), "royalty_loss_inr": round(royalty),
            "market_value_inr": round(t * rate["price"]) if rate.get("price") else None}


def value_alert(alert: dict, rate: dict, depth_m: float | None = None, density: float = DEFAULT_DENSITY) -> dict | None:
    """Low/central/high estimate for one alert, or None if not eligible."""
    if alert["kind"] not in ELIGIBLE_KINDS or alert.get("inside_lease") is True:
        return None
    depths = {"low": DEPTHS_M["low"], "central": DEPTHS_M["central"], "high": DEPTHS_M["high"]}
    if depth_m is not None:
        depths = {"low": depth_m, "central": depth_m, "high": depth_m}
    return {k: estimate(alert["area_ha"], rate, d, density) for k, d in depths.items()}


def apply(alerts: list[dict], state: str | None, depth_m: float | None = None,
          density: float = DEFAULT_DENSITY) -> dict:
    """Attach `value_estimate` to each alert (in place) and return the summary block."""
    rate = rates_for(state)
    tot = {k: 0 for k in DEPTHS_M}
    mv = {k: 0 for k in DEPTHS_M}
    any_mv = False
    for a in alerts:
        v = value_alert(a, rate, depth_m, density)
        a["value_estimate"] = v
        if v:
            for k in tot:
                tot[k] += v[k]["royalty_loss_inr"]
                if v[k]["market_value_inr"] is not None:
                    mv[k] += v[k]["market_value_inr"]
                    any_mv = True
    return {
        "total_royalty_loss_inr": tot,
        "total_market_value_inr": mv if any_mv else None,
        "rates": {k: rate.get(k) for k in ("royalty", "emf", "dmf", "price", "status", "source", "note", "state_key")},
        "bulk_density_t_m3": density,
        "depth_m": depth_m,
    }
