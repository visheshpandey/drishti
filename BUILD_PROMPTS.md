# Drishti: build prompts for Claude Code

## How to use this file

1. Unzip `drishti.zip`, open a terminal in the `drishti/` folder.
2. `git init && git add . && git commit -m "baseline"` (so every phase can be reviewed and rolled back).
3. `cp .env.example .env` and fill in the keys you have (FIRMS, OpenAQ, later the LLM key).
4. Start Claude Code in that folder: `claude`. It reads `CLAUDE.md` automatically (the project rules).
5. Paste **one phase at a time**, in order. Wait for it to finish, check the "Done when" list yourself,
   then start a new session (`/clear`) and paste the next phase.
6. After each phase: `make test`, `cd frontend && npm run build`, open the app, click through the new feature.

| Phase | Features | Suggested dates |
|---|---|---|
| 0 | Baseline check + city list expansion | 24 Nov |
| 1 | #4 health, #13 emissions, #5 ₹ mining loss, #2 what-if | 24–26 Nov |
| 2 | #1 48-hour smoke forecast | 27–28 Nov |
| 3 | #3 AI PM2.5 map for every district + #14 monitor-gap optimiser | 28–30 Nov |
| 4 | #7 evidence pack PDF + #6 Ask Drishti assistant | 30 Nov–1 Dec |
| 5 | #8 kilns, #10 NO2, #11 heat vulnerability, #12 cool roofs, #9 radar | 2–4 Dec |
| 6 | Tier 3 polish, final QA, docs, deploy | 4–5 Dec |

Keep 6 Dec as buffer for submission only.

---

## Phase 0: baseline and setup

```
Read CLAUDE.md, README.md, docs/ARCHITECTURE.md and docs/METHODOLOGY.md, then skim every file in
backend/app and frontend/src so you understand the current design (Tracker/provenance, engines, demo mode).

Tasks:
1. Run `make test` and `cd frontend && npm install && npm run build`. Report results. Fix anything broken first.
2. Expand backend/app/regions.py CITIES from 5 to these 17 Indo-Gangetic Plain cities (keep existing ids):
   delhi, gurugram, noida, ghaziabad, faridabad, chandigarh, ludhiana, amritsar, jalandhar, bathinda,
   hisar, panipat, meerut, agra, lucknow, kanpur, patna. Use accurate city-centre coordinates, a City Lens
   bbox of roughly ±0.15–0.25 deg around the centre, and a fire_bbox that covers Punjab+Haryana+west UP
   (72.5,27.0,79.5,32.6) for cities west of 80E, and (74.0,23.5,88.5,31.8) for cities east of it.
3. Add backend/app/health.py now (Phase 1 uses it everywhere):
     cigarettes_per_day(pm25_ugm3) = pm25 / 22.0
       (Berkeley Earth rule of thumb: 22 ug/m3 PM2.5 for a day ~ 1 cigarette;
        source https://berkeleyearth.org/air-pollution-and-cigarette-equivalence )
     aqi_category_india(pm25_24h) using CPCB NAQI PM2.5 breakpoints:
       0-30 Good, 31-60 Satisfactory, 61-90 Moderate, 91-120 Poor, 121-250 Very Poor, >250 Severe
     guideline_multiple(pm25) = pm25 / 15 (WHO 2021 24-hour guideline 15 ug/m3)
   Unit tests for all three.
4. Commit: "chore: baseline + city list + health helpers".

Done when: tests and build green; /api/meta returns 17 cities; health helpers tested.
```

---

## Phase 1: quick wins (#4, #13, #5, #2)

