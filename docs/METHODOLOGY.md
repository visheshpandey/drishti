# Methodology

Each layer follows the same rule: use a published, explainable method; fit to local data where possible; report
uncertainty; never present a number the data cannot support.

## 1. Air Trace

### 1.1 Inputs
- **Fires:** NASA FIRMS VIIRS 375 m active fires from S-NPP, NOAA-20 and NOAA-21 (three afternoon and three night
  passes a day). Low-confidence detections are dropped. Each fire carries fire radiative power (FRP, MW).
- **Winds:** hourly 80 m winds on a 0.5° grid (Open-Meteo; ERA5 100 m for dates older than ~85 days). 80–100 m is
  closer to the shallow post-monsoon mixing layer that carries smoke than the 10 m surface wind.
- **PM2.5:** daily median of OpenAQ ground sensors within 25 km (observations). CAMS model PM2.5 is the fallback.

### 1.2 Back-trajectory ensemble
Parcels start at the city at the arrival time and are advected backwards with Heun's (RK2) method in 15-minute
sub-steps, with winds trilinearly interpolated in time, latitude and longitude. The ensemble has 27 members:
3 × 3 start points (±0.08°) × 3 wind perturbations (speed ×0.85/1.0/1.15 with ±12° rotation). This mirrors the
meteorological-grid ensemble in NOAA HYSPLIT and gives an uncertainty envelope instead of one line.

**Limit:** 2-D kinematic transport, no vertical motion or chemistry. Acceptable for < 96 h regional transport over
flat terrain; it is a screening tool, not a regulatory dispersion model.

### 1.3 Fire matching
For fire *f* detected *a_f* hours before arrival and member *m*:

    w(f,m) = max over a in [a_f − 4 h, a_f + 2 h] of exp(−d(f, p_m(a))² / 2σ(a)²)
    σ(a)   = 8 km + 1.5 km/h × a
    I(f)   = FRP_f × mean_m w(f,m) × exp(−ā_f / 48 h)

- The time window says the parcel must pass over the fire while it is burning (fires assumed burning 2 h before to
  4 h after detection).
- σ grows with transport age to represent lateral plume spread.
- FRP is proportional to the rate of biomass consumed (Wooster et al., 2005), so it weights emission strength.
- exp(−a/48 h) represents dilution and deposition.

Influences are summed by nearest district centroid; `share_pct` is a district's share of **total fire influence**,
not of city PM2.5.

