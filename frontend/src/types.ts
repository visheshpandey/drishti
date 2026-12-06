// Mirrors backend/app/models.py
export type FC = GeoJSON.FeatureCollection;

export interface Provenance {
  mode: "live" | "demo" | "mixed";
  sources: { name: string; mode: string; detail?: string }[];
  generated_at: string;
  notes: string[];
}

export interface Meta {
  mode: string;
  cities: { id: string; name: string; lat: number; lon: number; bbox: number[] }[];
  aois: { id: string; name: string; kind: string; bbox: number[]; note: string }[];
}

export interface FireCluster {
  id: string;
  label: string;
  district: string | null;
  state: string | null;
  lat: number;
  lon: number;
  fire_count: number;
  total_frp_mw: number;
  influence: number;
  share_pct: number;
  hit_rate: number;
  mean_transport_h: number;
  pm25_tonnes?: PmTonnes;
}

export interface PmTonnes { low: number; central: number; high: number }
export interface HealthFields { cigarettes_per_day: number; naqi_category: string; who_multiple: number }

export interface WhatIfResult {
  reliable: boolean;
  influence_change_pct: number;
  fii_before: number;
  fii_after: number;
  reason: string | null;
  delta_pm25: number | null;
  pm25_before: number | null;
  pm25_after: number | null;
  health_before?: HealthFields;
  health_after?: HealthFields;
  delta_cigarettes?: number;
}

export interface WhatIfResponse {
  city: { id: string; name: string };
  arrival: string;
  reductions: Record<string, number>;
  result: WhatIfResult;
  provenance: Provenance;
}

export interface FireShare {
  reliable: boolean;
  n_days?: number;
  r2?: number;
  baseline_ugm3?: number;
  today_share_pct?: number;
  today_fire_ugm3?: number;
  today_fire_health?: HealthFields;
  reason?: string | null;
}

export interface AirTraceResponse {
  city: { id: string; name: string; lat: number; lon: number };
  arrival: string;
  trajectories: FC;
  fires: FC;
  clusters: FireCluster[];
  summary: {
    fires_in_window: number;
    fires_on_path: number;
    total_frp_mw: number;
    fire_influence_index: number;
    top_source: string | null;
    top3_share_pct: number;
    central_path_km: number;
    mean_transport_speed_kmh: number;
    fire_share: FireShare;
    pm25_today: number | null;
    pm25_today_health: HealthFields | null;
    pm25_emitted_tonnes: PmTonnes;
    interpretation: string;
  };
  kilns?: KilnBlock | null;
  pm25: { days: string[]; pm25: (number | null)[]; fii: number[]; health?: (HealthFields | null)[] };
  provenance: Provenance;
}

export type LandKind = "riverbed_mining" | "deforestation" | "excavation" | "other_change";

export interface LandAlert {
  id: string;
  kind: LandKind;
  area_ha: number;
  lat: number;
  lon: number;
  confidence: number;
  priority: "high" | "medium" | "low";
  inside_lease: boolean | null;
  evidence: Record<string, number>;
  detected_by?: "optical" | "radar" | "both";
  value_estimate?: Record<"low" | "central" | "high", { depth_m: number; tonnes: number; royalty_loss_inr: number; market_value_inr: number | null }> | null;
}

export interface LandWatchResponse {
  aoi: { id: string; name: string; kind: string; bbox: number[]; note: string; leases: FC | null };
  before: string;
  after: string;
  alerts: LandAlert[];
  patches: FC;
  images: { before_rgb: string; after_rgb: string; change: string };
  bounds: [[number, number], [number, number]];
  summary: {
    alerts: number;
    high_priority: number;
    area_ha_by_kind: Record<LandKind, number>;
    valid_pixel_pct: number;
    change_threshold_z: number;
    min_mapping_unit_ha: number;
    resolution_m: number;
    total_royalty_loss_inr: Record<"low" | "central" | "high", number>;
    total_market_value_inr: Record<"low" | "central" | "high", number> | null;
    rates: { royalty: number; emf: number; dmf: number; price: number | null; status: string; source: string; note: string; state_key: string };
    bulk_density_t_m3: number;
    sensor_used?: string;
    optical_valid_pixel_pct?: number;
    detected_by_counts?: Record<"optical" | "radar" | "both", number>;
    radar?: { threshold_db: number; valid_pixel_pct: number; scenes: string[] } | null;
  };
  provenance: Provenance;
}

export interface CoolingModel {
  intercept_c: number;
  cooling_c_per_unit_fvc: number;
  cooling_c_per_10pct_canopy: number;
  r2: number;
  n_pixels: number;
  method: string;
}

export interface CityLensResponse {
  city: { id: string; name: string; bbox: number[] };
  cells: FC;
  model: CoolingModel;
  summary: {
    cells: number;
    cell_m: number;
    lst_mean_c: number;
    lst_p95_c: number;
    lst_p5_c: number;
    hotspot_cells: number;
    hotspot_mean_canopy_pct: number | null;
    city_mean_canopy_pct: number;
  };
  provenance: Provenance;
}

