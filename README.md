# Drishti (दृष्टि)

*Satellite vision for India's air, land and cities.*

**Satellite + AI environmental forensics for India.** Trace a city's smoke to the districts it came from, catch
illegal mining and forest loss, and find the neighbourhoods that overheat (and how many trees would fix them),
all from free satellite data.

| Layer | Question | Method | Data |
|---|---|---|---|
| **Air Trace** | Whose smoke is in my city's air today? | 27-member back-trajectory ensemble + space-time fire matching + 7-day PM2.5 regression | NASA FIRMS VIIRS, Open-Meteo, OpenAQ / CAMS |
| **Air Trace: health, emissions, what-if** | What does this air mean for health, how much PM2.5 do the fires emit, and what if a district stopped burning? | Cigarette/NAQI/WHO equivalents, FRP-based emissions (Wooster 2005), influence-scaling what-if on the fitted PM2.5 slope | Same as Air Trace |
| **Forecast** | Where will today's smoke go in the next 48 h? | Fire-cell puff model (hourly puffs, forward RK2 advection, diurnal emission, BLH dilution), per-city risk bands vs 7-day worst | NASA FIRMS VIIRS, Open-Meteo forecast |
| **Land Watch** | Where is land being dug or cleared illegally? | Change-vector analysis + spectral rules + lease-boundary check | Sentinel-2 L2A |
| **Land Watch: radar fusion** | Can we still see mining in cloudy months? | Sentinel-1 VV/VH log-ratio + rules; alerts tagged optical / radar / both | Sentinel-1 RTC |
| **Land Watch: rupee loss** | How much royalty is lost to unpermitted mining? | Area x depth x density x state royalty rates (low/central/high) | Land Watch alerts + `royalty_rates.json` |
| **City Lens** | Which wards overheat, and what would trees do? | Landsat LST, Getis-Ord Gi* hot spots, locally fitted cooling model, simulator | Landsat 8/9 C2 L2 |
| **City Lens: heat vulnerability** | Which areas are hot, dense and treeless? | Unweighted HVI of LST, population density, 1 - canopy (500 m grid; wards not bundled) | Landsat + WorldPop |
| **City Lens: cool roofs** | What if roofs were painted white? | Liang 2001 albedo, LST ~ FVC + albedo fit, adoption slider next to trees | Landsat 8/9, WorldCover / NDBI |
| **PM2.5 Map** | What is the air quality in every district, including those with no monitor? Where should new sensors go? | HistGradientBoosting + quantile models on CAMS, weather and upwind-fire features, spatial-block CV vs CAMS; greedy monitor-gap optimiser (population x PM2.5) | OpenAQ, CAMS/Open-Meteo, FIRMS, datameet districts, WorldPop |
| **Evidence pack** | Can I hand this to an officer? | Case ID, imagery crops, evidence table, royalty estimate, SHA-256 integrity hash, bilingual (EN/HI) neutral complaint letter; WeasyPrint PDF with HTML fallback | Land Watch / Air Trace results (`GET /api/evidence/land/{aoi}/{alert}.pdf`, `/api/evidence/air/{city}.pdf`) |
| **Ask Drishti** | Can I just ask a question in Hindi or English? | Gemini function calling over the existing services (air_trace, what_if, smoke_forecast, pm_map, land_watch, city_lens, simulate_trees); answers only from tool results; max 6 tool calls; provenance passed through | `POST /api/ask` (needs `GEMINI_API_KEY`; otherwise 503 and the UI hides the chat) |

Every API response carries a `provenance` block, and the UI shows a **LIVE / DEMO** badge, so synthetic numbers are
never mistaken for real ones.

## Quick start (5 minutes)

```bash
git clone https://github.com/<you>/drishti && cd drishti
cp .env.example .env            # add FIRMS_MAP_KEY and OPENAQ_API_KEY for live data (both free)
make install                    # python + node deps
make dev                        # API on :8000, UI on :5173
```

Open http://localhost:5173. Without keys it runs in demo mode with a clearly labelled synthetic scenario.

**One container:**
```bash
docker compose up --build       # http://localhost:8000 serves UI + API
```

**Live Sentinel-2 / Landsat** (Land Watch, City Lens):
```bash
pip install -r backend/requirements-geo.txt
```

**Evidence-pack PDFs** (needs Pango/HarfBuzz; without them the endpoints return HTML instead):
```bash
pip install -r backend/requirements-pdf.txt
```

## Free API keys

| Key | Where | Used for |
|---|---|---|
| `FIRMS_MAP_KEY` | https://firms.modaps.eosdis.nasa.gov/api/map_key/ | Active fires |
| `OPENAQ_API_KEY` | https://explore.openaq.org/register | Observed PM2.5 |
| none | Open-Meteo, Planetary Computer | Winds, CAMS PM2.5, Sentinel-2, Landsat |

## Project layout

```
backend/
  app/
    connectors/   firms, openmeteo, openaq, stac (Planetary Computer)
    engines/      trajectory, air_trace, land_watch, city_lens, indices   <- the science, unit-tested
    demo/         seeded synthetic scenario
    services/     live-or-demo orchestration + provenance
    routers/      FastAPI endpoints
    report.py     printable evidence brief
  tests/          23 tests (engines with known answers + API end-to-end)
  scripts/        backtest.py (validation against published DSS numbers)
frontend/
  src/pages/      Overview, AirTrace, LandWatch, CityLens
  src/components/ map hook, charts, stat cards, provenance box
docs/             PLAN, ARCHITECTURE, METHODOLOGY, DEMO_SCRIPT, VALIDATION
```

## Tests

```bash
make test        # pytest (demo mode, no network)
make build       # type-check + production build of the UI
```

## Docs
- [End-to-end plan and timeline](docs/PLAN.md)
- [Architecture and API](docs/ARCHITECTURE.md)
- [Methodology, limits and references](docs/METHODOLOGY.md)
- [3-minute demo script](docs/DEMO_SCRIPT.md)
- [Validation log](docs/VALIDATION.md)

## Limits (read before using results)
- Trajectories are 2-D kinematic, not a full dispersion model. Use for screening and prioritisation.
- District shares are shares of **fire influence**; the share of city PM2.5 is shown only when R² ≥ 0.3.
- Land Watch alerts are leads for field verification, not proof of illegality.
- City Lens reports surface temperature; the air-temperature effect is smaller (shown as ≈ 0.4×).

## License
MIT. Data remains under its providers' terms (NASA EOSDIS, Copernicus/ESA, USGS, Open-Meteo CC BY 4.0, OpenAQ).
