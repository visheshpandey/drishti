import { useEffect, useState } from "react";
import type maplibregl from "maplibre-gl";
import { api } from "../api";
import type { No2Response } from "../types";
import { Section } from "./ui";

const SRC = "no2-img";

/** Fetches the NO2 overlay for `bbox` while `enabled` and draws it as a raster image layer (under labels/points). */
export function useNo2Layer(map: React.MutableRefObject<maplibregl.Map | null>, ready: boolean, enabled: boolean, bbox: number[] | null) {
  const [data, setData] = useState<No2Response | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const key = bbox ? bbox.join(",") : "";

  useEffect(() => {
    if (!enabled || !bbox) return;
    let live = true;
    setLoading(true);
    setError(null);
    api.no2(bbox).then((d) => live && setData(d)).catch((e) => live && setError((e as Error).message)).finally(() => live && setLoading(false));
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, key]);

  useEffect(() => {
    const m = map.current;
    if (!m || !ready) return;
    if (m.getLayer(SRC)) m.removeLayer(SRC);
    if (m.getSource(SRC)) m.removeSource(SRC);
    if (!enabled || !data) return;
    const [w, s, e, n] = data.extent;
    m.addSource(SRC, { type: "image", url: data.image, coordinates: [[w, n], [e, n], [e, s], [w, s]] });
    const before = ["kilns", "traj", "fires-glow"].find((id) => m.getLayer(id));
    m.addLayer({ id: SRC, type: "raster", source: SRC, paint: { "raster-opacity": 0.85, "raster-resampling": "nearest", "raster-fade-duration": 0 } }, before);
    return () => { if (m.getLayer(SRC)) m.removeLayer(SRC); if (m.getSource(SRC)) m.removeSource(SRC); };
  }, [data, enabled, ready, map]);

  return { data, loading, error };
}

export function No2Toggle({ on, onChange, loading }: { on: boolean; onChange: (v: boolean) => void; loading?: boolean }) {
  return (
    <label className="chk" style={{ display: "flex", gap: 6, alignItems: "center" }}>
      <input type="checkbox" checked={on} onChange={(e) => onChange(e.target.checked)} />
      Satellite NO₂ (Sentinel-5P){loading ? " …" : ""}
    </label>
  );
}

export function No2Card({ data, error }: { data: No2Response | null; error: string | null }) {
  if (error) return <div className="error">⚠ NO₂ layer: {error}</div>;
  if (!data) return null;
  return (
    <Section title="Satellite NO₂ hotspots">
      <p className="foot" style={{ marginTop: 0 }}>
        {data.days}-day mean of tropospheric NO₂ column (µmol/m²), {data.resolution_deg}° grid, qa ≥ {data.qa_min}
        {data.orbits_used ? ` · ${data.orbits_used} orbits` : ""}. Satellite column, not ground-level concentration.
      </p>
      {data.hotspots.slice(0, 6).map((h) => (
        <div className="src-row" key={`${h.lat},${h.lon}`} style={{ gridTemplateColumns: "1fr" }}>
          <span className="src-name">
            {h.no2_umol_m2} µmol/m² · {h.lat.toFixed(2)}N {h.lon.toFixed(2)}E
          </span>
          <span className="src-meta">
            {h.plant ? `near ${h.plant.name} (${h.plant.fuel}, ${h.plant.capacity_mw} MW, ${h.plant.distance_km} km)` : "no WRI power plant within 15 km (urban/industrial or unlisted source)"}
          </span>
        </div>
      ))}
      {!data.hotspots.length && <div className="foot">No statistically significant hotspot in this window.</div>}
      <div className="foot">Plant label = nearest plant within 15 km; suggestive, not proof. {data.plants_source ?? "Power-plant file not loaded."}</div>
    </Section>
  );
}