```
Implement four features. Follow CLAUDE.md rules for each (engine + demo + endpoint + types + UI + tests + docs).

### #4 Health in plain language
- Every PM2.5 value returned by the API gets companion fields: cigarettes_per_day, naqi_category,
  who_multiple (use app/health.py). Add them to Air Trace pm25 series and summary.fire_share
  (fire-linked ug/m3 -> "fire smoke = N cigarettes today").
- Frontend: a reusable <HealthBadge pm25={x}/> showing "≈ N cigarettes/day · Very Poor · 8x WHO".
  Show it on Air Trace stat cards and in the PM2.5 chart tooltip. Footnote: "Approximate, Berkeley Earth".
- Tests: 22 ug/m3 -> 1.0; category boundaries.

### #13 Emissions per district from fire radiative power
- New engine app/engines/emissions.py:
    dry_matter_kg = FRP_MW * duration_s * 0.368          # Wooster et al. 2005, 0.368 kg per MJ of FRE
    pm25_kg      = dry_matter_kg * EF_PM25_G_PER_KG / 1000
    EF_PM25_G_PER_KG = 8.8 (rice straw, non-pile burning; https://pmc.ncbi.nlm.nih.gov/articles/PMC6108186/table/T2)
  FRP is in MW = MJ/s. Each VIIRS detection is a snapshot, so duration is an assumption: default 3600 s,
  return low/central/high for 1800/3600/7200 s. Verify the 0.368 constant against Wooster et al. (2005, JGR)
  and put the citation in METHODOLOGY.md.
- Add per-cluster `pm25_tonnes` {low, central, high} to Air Trace clusters and a total in summary.
- UI: column "PM2.5 emitted (t, est.)" in the source list; tooltip shows the assumption.
- Tests: 1 fire, 10 MW, 3600 s -> 13,248 kg dry matter -> 116.6 kg PM2.5.

### #5 Rupee revenue lost to illegal mining
- New data file backend/app/data/royalty_rates.json, each entry with source URL:
    punjab:  royalty 60, emf 6, dmf 20 (Rs/tonne)  https://minesandgeology.punjab.gov.in/pdf/Sand-and-Gravel-Mining-policy-22.pdf
    haryana: royalty 50, price 56 (Rs/tonne), from NGT-cited case https://future.indiankanoon.org/doc/149428005/
    default: use haryana values, flagged "assumed".
  Map each AOI to a state in regions.py (yamuna-yamunanagar -> haryana, aravalli-faridabad -> haryana,
  hasdeo -> chhattisgarh with default).
- New engine app/engines/mining_value.py:
    volume_m3 = area_m2 * depth_m ; tonnes = volume_m3 * bulk_density (default 1.6 t/m3, adjustable 1.4-1.8)
    royalty_loss = tonnes * (royalty + emf + dmf) ; market_value = tonnes * price (if known)
  Apply only to alerts with kind in (riverbed_mining, excavation) and inside_lease is not True.
  Return low/central/high for depth 1.5 / 3 / 6 m (user can override depth via request field depth_m).
- Land Watch response: per-alert `value_estimate` and summary `total_royalty_loss_inr` {low, central, high}.
- UI: banner "Estimated royalty loss: ₹X crore (range ₹A–₹B crore)", depth slider (1–10 m) that re-requests,
  ₹ per alert in the list. Indian number formatting (lakh/crore).
- Tests: 1 ha * 3 m * 1.6 t/m3 = 48,000 t; Punjab rate -> Rs 41,28,000.

### #2 "What if this district stopped burning?"
- Add an in-process LRU cache in air_service keyed by (city, arrival, hours_back, members, height) that keeps
  fires, per-fire influence, cluster membership, the 7-day FII series and the fitted fire_share coefficients.
- New endpoint POST /api/air-trace/what-if
    {city, arrival?, hours_back, reductions: {"<cluster label>": 0..100 percent}}
  Recompute today's FII with each district's fire influence scaled by (1 - reduction/100).
  If fire_share.reliable: delta_pm = b1 * (FII_new - FII_old); pm_after = pm_today + delta_pm;
  return delta cigarettes too. If not reliable: return only influence change %, and say why.
- UI: on Air Trace, each source bar gets a toggle and a 0–100% slider; a result card
  "Delhi PM2.5 today 176 → 151 µg/m³ (−25 · −1.1 cigarettes)"; button "Stop top-3 districts".
  Map dims the fires of switched-off districts.
- Tests: 100% reduction everywhere -> delta equals -today_fire_ugm3; 0% -> 0; unreliable fit -> no pm numbers.

Update docs/METHODOLOGY.md (one section per feature) and README feature table. Commit per feature.

Done when: all four visible in the UI in demo mode; tests green; build green; screenshots checked at
1440px and 390px.
```

---

## Phase 2: 48-hour smoke forecast (#1)

