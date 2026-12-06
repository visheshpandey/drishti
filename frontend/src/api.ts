import type { AirTraceResponse, CityLensResponse, CitySimResponse, LandWatchResponse, Meta, SmokeForecastResponse, WhatIfResponse } from "./types";

export const API_BASE: string = (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, "") ?? "";

async function call<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    method: body === undefined ? "GET" : "POST",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try {
      const j = await res.json();
      msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch {
      /* not JSON */
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export const api = {
  askStatus: () => call<{ enabled: boolean; provider: string | null }>("/api/ask/status"),
  ask: (b: { question: string; history: { role: string; content: string }[] }) =>
    call<import("./types").AskResponse>("/api/ask", b),
  pmMap: (date?: string) => call<import("./types").PmMapResponse>(`/api/pm-map${date ? `?date=${date}` : ""}`),
  monitorGap: (b: { city: string; k: number; radius_km: number }) =>
    call<import("./types").MonitorGapResponse>("/api/monitor-gap", b),
  meta: () => call<Meta>("/api/meta"),
  airTrace: (b: { city: string; hours_back: number; members: number; arrival?: string }) =>
    call<AirTraceResponse>("/api/air-trace", b),
  whatIf: (b: { city: string; hours_back: number; members: number; arrival?: string; reductions: Record<string, number> }) =>
    call<WhatIfResponse>("/api/air-trace/what-if", b),
  smokeForecast: (b: { hours_ahead: 24 | 48; cities?: string[] }) =>
    call<SmokeForecastResponse>("/api/smoke-forecast", b),
  landWatch: (b: { aoi: string; before?: string; after?: string; min_patch_ha: number; leases?: unknown; depth_m?: number; sensor?: string }) =>
    call<LandWatchResponse>("/api/land-watch", b),
  cityLens: (b: { city: string; season: string; cell_m: number }) => call<CityLensResponse>("/api/city-lens", b),
  simulate: (b: {
    city: string;
    season: string;
    cell_m: number;
    canopy_add_pct: number;
    target: string;
    top_n: number;
    cell_ids: string[];
    cool_roof_pct?: number;
  }) => call<CitySimResponse>("/api/city-lens/simulate", b),
  vulnerability: (b: { city: string; season: string; cell_m: number }) =>
    call<import("./types").VulnerabilityResponse>("/api/city-lens/vulnerability", b),
  no2: (bbox: number[], days = 14) =>
    call<import("./types").No2Response>(`/api/no2?bbox=${bbox.join(",")}&days=${days}`),
  briefUrl: (city: string, aoi: string) => `${API_BASE}/api/brief?city=${city}&aoi=${aoi}`,
  evidenceLandUrl: (aoi: string, alertId: string, before?: string, after?: string) =>
    `${API_BASE}/api/evidence/land/${encodeURIComponent(aoi)}/${encodeURIComponent(alertId)}.pdf${before && after ? `?before=${before}&after=${after}` : ""}`,
  evidenceAirUrl: (city: string) => `${API_BASE}/api/evidence/air/${encodeURIComponent(city)}.pdf`,
};
