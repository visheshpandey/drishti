# Drishti (दृष्टि)

*Satellite vision for India's air, land and cities.*

**Satellite + AI environmental forensics for India.** Trace a city's smoke to the districts it came from, catch
illegal mining and forest loss, and find the neighbourhoods that overheat (and how many trees would fix them),
all from free satellite data.

| Layer | Question | Method | Data |
|---|---|---|---|
| **Air Trace** | Whose smoke is in my city's air today? | 27-member back-trajectory ensemble + space-time fire matching + 7-day PM2.5 regression | NASA FIRMS VIIRS, Open-Meteo, OpenAQ / CAMS |
| **Land Watch** | Where is land being dug or cleared illegally? | Change-vector analysis + spectral rules + lease-boundary check | Sentinel-2 L2A |
| **City Lens** | Which wards overheat, and what would trees do? | Landsat LST, Getis-Ord Gi* hot spots, locally fitted cooling model, simulator | Landsat 8/9 C2 L2 |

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