```
Build an early-warning layer: where will smoke from today's fires go in the next 48 hours?

Backend
1. engines/trajectory.py: add forward_trajectory() and forward_ensemble() mirroring the backward versions
   (same Heun RK2, same WindField; sign of the step flipped). Tests: uniform westerly 10 km/h, 24 h ->
   parcel ends ~240 km east.
2. connectors/openmeteo.py: fetch_wind_forecast(bbox, hours_ahead) using the forecast API with
   forecast_days=3, hourly wind_speed_80m,wind_direction_80m, plus boundary_layer_height (used for a
   mixing-height dilution factor, clip 200-3000 m). Same chunked multi-coordinate pattern as fetch_wind_grid.
3. engines/smoke_forecast.py (puff model):
   - Sources: fires from the last 24 h grouped into 0.25 deg cells; per cell strength = sum FRP.
     Persistence assumption: each source keeps emitting for the next 24 h with a diurnal shape peaking
     13:00-16:00 IST (use a normalised curve; document it). Make the assumption explicit in the response.
   - Release one puff per source per hour for 24 h; advect each puff forward with forecast winds for
     up to hours_ahead (default 48). Puff mass ~ FRP * diurnal weight; decay exp(-age/48 h);
     horizontal sigma = 8 km + 1.5 km/h * age (same constants as air_trace); dilution ~ 1000 / BLH.
   - For each city in CITIES, sum puff contributions per hour -> smoke_index time series.
   - Convert to an expected fire-linked PM2.5 increment where a city has a reliable fire_share fit
     (reuse Air Trace b1 scaling); otherwise show only index + risk band.
   - Risk bands from the index relative to the 7-day max FII of that city: low <25%, moderate 25-60%,
     high >60%. Document this.
   - Return hourly puff positions (thinned) for animation.
4. Demo: synthetic forecast winds (reuse demo_wind with a different seed) so it works offline.
5. Endpoint POST /api/smoke-forecast {hours_ahead: 24|48, cities?: [...]} ->
   {cities: [{id, name, series:[{t, index, pm25_increment?}], peak_t, peak_risk}], puffs_by_hour, assumptions,
   provenance}.

Frontend
- New tab "Forecast" (between Air Trace and Land Watch).
- Map: animated smoke puffs over 48 h with a time slider and play button; cities coloured by peak risk.
- Side panel: ranked list "Cities at risk tomorrow" with peak time (IST), risk band, estimated PM2.5
  increment and cigarettes where available; a sparkline per city.
- Banner: "Forecast assumes today's fires keep burning. Estimate, not an official forecast."

Validation
- Add scripts/forecast_hindcast.py: run the forecast from day D using *analysis* winds for D..D+2, compare
  the predicted Delhi smoke index with the Air Trace FII actually computed for D+1 and D+2. Write results
  to docs/VALIDATION.md section E.

Done when: tab works in demo mode; puff animation smooth (<16 ms/frame for 2000 puffs); tests for
forward advection, puff decay and city ranking; docs updated.
```

---

## Phase 3: AI PM2.5 map for every district (#3) + monitor-gap optimiser (#14)

