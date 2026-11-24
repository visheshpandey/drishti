# Architecture

```mermaid
flowchart LR
  subgraph Browser
    UI[React + MapLibre<br/>Overview · Air Trace · Land Watch · City Lens]
  end
  subgraph API[FastAPI]
    R[routers/api.py] --> S1[air_service] & S2[land_service] & S3[city_service] & B[report.py]
    S1 --> E1[engines/trajectory.py] & E2[engines/air_trace.py]
    S2 --> E3[engines/land_watch.py]
    S3 --> E4[engines/city_lens.py]
    S1 & S2 & S3 --> T[services/common.Tracker<br/>live → demo fallback + provenance]
    T --> C1[connectors/firms.py] & C2[connectors/openmeteo.py] & C3[connectors/openaq.py] & C4[connectors/stac.py]
    T --> D[demo/synthetic.py]
    C1 & C2 & C3 --> K[(SQLite TTL cache)]
  end
  UI -- JSON --> R
  C1 --> FIRMS[NASA FIRMS]
  C2 --> OM[Open-Meteo winds + CAMS]
  C3 --> OAQ[OpenAQ v3]
  C4 --> PC[Planetary Computer STAC<br/>Sentinel-2 · Landsat]
```

## Layers of the backend

| Folder | Responsibility | Knows about HTTP? |
|---|---|---|
| `connectors/` | Fetch and normalise one upstream API each; cache responses | Yes (outbound) |
| `engines/` | Pure numpy/scipy science. Input arrays, output dicts. Fully unit-tested | No |
| `demo/` | Seeded synthetic inputs with the same shapes as connectors | No |
| `services/` | Pick live or demo per source, call engines, build response, record provenance | No |
| `routers/` | Validation (pydantic), threading, HTTP errors | Yes (inbound) |

Engines never import connectors, so every algorithm can be tested offline with hand-made inputs whose correct
answer is known (`tests/test_engines.py`).

## API

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/api/health` | | mode, which keys are set |
| GET | `/api/meta` | | cities, AOIs |
| POST | `/api/air-trace` | `{city, arrival?, hours_back, members, height_m}` | trajectories, fires, district clusters, 7-day PM2.5 link, provenance |
| POST | `/api/land-watch` | `{aoi, before?, after?, min_patch_ha, leases?}` | alerts, patch polygons, PNG overlays, provenance |
| POST | `/api/city-lens` | `{city, season, cell_m}` | heat grid with Gi* z, cooling model, provenance |
| POST | `/api/city-lens/simulate` | `{city, season, cell_m, canopy_add_pct, target, top_n, cell_ids}` | grid with ΔLST, scenario result |
| GET | `/api/brief?city=&aoi=` | | printable HTML evidence brief |

Interactive docs at `/docs` (Swagger) when the server runs.

## Modes

`DRISHTI_MODE=auto` (default) tries each live source and falls back to demo per source, with a note.
`demo` never touches the network (use for offline judging). `live` fails with 502/503 instead of falling back.

## Performance

| Call | Demo | Live (cold) | Live (cached) |
|---|---|---|---|
| Air Trace, 27 members × 48 h + 7-day history | ~0.8 s | 5–15 s (wind grid + FIRMS) | ~1 s |
| Land Watch, 6 km AOI at 10 m | ~0.4 s | 30–90 s (two composites) | n/a |
| City Lens + simulate | ~0.4 s, then ~0.1 s per slider move | 60–120 s first time | in-process cache |

## Deployment

Single container: the root `Dockerfile` builds the frontend and serves `frontend/dist` from FastAPI, so one
URL serves both UI and API. Works on Render, Railway, Fly.io or Hugging Face Spaces (Docker SDK, port 8000).