### 1.4 How much of the city's PM2.5 is from fires?
Over the last 7 days we fit, with non-negative least squares:

    PM2.5_day = b0 + b1 × FII_day        (FII = Σ I(f) for that day's arrival)

`b0` is the non-fire baseline; `b1 × FII_today / PM2.5_today` is today's fire-linked share. It is shown only when
R² ≥ 0.3 with ≥ 5 days; otherwise the UI says the link is too weak. Seven days is short, so treat this as an
indicator. For context, IITM's Decision Support System reported stubble-burning shares of 16.2% on 4 Nov 2026
and 22.4% on 12 Nov 2026 for Delhi, which is the scale Drishti should reproduce in validation.

### 1.5 Health in plain language

Every PM2.5 value in the Air Trace response gets companion fields from `app/health.py`: `cigarettes_per_day = PM2.5 / 22` (Berkeley Earth rule of thumb that a day at 22 ug/m3 is about one cigarette; approximate, https://berkeleyearth.org/air-pollution-and-cigarette-equivalence), the CPCB NAQI PM2.5 category (Good <=30, Satisfactory <=60, Moderate <=90, Poor <=120, Very Poor <=250, Severe above) and `who_multiple = PM2.5 / 15` (WHO 2021 24-hour guideline). For the fire-linked increment only the cigarette figure is shown, since a NAQI category is defined for total PM2.5, not an increment.

### 1.6 Emissions from fire radiative power

Per fire: `dry matter (kg) = FRP (MW) x duration (s) x 0.368` (Wooster et al. 2005, J. Geophys. Res. 110, D24311: 0.368 kg biomass per MJ of fire radiative energy), then `PM2.5 (kg) = dry matter x 8.8 g/kg / 1000` (rice straw, non-pile burning emission factor, https://pmc.ncbi.nlm.nih.gov/articles/PMC6108186/table/T2). A VIIRS detection is a snapshot, so burn duration is an assumption: 1800 / 3600 / 7200 s give the low / central / high values. Worked check: 1 fire, 10 MW, 3600 s = 13,248 kg dry matter = 116.6 kg PM2.5. Reported per district cluster and as a total over all fires in the window. These are emission estimates, not concentrations; the 0.368 constant was not re-verified against the paper in this build and should be checked against the citation.

### 1.7 What-if: "this district stopped burning"

The trace (per-fire influence, district membership, 7-day FII series and fitted coefficients) is held in a small in-process LRU cache keyed by (city, arrival, hours_back, members, height). `POST /api/air-trace/what-if` scales each named district's fire influence by `1 - reduction/100`, takes the remaining fraction of today's influence and applies it to today's FII (`FII_new = FII_today x remaining`). If the 7-day fit is reliable, `delta PM2.5 = b1 x (FII_new - FII_today)` and `PM2.5_after = PM2.5_today + delta`; the cigarette change follows. If the fit is not reliable only the change in fire influence is returned, with the reason. This is a statistical estimate under the fitted linear relationship, not a chemical transport simulation; it ignores non-linear chemistry and changes in other sources.

### 1.8 48-hour smoke forecast (Forecast tab)
Forward-looking counterpart of Air Trace: where will smoke from today's fires go?
- **Winds**: Open-Meteo forecast API, `forecast_days=3`, hourly 80 m wind speed/direction and `boundary_layer_height` (BLH) on a 0.5 deg grid, cached 10 minutes. Forward trajectories (`forward_trajectory`, `forward_ensemble`) use the same Heun RK2 integrator and `WindField` as the back-trajectories with the step sign flipped.
- **Sources**: VIIRS fires of the last 24 h grouped into 0.25 deg cells (at most 250, strongest first); strength = sum of FRP (MW), position = FRP-weighted centroid.
- **Persistence assumption (stated in every response)**: each source keeps emitting for the next 24 h. Emission follows a diurnal curve, Gaussian centred on 14:30 IST with sigma 2.5 h plus a 10% overnight floor, normalised to sum to 1 over 24 h (peak hours 13:00-16:00 IST). This shape is an assumption informed by the afternoon peak of crop-residue burning in satellite records, not a fitted result. One puff per source per hour, mass = strength x diurnal weight.
- **Transport and decay**: puffs are advected with the forecast winds; mass decays exp(-age / 48 h); horizontal sigma = 8 km + 1.5 km/h x age. These are the Air Trace constants (read from `engines/air_trace.py`), so the index shares units with Air Trace's Fire Influence Index (FII).
- **City smoke index** at hour t = sum over puffs of mass x decay x exp(-d^2 / 2 sigma^2) x dilution. Dilution is `1000 m / BLH` with BLH clipped to 200-3000 m; the service divides by the city's mean forecast BLH instead of 1000 m so the factor averages about 1 over the window and stays comparable with FII (which has no mixing-height term). The index is the mean of three wind members (central, speed x0.85 with -12 deg veer, speed x1.15 with +12 deg veer).
- **Risk bands**: peak index relative to that city's maximum FII over the last 7 days (same engine call pattern as Air Trace, 5-member ensembles): low < 25%, moderate 25-60%, high > 60%. Cities whose 7-day max FII is below 1 MW-equivalent have no fire history to rate against and are shown as "not rated".
- **PM2.5 increment**: shown only when the Air Trace fire-share regression for that city is reliable (R^2 >= 0.3); increment = b1 x index, and is withheld if the forecast peak exceeds 1.5x the 7-day maximum the fit was calibrated on (no extrapolation). Cigarette equivalents use the same Berkeley Earth rule as Air Trace.
- **Limits**: no new fires, no plume rise, chemistry or wet deposition, 0.5 deg wind grid, central-wind-member animation. Estimate, not an official forecast. Hindcast evidence: docs/VALIDATION.md section E.
- **Offline demo**: seeded synthetic forecast winds (`demo_wind` with a different regime seed and NW flow) and a synthetic diurnal BLH.

## 2. Land Watch

### 2.1 Inputs
Sentinel-2 L2A from Microsoft Planetary Computer. For each date, scenes within ±15 days with < 30% cloud are
masked with the scene classification layer (SCL 0, 1, 3, 8, 9, 10) and median-composited. Reflectance =
DN/10 000, minus 0.1 for processing baseline ≥ 04.00. The default "before" date is the same season one year
earlier, which avoids flagging normal crop cycles.

### 2.2 Indices
| Index | Formula | Signals |
|---|---|---|
| NDVI | (NIR − Red)/(NIR + Red) | vegetation |
| BSI | ((SWIR1 + Red) − (NIR + Blue)) / ((SWIR1 + Red) + (NIR + Blue)) | bare soil / excavation |
| MNDWI | (Green − SWIR1)/(Green + SWIR1) | open water (new flooded pits) |
| NBR | (NIR − SWIR2)/(NIR + SWIR2) | clearing / burn |

### 2.3 Change detection
1. Change vector analysis on ΔNDVI, ΔBSI, ΔMNDWI, ΔNBR, each robust-standardised (median, MAD). Magnitude
   threshold = Otsu's threshold, never below z = 2.5.
2. Rules on changed pixels (first match wins):
   - **Riverbed mining:** within 500 m of water, dry before (MNDWI ≤ 0, NDVI < 0.3), water after (MNDWI > 0,
     ΔMNDWI > 0.25). Sand pits fill with water.
   - **Forest loss:** closed canopy before (NDVI > 0.7, or ESA WorldCover tree mask), ΔNDVI < −0.25.
   - **Excavation / quarry:** ΔBSI > 0.08 and NDVI after < 0.2.
   - **Other change:** above threshold but no rule matched (low priority).
3. Morphological opening + closing, connected components, minimum mapping unit (default 0.3 ha).
4. Each patch is tested against uploaded lease polygons. Outside a lease and ≥ 1 ha → **high** priority. Inside a
   lease → low (logged for boundary audits).

**Limit:** optical only, so monsoon cloud reduces coverage; Sentinel-1 SAR is on the roadmap. Alerts are leads for
field verification, not proof of illegality.

### 2.4 Rupee revenue lost to illegal extraction

For alerts of kind `riverbed_mining` or `excavation` that are not inside a lease (`inside_lease` is not true):

    volume_m3 = area_m2 * depth_m;  tonnes = volume_m3 * bulk_density   (default 1.6 t/m3, adjustable 1.4-1.8)
    royalty_loss = tonnes * (royalty + EMF + DMF);  market_value = tonnes * price (where known)

Depth is not observable from optical imagery, so it is an assumption: low / central / high = 1.5 / 3 / 6 m
(a UI slider, 1-10 m, overrides it via `depth_m`). Rates live in `backend/app/data/royalty_rates.json`; each AOI maps
to a state in `regions.py`.

| State | Rate (Rs/t) | Status | Source |
|---|---|---|---|
| Haryana | royalty 50, price 56 | verified (cited in an NGT-referenced order: royalty Rs 50/MT for boulder/gravel, applied to sand; price Rs 56/MT from the Mines and Geology Dept order of 30.06.2021) | https://indiankanoon.org/doc/149428005/ |
| Punjab | royalty 60 + EMF 6 + DMF 20 | **unverified** (value kept from project spec; the gazette PDF's text could not be extracted) | https://minesandgeology.punjab.gov.in/pdf/Sand-and-Gravel-Mining-policy-22.pdf |
| other / default | Haryana values | assumed | as Haryana |

Haryana EMF/DMF are not itemised in the cited order and are set to 0, so the Haryana loss is understated. Worked
check: 1 ha x 3 m x 1.6 t/m3 = 48,000 t; at the Punjab rate (86) = Rs 41,28,000. Output is a rough order-of-magnitude
estimate for prioritisation, not a legal assessment of revenue loss.

## 3. City Lens

### 3.1 Inputs
Landsat 8/9 Collection 2 Level-2 (30 m) for the season (summer Apr–Jun). Surface temperature
ST = DN × 0.00341802 + 149.0 K; reflectance = DN × 0.0000275 − 0.2; QA_PIXEL bits 1–4 masked; median composite.

### 3.2 Canopy proxy and cooling model
Fractional vegetation cover FVC = ((NDVI − 0.15)/(0.75 − 0.15))², clipped to 0..1 (Carlson & Ripley, 1997).
A robust Huber regression LST = a + b × FVC is fitted on the city's own pixels (water excluded). `b/10` is the
surface cooling per +10 percentage points of canopy. Fitting locally matters because canopy cooling varies
widely by city and land use.

### 3.3 Hot spots
Pixels are averaged to planning cells (default 500 m). Getis-Ord Gi* with a 3 × 3 neighbourhood gives a z-score;
z > 1.96 is a statistically significant hot spot at 95%.

### 3.4 Simulator
Adding X pp canopy to a cell changes its LST by b × X/100, limited by remaining non-canopy area and floored at the
city's 10th-percentile LST. Trees needed = added canopy area / 30 m² crown. Air-temperature effect is shown as
0.4 × the surface effect, because satellite surface temperature overstates the heat people feel by roughly a
factor of two to three (npj Urban Sustainability 2025 found surface UHI ≈ 2× the air-temperature UHI and
0.8 °C air cooling per +10% canopy in heat-prone areas).

## 3b. PM2.5 District Map and Monitor-Gap Optimiser

### 3b.1 Why
More than 64% of India's 742 districts have no continuous air-quality monitor (CSE, *State of India's Environment 2026*).
The PM2.5 Map estimates daily PM2.5 for every district and marks where no monitor exists.

### 3b.2 Data
| Item | Source | Licence / note |
|---|---|---|
| District boundaries | datameet/maps, Census-2011 districts (641), `scripts/fetch_districts.py`, simplified (Douglas-Peucker, 0.01 deg) to `data/districts.geojson` | MIT. Newer districts are merged into their 2011 parents; not an official map |
| Labels | OpenAQ v3 daily PM2.5 for all Indian locations with a PM2.5 sensor, last 120 days. Days with fewer than 18 hourly values and values outside 2-1000 ug/m3 dropped | free API key |
| CAMS PM2.5, weather | Open-Meteo air-quality + ERA5/forecast APIs, daily means (Asia/Kolkata), points snapped to 0.1 deg | no key |
| Fires | NASA FIRMS VIIRS (S-NPP, NOAA-20, NOAA-21), last 48 h within 400 km | free key |
| Population | WorldPop 2020, `scripts/fetch_population.py` | CC BY 4.0, https://www.worldpop.org |

WorldPop's server does not support HTTP range requests, so the script downloads the **1 km aggregated** India raster (19 MB)
and splits each cell into four 500 m cells (totals preserved, within-cell detail not). `--full` uses the 100 m constrained
raster (531 MB download) summed to 500 m.

### 3b.3 Features (exact list, in model order)
`cams_pm25` (CAMS daily mean), `temp_c`, `rh_pct`, `wind_kmh`, `blh_mean_m`, `blh_min_m` (boundary-layer height mean and
minimum), `fire_load`, `lat`, `lon`, `doy_sin`, `doy_cos`, `weekday`.
`fire_load` = sum over FIRMS fires within 400 km in the last 48 h of FRP x max(0, cos(bearing to fire - direction wind blows
from)) / max(distance km, 10). Unit: MW per km. The optional Sentinel-5P NO2 feature is not used yet (Phase 5 connector).

### 3b.4 Model and validation
`HistGradientBoostingRegressor` on log1p(PM2.5) plus two quantile regressors (alpha 0.1 and 0.9) giving an 80% interval
(forced to bracket the mean). **Spatial block CV**: `GroupKFold(5)` with groups = 1 x 1 degree cells of the station, so no
station and no neighbour in the same block is in both train and test. Reported out-of-fold: R2, RMSE, MAE, bias for the model,
for **CAMS alone**, and for CAMS linearly recalibrated on the training folds (a fairer baseline); plus 80%-interval coverage.
Stanford's 10 km India dataset (spatial-CV R2 0.67, https://zenodo.org/records/13694585) is quoted for orientation only: different
method, period and validation.
The model card (`models/model_card.json`) records metrics, features, training dates, station and sample counts, sources and
limitations. `verdict` states plainly whether the model beat raw CAMS.

### 3b.5 Real vs demo (important)
* `python scripts/train_pm25.py` is the **real** run. It needs `OPENAQ_API_KEY` and `FIRMS_MAP_KEY` in `.env` and refuses to run
  without them. Only its model card may be quoted as accuracy.
* `python scripts/train_pm25.py --demo` (and `DRISHTI_MODE=demo`) trains on a **synthetic** station network, a deliberately
  biased CAMS-like field and simulated weather/fires. It runs offline in about 10-25 s. Its card has `data_kind: "demo"`, the label
  "DEMO (synthetic data, not real accuracy)" and a verdict saying the metrics say nothing about real accuracy. The UI shows a banner.
* In live/auto mode without a real model, `/api/pm-map` falls back to the demo pipeline and says so in `provenance.notes`.

### 3b.6 Endpoint
`GET /api/pm-map?date=YYYY-MM-DD` (default yesterday) returns district GeoJSON with `pm25`, `p10`, `p90`,
`cigarettes_per_day`, `naqi_category`, `who_multiple`, `has_monitor`, `n_monitors`, nearest monitor and distance, plus the model
card, summary and provenance. Cached 10 minutes per date. Live feature fetch for 641 districts is paced for Open-Meteo's free tier
(about 2-3 minutes on the first uncached request, then cached).

### 3b.7 Monitor-gap optimiser (`POST /api/monitor-gap {city, k, radius_km}`)
Population is cropped to the city bbox on a 500 m grid; monitors come from `data/monitors.geojson` (`scripts/fetch_monitors.py`,
OpenAQ). PM2.5 is the model estimate on a 0.05 deg grid, interpolated to the cells (CAMS alone if no model exists). A cell is
covered if within `radius_km` (default 2, adjustable 1-5; an assumption of how far one sensor is representative, not a
measured value) of a monitor. Greedy maximum coverage places `k` sensors, each maximising
sum(population x PM2.5) over still-uncovered cells in its disc; greedy is within 1 - 1/e of optimal for this submodular objective
(Nemhauser, Wolsey & Fisher 1978). Output: ranked sites, people newly covered, coverage before/after, uncovered-area shading.
Without `data/pop/<city>.npz` a synthetic population grid is used and labelled.

## 4. References
- Wooster, M. J. et al. (2005). Retrieval of biomass combustion rates and totals from fire radiative power. *JGR*.
- Stein, A. F. et al. (2015). NOAA's HYSPLIT atmospheric transport and dispersion modeling system. *BAMS*.
- Rikimaru, A. et al. (2002). Tropical forest cover density mapping (BSI). *Tropical Ecology*.
- Xu, H. (2006). Modification of NDWI (MNDWI). *IJRS*.
- Otsu, N. (1979). A threshold selection method from gray-level histograms. *IEEE SMC*.
- Carlson, T. N. & Ripley, D. A. (1997). On the relation between NDVI, fractional vegetation cover and LAI. *RSE*.
- Getis, A. & Ord, J. K. (1992). The analysis of spatial association by use of distance statistics. *Geogr. Anal.*
- USGS. Landsat Collection 2 Level-2 science product scale factors.
- Nemhauser, G., Wolsey, L. & Fisher, M. (1978). An analysis of approximations for maximizing submodular set functions. *Math. Programming*.
- WorldPop (2020). Global 2000-2020 population counts, CC BY 4.0. datameet/maps (MIT). OpenAQ v3.
- CSE / IITM DSS Delhi source-apportionment figures, Nov 2026 (Down To Earth, The Wire, Outlook Business).
