# Validation log

Fill this in as you test. Judges trust tools that report their own error.

## A. Air Trace vs IITM DSS (Delhi)

Run `make backtest` (writes `backend/backtest_delhi.csv`), then add the DSS stubble-burning share for each day from
the DSS portal or news reports.

| Date | Drishti fire share (%) | Drishti R² | DSS stubble share (%) | Same direction vs previous day? |
|---|---|---|---|---|
| 2026-11-01 | | | 11.5 | |
| 2026-11-02 | | | 8.6 | |
| 2026-11-04 | | | 16.2 | |
| 2026-11-06 | | | ~8 | |
| 2026-11-12 | | | 22.4 | |

DSS figures: CSE analysis reported in Down To Earth / The Wire (1–6 Nov) and Outlook Business (12 Nov).

Summary: direction agreement __ / __ days; Pearson r = __.

## B. Trajectory vs NOAA HYSPLIT
Date: ____  Arrival: Delhi 06:00 UTC, 100 m AGL, 48 h back.
HYSPLIT endpoint: ____ ; Drishti central endpoint: ____ ; distance: ____ km.

## C. Land Watch precision
| Alert ID | Kind | Verified in Google Earth history? | Notes |
|---|---|---|---|
| | | | |

Precision: __ / 20.

## D. City Lens
Cooling per +10 pp canopy (Delhi, summer): ____ °C LST, R² ____.
Compare: published LST-based canopy cooling is typically ~0.1–1.5 °C per 10% canopy depending on city and land use.

## E. 48-hour smoke forecast hindcast (Delhi)
Script: `backend/scripts/forecast_hindcast.py` (forecast from day D at 06:00 UTC using *analysis* winds for D..D+2, i.e. a perfect-wind forecast; predicted Delhi smoke index at D+1 and D+2 06:00 UTC vs Air Trace's Fire Influence Index computed at those times from the fires actually detected).

**Status: live hindcast NOT run.** The run needs `FIRMS_MAP_KEY` (VIIRS fire detections) and none is configured in this environment (`.env` has it empty), so no fire data could be fetched. No hindcast numbers are reported here and none should be inferred from the demo.
- What was run: the script's `--demo` code path on seeded synthetic data (smoke test of the pipeline only). Those numbers are not validation evidence and are deliberately not recorded.
- What was run live: one request to the Open-Meteo forecast API (80 m winds + boundary_layer_height, 3 forecast days) to confirm the connector's response shape.
- Unit tests (`backend/tests/test_smoke_forecast.py`): uniform 10 km/h westerly moves a parcel about 240 km east in 24 h; a puff released 120 km upwind reaches the city about 12 h later; a shallow boundary layer raises the index; no sources gives zero index.
- Known expected bias to look for once run: the persistence assumption ignores fires that start after D, so the forecast should under-predict D+1/D+2 FII; boundary-layer dilution is omitted in the hindcast (analysis connector has no BLH).

To run: `python scripts/forecast_hindcast.py --city delhi --start 2026-11-01 --end 2026-11-14` (needs FIRMS_MAP_KEY).

| Start day | Lead | Predicted index | Air Trace FII | Ratio |
|---|---|---|---|---|
| (not run) | | | | |

Summary: Spearman rho D+1 = __, D+2 = __ ; median predicted/actual = __ (n = __ days).
