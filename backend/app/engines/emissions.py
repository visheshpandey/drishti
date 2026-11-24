"""PM2.5 emitted by fires, estimated from VIIRS fire radiative power (FRP).

    dry_matter_kg = FRP_MW * duration_s * 0.368     (Wooster et al. 2005: 0.368 kg of biomass per MJ of FRE)
    pm25_kg       = dry_matter_kg * EF_PM25_G_PER_KG / 1000

FRP is in MW = MJ/s, so FRP * duration is the fire radiative energy in MJ. A VIIRS detection is a
snapshot, so the burn duration is an assumption: 1800 / 3600 / 7200 s give low / central / high.
"""
from __future__ import annotations

BIOMASS_KG_PER_MJ_FRE = 0.368  # Wooster et al. 2005, JGR 110, D24311
EF_PM25_G_PER_KG = 8.8  # rice straw, non-pile burning (https://pmc.ncbi.nlm.nih.gov/articles/PMC6108186/table/T2)
DURATIONS_S = {"low": 1800.0, "central": 3600.0, "high": 7200.0}


def dry_matter_kg(frp_mw: float, duration_s: float = 3600.0) -> float:
    return frp_mw * duration_s * BIOMASS_KG_PER_MJ_FRE


def pm25_kg(frp_mw: float, duration_s: float = 3600.0) -> float:
    return dry_matter_kg(frp_mw, duration_s) * EF_PM25_G_PER_KG / 1000.0


def pm25_tonnes_range(frp_mw_total: float) -> dict[str, float]:
    """Low/central/high PM2.5 emitted (tonnes) for a summed FRP (MW)."""
    return {k: round(pm25_kg(frp_mw_total, d) / 1000.0, 3) for k, d in DURATIONS_S.items()}