```
Context: >64% of India's 742 districts have no continuous air-quality monitoring
(CSE State of India's Environment 2026). Build an ML model that estimates daily PM2.5 for every district,
with honest validation. Published benchmark for comparison: Stanford 10 km India dataset, spatial-CV
R² 0.67 (https://zenodo.org/records/13694585).

Data (put downloaders in backend/scripts/, cached files in backend/data/, gitignored if >5 MB):
1. District boundaries: datameet/maps (GitHub) India districts. Simplify geometry (tolerance ~0.01 deg),
   compute centroids, save data/districts.geojson with id, name, state. Check the licence and note it.
2. Labels: OpenAQ v3 daily PM2.5 for all India locations with PM2.5 sensors (/v3/locations?iso=IN&parameters_id=2,
   then /v3/sensors/{id}/days) for the last 120 days. Drop days with <18 hourly values if coverage is given;
   drop values <2 or >1000. Cache everything.
3. Features per (location, day):
   - CAMS PM2.5 daily mean (Open-Meteo air quality API) at the point
   - Meteorology daily means (Open-Meteo): temperature_2m, relative_humidity_2m, wind_speed_10m,
     boundary_layer_height (min and mean)
   - Upwind fire load: sum of FRP of FIRMS fires in the last 48 h within 400 km, weighted by
     cos(angle between fire bearing and upwind direction) clipped at 0, divided by distance
   - lat, lon, day-of-year (sin/cos), weekday
   - Optional if geo extras installed: Sentinel-5P tropospheric NO2 (phase 5 connector) at 0.1 deg
4. Model: scikit-learn HistGradientBoostingRegressor on log1p(PM2.5) plus two quantile models
   (loss="quantile", alpha 0.1 and 0.9) for an 80% interval. Add scikit-learn to requirements-ml.txt.
5. Validation that judges can trust:
   - Spatial block CV: GroupKFold(5) grouped by 1x1 deg cells of the station (no station leakage).
   - Report R², RMSE, MAE, bias, and the same metrics for the baseline "CAMS alone".
     The model must beat the baseline; if not, report it plainly and stop to discuss.
   - Interval coverage of the 80% band.
   - Save models/pm25_model.joblib and models/model_card.json (metrics, features, training dates, n stations,
     n samples, data sources, limitations).
6. Prediction: endpoint GET /api/pm-map?date=YYYY-MM-DD -> districts GeoJSON with pm25, p10, p90,
   cigarettes_per_day, naqi_category, has_monitor (bool), n_monitors. Cache per date.
7. Demo mode: synthetic stations sampled from a smooth field + CAMS-like biased copy; the pipeline must
   train and run end to end offline in <30 s.

Frontend: new tab "PM2.5 Map": district choropleth (NAQI colours), toggle "only districts without monitors",
hover card with estimate, 80% range, cigarettes, nearest monitor; side panel with model card metrics
(R², RMSE vs CAMS baseline) and a "How this works" box.

### #14 Monitor-gap optimiser
- Population: WorldPop 2020 constrained 100 m for India (or GHSL if WorldPop is not reachable; stop and ask
  if neither). Crop to the selected city bbox and aggregate to 500 m.
- Monitors: OpenAQ locations in India with PM2.5 (store data/monitors.geojson).
- engine monitor_gap.py: covered = within R km of any monitor (default 2 km, adjustable 1-5).
  Greedy maximum-coverage placement of k new sensors (default 5) maximising uncovered population x
  predicted PM2.5 (from the model, or CAMS if the model is missing). Return proposed sites, people newly
  covered, % coverage before/after.
- Endpoint POST /api/monitor-gap {city, k, radius_km}. UI: in PM2.5 Map tab, city mode with monitors,
  uncovered area shading and numbered proposed sites.
- Tests: toy grid where the optimal site is known; greedy picks it first.

Done when: model card metrics are real (from your CV run, not invented), the tab works live and in demo, tests
green, METHODOLOGY section written with the exact feature list and CV design.
```

---

## Phase 4: evidence pack (#7) + Ask Drishti assistant (#6)