export interface SimResult {
  cells_treated: number;
  canopy_added_ha: number;
  trees_needed_est: number;
  mean_lst_cooling_treated_c: number;
  max_lst_cooling_c: number;
  approx_air_cooling_treated_c: number;
  treated_mean_lst_before_c: number | null;
  treated_mean_lst_after_c: number | null;
  city_mean_lst_before_c: number;
  city_mean_lst_after_c: number;
  extreme_heat_threshold_c: number;
  extreme_heat_cells_before: number;
  extreme_heat_cells_after: number;
  components?: { trees_mean_c: number; roofs_mean_c: number; combined_mean_c: number; roofs_available: boolean; roof_area_painted_ha: number };
  roof_model?: { cooling_c_per_unit_albedo: number; r2: number; usable: boolean; method: string } | null;
  context?: string;
}

export interface VulnerabilityRow {
  rank: number;
  id: string;
  hvi: number;
  lat: number;
  lon: number;
  lst_c: number;
  pop_density: number;
  canopy_pct: number;
  components: { lst: number; pop_density: number; no_canopy: number };
}

export interface VulnerabilityResponse {
  city: { id: string; name: string; bbox: number[] };
  cells: FC;
  top: VulnerabilityRow[];
  unit: string;
  method: string;
  provenance: Provenance;
}

export interface CitySimResponse {
  cells: FC;
  result: SimResult;
  provenance: Provenance;
}

// ---------- Smoke forecast ----------
export type RiskBand = "low" | "moderate" | "high" | "unrated";

export interface ForecastPoint {
  t: string;
  index: number;
  risk: RiskBand;
  pm25_increment?: number;
}

export interface ForecastCity {
  id: string;
  name: string;
  lat: number;
  lon: number;
  series: ForecastPoint[];
  peak_t: string;
  peak_index: number;
  peak_risk: RiskBand;
  reference_fii_7d_max: number | null;
  peak_pct_of_ref: number | null;
  pm25_available: boolean;
  peak_pm25_increment?: number;
  peak_cigarettes?: number;
  pm25_note?: string;
}

export interface SmokeForecastResponse {
  generated_for: string;
  hours_ahead: number;
  cities: ForecastCity[];
  /** puffs: [lat, lon, weight 0..1, sigma_km] */
  puffs_by_hour: { h: number; t: string; puffs: [number, number, number, number][] }[];
  sources: { count: number; total_frp_mw: number };
  assumptions: string[];
  provenance: Provenance;
}

// --- Phase 3: PM2.5 map + monitor gap (backend/app/services/pm_service.py) ---
export interface PmMetrics { r2: number; rmse: number; mae: number; bias: number }
export interface PmModelCard {
  data_kind: "demo" | "real";
  label: string;
  verdict: string;
  beats_cams_baseline: boolean;
  validation: {
    design: string;
    model: PmMetrics;
    cams_raw: PmMetrics;
    cams_recalibrated: PmMetrics;
    interval_80_coverage: number;
    interval_80_mean_width: number;
  };
  benchmark: { name: string; r2: number; url: string; note: string };
  features: string[];
  n_stations: number;
  n_samples: number;
  n_spatial_blocks: number;
  training_dates: { start: string; end: string };
  data_sources: string[];
  limitations: string[];
}
export interface PmMapResponse {
  date: string;
  districts: FC;
  summary: {
    n_districts: number;
    n_without_monitor: number;
    pct_without_monitor: number;
    mean_pm25: number;
    worst: { name: string; state: string; pm25: number; has_monitor: boolean }[];
    boundaries: string;
  };
  model_card: PmModelCard;
  is_demo_model: boolean;
  provenance: Provenance;
}
export interface MonitorGapSite {
  rank: number; lat: number; lon: number; people_newly_covered: number; mean_pm25: number;
  cigarettes_per_day: number; naqi_category: string;
}
export interface MonitorGapResponse {
  city: { id: string; name: string; lat: number; lon: number; bbox: number[] };
  date: string; k: number; radius_km: number; pm25_source: string;
  sites: MonitorGapSite[];
  coverage_before_pct: number; coverage_after_pct: number; people_newly_covered: number; total_population: number;
  monitors: { lat: number; lon: number; name: string }[];
  uncovered: FC;
  method: string;
  provenance: Provenance;
}

// --- Ask Drishti (assistant) ---
export interface AskCard {
  type: string;
  title: string;
  rows: { label: string; value: string }[];
  provenance?: string;
  show_on_map?: { tab: string; state: Record<string, unknown> };
}
export interface AskResponse {
  answer: string;
  tool_calls: { name: string; args: Record<string, unknown>; ms: number; error?: string }[];
  cards: AskCard[];
  provenance: string | null;
}

// --- Phase 5: brick kilns on the air path (#8) and Sentinel-5P NO2 (#10) ---
export interface KilnDistrict {
  label: string; district: string | null; state: string | null; kilns_on_path: number; weighted_kilns: number;
  by_type: Record<string, number>; lat: number; lon: number;
}
export interface KilnBlock {
  available: boolean; reason?: string; demo_set?: boolean; source?: string;
  kilns_total?: number; kilns_on_path: number; season_active?: boolean; season_note?: string;
  top_districts: KilnDistrict[]; geojson: FC; caveat?: string;
}
export interface No2Hotspot {
  lat: number; lon: number; no2_umol_m2: number; gi_z: number;
  plant: { name: string; fuel: string; capacity_mw: number; distance_km: number } | null;
}
export interface No2Response {
  bbox: number[]; extent: number[]; resolution_deg: number; days: number; orbits_used: number; unit: string; vmax: number;
  qa_min: number; image: string; stats: { mean: number | null; p95: number | null; max: number | null; coverage_pct: number };
  hotspots: No2Hotspot[]; plants_source: string | null; note: string; provenance: Provenance;
}
