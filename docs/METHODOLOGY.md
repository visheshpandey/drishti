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

## 4. References
- Wooster, M. J. et al. (2005). Retrieval of biomass combustion rates and totals from fire radiative power. *JGR*.
- Stein, A. F. et al. (2015). NOAA's HYSPLIT atmospheric transport and dispersion modeling system. *BAMS*.
- Rikimaru, A. et al. (2002). Tropical forest cover density mapping (BSI). *Tropical Ecology*.
- Xu, H. (2006). Modification of NDWI (MNDWI). *IJRS*.
- Otsu, N. (1979). A threshold selection method from gray-level histograms. *IEEE SMC*.
- Carlson, T. N. & Ripley, D. A. (1997). On the relation between NDVI, fractional vegetation cover and LAI. *RSE*.
- Getis, A. & Ord, J. K. (1992). The analysis of spatial association by use of distance statistics. *Geogr. Anal.*
- USGS. Landsat Collection 2 Level-2 science product scale factors.
- CSE / IITM DSS Delhi source-apportionment figures, Nov 2026 (Down To Earth, The Wire, Outlook Business).