```
### #7 Complaint-ready evidence pack (PDF)
- Use WeasyPrint (HTML -> PDF, correct Devanagari shaping via HarfBuzz) with Noto Sans + Noto Sans Devanagari
  fonts bundled in backend/app/assets/fonts (check OFL licence). Add to requirements-pdf.txt; add apt packages
  (libpango-1.0-0, libpangoft2-1.0-0, libharfbuzz0b, fonts-noto-core) to the Dockerfile. If WeasyPrint is not
  installed, the endpoint returns the HTML version with a note (never a 500).
- GET /api/evidence/land/{aoi}/{alert_id}.pdf containing:
  1. Case ID (DRISHTI-<aoi>-<alert>-<yyyymmdd>), generated time (IST), Drishti version, data mode banner.
  2. Location: lat/lon (6 dp), nearest district (gazetteer), Google Maps + OpenStreetMap links, a QR code
     (qrcode lib) to the live app view of this alert.
  3. Before / after true-colour crops around the patch (patch outline drawn), plus change-class map crop.
  4. Evidence table: dates of both composites, scene IDs, cloud-free %, NDVI/BSI/MNDWI before/after,
     change z-score, area (ha), confidence, lease status, rule that fired.
  5. Estimated royalty loss with assumptions (from Phase 1).
  6. Integrity: SHA-256 of the canonical JSON of the evidence data, printed on every page footer.
  7. Methodology and limits (short), "lead for field verification, not proof".
  8. Drafted complaint letter, English and Hindi, addressed to the District Mining Officer (cc State
     Pollution Control Board), with placeholders [Complainant name], [Address], [Phone]; cites the
     coordinates, dates, area and attaches this report. Neutral, factual tone; no accusations of named people.
- GET /api/evidence/air/{city}.pdf: today's Air Trace summary, trajectory map image (render with matplotlib,
  no basemap tiles needed), top districts table with fires, FRP, PM2.5 emitted (est.), share, what-if result for
  stopping the top 3, and a letter to the State Pollution Control Board / CAQM.
- UI: "Download evidence pack" button on each Land Watch alert and on Air Trace.
- Tests: PDF bytes start with %PDF; hash stable for identical inputs; Hindi letter text present in the HTML.

### #6 Ask Drishti (AI assistant, Hindi + English)
- Backend app/assistant/: provider-agnostic LLM client with tool calling. Implement Anthropic first
  (env ANTHROPIC_API_KEY, LLM_MODEL default "claude-sonnet-5-5"); keep an interface so Gemini/OpenAI can be
  added. Lazy-import the SDK; if no key, /api/ask returns 503 with a friendly message and the UI hides the chat.
- Tools (thin wrappers over existing services, return compact JSON):
  air_trace(city, date?), what_if(city, reductions), smoke_forecast(city?), pm_map(district|state, date?),
  land_watch(aoi), city_lens(city), simulate_trees(city, canopy_add_pct, top_n), list_cities(), list_aois().
- System prompt rules: answer only from tool results; quote numbers with units and the date; always state
  if provenance is demo/mixed; say "I don't know" when tools can't answer; reply in the user's language
  (Hindi, English or Hinglish, detect automatically); max 6 tool calls; 2-5 short sentences plus an optional
  bullet list; suggest one follow-up question.
- POST /api/ask {question, history?} -> {answer, tool_calls:[{name,args,ms}], cards:[...]} where cards are
  small structured results the UI can render (e.g. top districts, forecast for a city) with a "Show on map"
  action that switches tab and sets state.
- Frontend: floating "Ask Drishti" button on every page opening a chat drawer; 6 suggested questions
  (3 English, 3 Hindi, e.g. "आज दिल्ली की हवा में धुआँ कहाँ से आया?"); shows which tools were used.
- Tests: mock the LLM client; verify the tool loop, argument validation, max-call cap, tool error handling,
  and that demo provenance is passed through.

Done when: a PDF opens correctly with Hindi text rendered properly (check visually); assistant answers 10 test
questions in demo mode with correct numbers (write them to docs/VALIDATION.md section F with pass/fail).
```

---

## Phase 5: technical depth (#8, #10, #11, #12, #9)

```
Do these in order; each is independent. Stop and report if a dataset is unavailable or its licence forbids use.

### #8 Brick kilns on the air path
- Find the official SentinelKilnDB release (NeurIPS 2025 Datasets & Benchmarks, 62,671 hand-validated kilns
  in South Asia). Check the licence. Download kiln locations + type for India, save data/kilns.parquet
  (lat, lon, type, source). If it is not downloadable, stop and report.
- Air Trace: score kilns with the same plume-corridor weight as fires (no FRP: weight 1 per kiln, type factor
  documented as an assumption, operating season Nov–Jun flag). Return kilns_on_path count by district and a
  map layer. UI: toggle "Brick kilns" layer; card "N kilns on today's air path (top districts)".
- Never present kiln influence as a % of PM2.5.

### #10 Satellite NO2 layer (Sentinel-5P TROPOMI)
- Planetary Computer collection sentinel-5p-l2-netcdf, product NO2. Variable
  nitrogendioxide_tropospheric_column, keep qa_value >= 0.75. Grid to 0.05 deg over the region (oversampling
  mean of 14 days) to reveal point sources.
- Hotspots: Gi* on the gridded mean (reuse city_lens.getis_ord_gi_star) + local maxima.
- Context: WRI Global Power Plant Database (CC BY 4.0) for India; label each hotspot with the nearest plant
  within 15 km if any.
- Endpoint GET /api/no2?bbox&days=14 -> PNG overlay + hotspots. UI: layer toggle on Air Trace and PM2.5 Map.
- Demo: synthetic NO2 field with a few point sources.

### #11 Heat vulnerability by ward
- Ward boundaries where available (datameet Municipal_Spatial_Data for Delhi and others; check licence);
  otherwise use the 500 m grid.
- Population from WorldPop (Phase 3 connector).
- HVI = mean of min-max normalised [LST, population density, 1 - canopy fraction]; also return each component.
  Document the unweighted additive method (as in published Delhi ward HVI studies).
- City Lens: new view "Vulnerability", top-20 wards table, and the simulator option "target most vulnerable".

### #12 Cool roofs in the simulator
- Broadband albedo from Landsat 8/9 SR (Liang 2001 shortwave formula adapted to OLI bands; cite and verify the
  coefficients). Built-up / roof fraction from ESA WorldCover class 50 (built-up) at 10 m aggregated to cells,
  or NDBI as fallback.
- Fit LST = a + b*FVC + c*albedo (Huber, like fit_cooling) -> c is the local cooling per albedo unit.
- Scenario: adoption % of roofs painted cool: delta_albedo_cell = roof_fraction * adoption * (0.6 - albedo_cell)
  (0.6 = assumed aged white-coating albedo; document), delta_LST = c * delta_albedo.
- Simulator gets a second slider "Cool roofs: X% of roofs"; results show trees, roofs and combined effect.
  Context line citing TERI's Bhopal smart-surfaces study (up to 3°C citywide).

### #9 Radar mining detection for cloudy months (Sentinel-1)
- Planetary Computer collection sentinel-1-rtc (VV, VH, gamma0). Median composites before/after, convert to dB.
- Change: log-ratio per band; Otsu threshold on |log-ratio|; rules: new water pit = VV after < -18 dB and
  log-ratio VV < -3 dB near the river; excavation = VH increase with bare-soil texture; document thresholds.
- Fusion in Land Watch: if optical valid_pixel_pct < 60 or user picks "radar", use SAR; if both, flag alerts
  confirmed by both as higher confidence. Show "Detected by: optical / radar / both".
- Demo: synthetic SAR scenes consistent with the optical demo.

Each feature: tests on synthetic data, demo mode, docs, screenshot check. Commit per feature.
```

