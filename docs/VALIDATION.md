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

## F. Ask Drishti (Gemini gemini-2.5-flash, function calling, DRISHTI_MODE=demo)
Real runs against the Gemini API on 2026-12-06 (script drove `agent.run` with the real client; all tools ran on demo data). "Numbers" = every figure in the answer checked by hand against the tool's actual JSON output (re-run of the same tool). All answers correctly said the figures are synthetic demo data, except where noted.

| # | Question | Tools called | Numbers match tool output | Result |
|---|---|---|---|---|
| 1 | Which district is the biggest source of smoke reaching Delhi today? | air_trace | Firozpur 17.2%, Mansa 11.3%, Fatehabad 9.9% match; wording calls it "fire-linked PM2.5 share" (it is share of fire influence) | PASS (minor wording) |
| 2 | आज दिल्ली की हवा में धुआँ कहाँ से आया? (Hindi) | air_trace | 234.4, 104.7 ug/m3 (44.7%), 285 fires, top-3 sources all match; answered in Hindi; one stray garbled word ("वायू के मुख्य स्रोत") | PASS (minor language slip) |
| 3 | Which 5 districts in India have the highest estimated PM2.5 today? | pm_map | 117.5, 112.1, 111.9, 111.4, 110.2 and names match; stated date 2026-12-05 (latest map date) | PASS |
| 4 | Ludhiana ka PM2.5 aaj kitna hai aur kya wahan monitor hai? (Hinglish) | pm_map(district) | 59.4 ug/m3, monitor present, 15 km match; replied in Hinglish | PASS |
| 5 | What is the 48-hour smoke forecast for Chandigarh? | smoke_forecast(city) | peak 0.1 ug/m3 increment, risk low, 0.1% of ref, peak 2026-12-07T01:00Z match; replied in Hinglish to an English question | PASS on numbers, FAIL on language-matching |
| 6 | अगले 48 घंटों में किन शहरों में धुएँ का ख़तरा सबसे ज़्यादा है? (Hindi) | smoke_forecast | Bathinda, Agra, Delhi, Gurugram, Hisar (all "high") correct; 133.8 / 120 / 106.2 ug/m3 match the tool's peak PM2.5 increment but the answer presents them as plain PM2.5 levels; one Chinese character slipped into the Hindi text | FAIL (mislabelled quantity, language glitch) |
| 7 | If burning stopped in the top two upwind fire districts, how much would Delhi's PM2.5 fall? | air_trace, what_if | 234.4 to 204.6 ug/m3 (fall 29.77) match; assumed 100% reduction (reasonable, stated) | PASS |
| 8 | What illegal mining or land-change alerts are there along the Yamuna near Yamunanagar? | land_watch | 5 alerts, 4 high priority, 37.62 / 20.05 / 19.83 ha, 3 riverbed alerts (1 inside lease), Rs 7,98,48,000 central royalty loss match; answered in Hinglish to an English question | PASS on numbers, FAIL on language-matching |
| 9 | How much cooler would Delhi get with +10 pp canopy on the 25 hottest cells (summer)? | simulate_trees | 0.97 C LST cooling, 0.39 C air, 25 cells, 62.5 ha, 45.02 to 44.04 C match. First run hit a tool error (a parallel edit left city_service and CitySimRequest briefly inconsistent); the model correctly reported the error instead of inventing a number. Re-run passed. | PASS (on re-run) |
| 10 | What is the weather in Mumbai tomorrow, and which cities can you cover? | list_cities | Correctly declined weather and Mumbai; listed the 17 preset cities | PASS |

Score: 8 / 10 pass. Both failures are language/labelling, not wrong figures: the model sometimes answers in Hinglish to an English question (Q5, Q8) and Q6 presented a fire-linked PM2.5 increment as total PM2.5. Answer text is not deterministic; these are single runs (temperature 0.2), not statistics. Q8's "5 alerts" etc. come from synthetic demo imagery, so correctness here means fidelity to tool output, not to the real world.
