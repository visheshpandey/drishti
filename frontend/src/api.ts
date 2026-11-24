import type { AirTraceResponse, CityLensResponse, CitySimResponse, LandWatchResponse, Meta } from "./types";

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
  meta: () => call<Meta>("/api/meta"),
  airTrace: (b: { city: string; hours_back: number; members: number; arrival?: string }) =>
    call<AirTraceResponse>("/api/air-trace", b),
  landWatch: (b: { aoi: string; before?: string; after?: string; min_patch_ha: number; leases?: unknown }) =>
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
  }) => call<CitySimResponse>("/api/city-lens/simulate", b),
  briefUrl: (city: string, aoi: string) => `${API_BASE}/api/brief?city=${city}&aoi=${aoi}`,
};