---

## Phase 6: polish, QA and deploy (Tier 3)

```
1. i18n: react-i18next with en, hi, pa translation files covering every UI string; language switcher in the
   top bar; persist choice. Numbers via Intl with "en-IN".
2. Shareable links: encode tab + key state (city, date, sliders, selected alert) in the URL query; restore on load;
   "Copy link" button.
3. PWA: vite-plugin-pwa, manifest (name Drishti, theme #1F4D3A), icons, offline cache of the app shell and
   demo-mode API responses so the demo works with no internet.
4. Time-lapse: GET /api/timelapse/{aoi}/{alert_id}.gif — monthly Sentinel-2 composites around the patch for
   the last 12 months (imageio), date stamp on each frame; demo frames from the synthetic scenes.
5. Alerts: Telegram bot (HTTP API, env TELEGRAM_BOT_TOKEN) + optional SMTP email. /subscribe <city>,
   /unsubscribe; SQLite subscriptions; daily 07:30 IST job sends tomorrow's smoke risk for the city and new
   high-priority Land Watch alerts. Document how to run the scheduler on the deploy platform.
6. Accuracy page (tab "Accuracy"): renders docs/VALIDATION.md results, the PM2.5 model card, test count and
   known limitations. Judges should see the errors we measured.
7. Full QA pass: run every endpoint in demo and live mode, click every control at 1440px and 390px, check
   console errors, check load time (<3 s first paint on 4G throttling), fix issues.
8. Docs: update README (feature table, screenshots, GIF), ARCHITECTURE (new endpoints), METHODOLOGY (all new
   sections), DEMO_SCRIPT (new 3-minute flow highlighting: forecast, what-if, PM2.5 map, ₹ loss + evidence pack,
   Ask Drishti in Hindi).
9. Deploy the single container (Render / Railway / Hugging Face Spaces). Set env vars. Verify the public URL in
   an incognito window. Record the URL in README.

Done when: everything green, public URL live, DEMO_SCRIPT rehearsed against the live URL.
```

---

## If something goes wrong

- **A phase is too big for one session:** ask Claude Code to "do only #N from the Phase X prompt", then continue.
- **Live API blocked or rate-limited:** keep demo mode working, note it in VALIDATION.md, move on.
- **Model doesn't beat CAMS baseline (Phase 3):** report it honestly in the model card; a tool that admits its
  error beats one that hides it.
- **Running out of time:** cut in this order: #9 radar → Telegram alerts → #12 cool roofs → #10 NO2.
  Never cut: forecast, what-if, PM2.5 map, evidence pack, assistant, provenance badge.
