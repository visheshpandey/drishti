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
}

export interface FireShare {
  reliable: boolean;
  n_days?: number;
  r2?: number;
  baseline_ugm3?: number;
  today_share_pct?: number;
  today_fire_ugm3?: number;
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
    interpretation: string;
  };
  pm25: { days: string[]; pm25: (number | null)[]; fii: number[] };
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
}

export interface CitySimResponse {
  cells: FC;
  result: SimResult;
  provenance: Provenance;
}
