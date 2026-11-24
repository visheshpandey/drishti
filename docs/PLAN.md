# Drishti: end-to-end plan

## 1. What we are building

**One line:** Drishti uses free satellite data and AI to trace pollution to its source, catch illegal mining and
forest loss, and show which city neighbourhoods overheat and how many trees would fix it.

**Why it wins on judging criteria**

| Criterion | How Drishti answers it |
|---|---|
| Innovation | Links source → spread → city impact in one tool. Existing tools each do one part: IITM DSS (source shares, no fire-level tracing), the Mining Surveillance System (mining only), Global Forest Watch (forest only). |
| Technical depth | 27-member trajectory ensemble, space-time fire matching, change-vector analysis with spectral rules, robust regression, Getis-Ord Gi* hot spots. |
| Feasibility | Runs today on free APIs (NASA FIRMS, Open-Meteo, OpenAQ, Planetary Computer). Works offline in demo mode, so the demo never breaks. |
| Impact | Output is a one-page evidence brief that names districts, sites and wards to act on. |
| Honesty | Every response says whether it is live or demo. The fire share of PM2.5 is only shown when the statistics support it (R² ≥ 0.3). |

## 2. Users and use cases

| User | Question | Layer |
|---|---|---|
| CAQM / state pollution board | Which districts' fires hit Delhi today? Where to send enforcement teams? | Air Trace |
| District mining officer, NGT petitioner | Is this pit inside a legal lease? When did it appear? | Land Watch |
| Municipal corporation, urban forestry | Which wards need trees first, and how many? | City Lens |
| Journalists, citizens | What is in my air today and why? | Evidence brief |

## 3. Scope

**In (Round 2 prototype)**
- Air Trace: 5 preset cities, 24–96 h look-back, ensemble trajectories, district-level source ranking, 7-day PM2.5 check, animated air flow.
- Land Watch: 3 preset AOIs, before/after Sentinel-2, 3 change classes, lease upload and check, before/after swipe.
- City Lens: Landsat heat grid, hot-spot statistics, live tree-planting simulator with cell selection.
- Evidence brief (printable HTML → PDF).
- Demo mode, tests, Docker, CI.

**Out (roadmap)**
- Vertical transport and chemistry (full HYSPLIT / WRF-Chem).
- SAR (Sentinel-1) for cloudy-season mining detection.
- Deep-learning segmentation for mining (needs labelled data).
- User accounts, alert subscriptions, WhatsApp/SMS push.

## 4. Architecture (summary, details in ARCHITECTURE.md)

```
React + MapLibre  ──HTTP/JSON──►  FastAPI
                                   ├─ services (live → fallback to demo, provenance)
                                   ├─ engines  (trajectory, air_trace, land_watch, city_lens)
                                   ├─ connectors (FIRMS, Open-Meteo, OpenAQ, Planetary Computer STAC)
                                   └─ SQLite TTL cache
```

## 5. Build timeline

Round 2 (prototype) runs 18–28 Nov and the finale is on 29 Nov (dates from the Unstop listing; re-check the
portal for the exact submission fields).

| Day | Goal | Done when |
|---|---|---|
| **Tue 24 Nov** | Get keys and run locally | FIRMS MAP_KEY + OpenAQ key in `.env`; `make dev` shows LIVE badge on Air Trace |
| **Wed 25 Nov** | Validate Air Trace on real data | Run Delhi for 1–16 Nov; fill the validation table (§7) against IITM DSS stubble shares |
| **Thu 26 Nov** | Land Watch + City Lens live | `pip install -r requirements-geo.txt`; real Sentinel-2 alerts on Yamunanagar AOI; real Delhi LST map; screenshots saved |
| **Fri 27 Nov** | Deploy + record | Public URL live (Render / Hugging Face Spaces / Railway); 3-minute demo video recorded from DEMO_SCRIPT.md |
| **Sat 28 Nov** | Submit | GitHub repo public, README polished, video + URL + deck submitted on Unstop before the deadline |
| **Sun 29 Nov** | Finale | 3-minute pitch rehearsed twice; backup video downloaded offline; demo mode tested with Wi-Fi off |

**If time runs short, cut in this order:** live City Lens (keep demo) → live Land Watch (keep demo) → extra cities.
Never cut: live Air Trace, the provenance badge, the evidence brief.

## 6. Submission checklist

- [ ] Public GitHub repo with this README, screenshots and the demo GIF at the top
- [ ] Live URL (demo mode is fine if keys hit limits, the badge says so)
- [ ] 3-minute video (script in DEMO_SCRIPT.md)
- [ ] Updated deck: add one slide with real screenshots and the validation table
- [ ] `.env` NOT committed (only `.env.example`)
- [ ] All tests green in GitHub Actions

## 7. Validation plan

| Check | Method | Target |
|---|---|---|
| Air Trace vs IITM DSS | For each day 1–16 Nov, compare Drishti fire-linked share with the DSS stubble share reported in news (e.g. 16.2% on 4 Nov, 22.4% on 12 Nov) | Same direction of day-to-day change on ≥ 70% of days; Pearson r reported honestly |
| Trajectory sanity | Compare central path with NOAA HYSPLIT web run for one date | End point within ~100 km after 48 h |
| Land Watch precision | Manually inspect 20 alerts in Google Earth historical imagery | ≥ 70% true change |
| City Lens model | Leave-one-out R² by zone; compare cooling per 10% canopy with literature | Same order of magnitude as published LST studies |

Record results in `docs/VALIDATION.md` as you go. Judges trust a tool that reports its own error.

## 8. Risks

| Risk | Mitigation |
|---|---|
| API down / rate limited during judging | SQLite cache + automatic demo fallback, clearly labelled |
| Cloudy Sentinel-2 in monsoon | 30-day composite window, SCL mask; SAR on roadmap |
| "Is this just a dashboard?" | Show the engines: ensemble, timing window, CVA, Gi*, fitted model; show the tests |
| Over-claiming attribution | Share only shown when R² ≥ 0.3; brief carries limits section |
| Heavy geo dependencies fail to install | Core runs without them; geo extras optional |

## 9. After the hackathon

1. Add Sentinel-1 SAR for monsoon-season mining.
2. Daily scheduled job that emails district-level fire rankings to subscribers.
3. Partner with an NGO (e.g. sand-mining watchdogs) for labelled sites → train a U-Net segmenter.
4. Ward boundaries from municipal open data for City Lens.
