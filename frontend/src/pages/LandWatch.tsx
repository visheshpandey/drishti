import { useCallback, useEffect, useState } from "react";
import maplibregl from "maplibre-gl";
import { api } from "../api";
import type { LandAlert, LandKind, LandWatchResponse, Meta } from "../types";
import { addLayerOnce, fitBbox, SATELLITE_STYLE, setGeoJSON, useMap } from "../components/useMap";
import { ErrorBox, Legend, ProvenanceBox, Section, Spinner, Stat } from "../components/ui";

export const KIND_COLOR: Record<LandKind, string> = {
  riverbed_mining: "#2563eb",
  deforestation: "#dc2626",
  excavation: "#d97706",
  other_change: "#94a3b8",
};
const KIND_LABEL: Record<LandKind, string> = {
  riverbed_mining: "Riverbed mining",
  deforestation: "Forest loss",
  excavation: "Excavation / quarry",
  other_change: "Other change",
};

/** Indian number formatting: lakh / crore. */
export function inr(v: number): string {
  if (v >= 1e7) return `₹${(v / 1e7).toFixed(2)} crore`;
  if (v >= 1e5) return `₹${(v / 1e5).toFixed(2)} lakh`;
  return `₹${Math.round(v).toLocaleString("en-IN")}`;
}

export default function LandWatch({ meta, onProvenance }: { meta: Meta; onProvenance: (m: string) => void }) {
  const [aoi, setAoi] = useState(meta.aois[0]?.id ?? "");
  const [before, setBefore] = useState("");
  const [after, setAfter] = useState("");
  const [minHa, setMinHa] = useState(0.3);
  const [leases, setLeases] = useState<unknown>(null);
  const [leaseName, setLeaseName] = useState("");
  const [data, setData] = useState<LandWatchResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [depth, setDepth] = useState(3);
  const [sensor, setSensor] = useState("auto");
  const [swipe, setSwipe] = useState(100);
  const [showChange, setShowChange] = useState(true);
  const { container, map, ready } = useMap([77.33, 30.125], 13, SATELLITE_STYLE);

  const run = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const d = await api.landWatch({ aoi, before: before || undefined, after: after || undefined, min_patch_ha: minHa, leases: leases ?? undefined, depth_m: depth, sensor });
      setData(d);
      onProvenance(d.provenance.mode);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, [aoi, before, after, minHa, leases, depth, sensor, onProvenance]);

  useEffect(() => {
    run();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const m = map.current;
    if (!m || !ready || !data) return;
    const [[w, s], [e, n]] = data.bounds;
    const coords: [[number, number], [number, number], [number, number], [number, number]] = [[w, n], [e, n], [e, s], [w, s]];
    for (const key of ["before_rgb", "after_rgb", "change"] as const) {
      const id = `img-${key}`;
      const src = m.getSource(id) as maplibregl.ImageSource | undefined;
      if (src) src.updateImage({ url: data.images[key], coordinates: coords });
      else m.addSource(id, { type: "image", url: data.images[key], coordinates: coords });
      addLayerOnce(m, { id, type: "raster", source: id, paint: { "raster-fade-duration": 0, "raster-resampling": "nearest" } });
    }
    setGeoJSON(m, "patches", data.patches);
    setGeoJSON(m, "leases", (data.aoi.leases as GeoJSON.FeatureCollection) ?? { type: "FeatureCollection", features: [] });
    addLayerOnce(m, { id: "leases", type: "line", source: "leases", paint: { "line-color": "#22c55e", "line-width": 2, "line-dasharray": [2, 2] } });
    addLayerOnce(m, {
      id: "patches", type: "line", source: "patches",
      paint: {
        "line-color": ["match", ["get", "kind"], "riverbed_mining", KIND_COLOR.riverbed_mining, "deforestation", KIND_COLOR.deforestation,
          "excavation", KIND_COLOR.excavation, KIND_COLOR.other_change],
        "line-width": ["match", ["get", "priority"], "high", 3, 1.6],
      },
    });
    addLayerOnce(m, {
      id: "patch-labels", type: "symbol", source: "patches",
      layout: { "text-field": ["get", "id"], "text-size": 11, "text-font": ["Noto Sans Bold"] },
      paint: { "text-color": "#fff", "text-halo-color": "#111", "text-halo-width": 1.4 },
    });
    fitBbox(m, data.aoi.bbox, 30);
  }, [data, ready, map]);

  useEffect(() => {
    const m = map.current;
    if (!m || !ready || !m.getLayer("img-after_rgb")) return;
    m.setPaintProperty("img-after_rgb", "raster-opacity", swipe / 100);
    m.setPaintProperty("img-change", "raster-opacity", showChange ? 0.85 : 0);
  }, [swipe, showChange, ready, map, data]);

  const fly = (a: LandAlert) => map.current?.flyTo({ center: [a.lon, a.lat], zoom: 15.5, duration: 900 });

  const onFile = async (f: File | undefined) => {
    if (!f) return;
    try {
      const j = JSON.parse(await f.text());
      if (j.type !== "FeatureCollection") throw new Error("expected a GeoJSON FeatureCollection");
      setLeases(j);
      setLeaseName(`${f.name} (${j.features.length} areas)`);
    } catch (e) {
      setError(`Lease file: ${(e as Error).message}`);
    }
  };

  const sm = data?.summary;
  return (
    <div className="layout">
      <aside className="panel">
        <h2>Land Watch</h2>
        <p className="lede">Sentinel-2 change detection flags new riverbed pits, forest clearing and quarry growth, then checks each patch against legal lease boundaries.</p>
        <div className="controls">
          <label className="wide">Area of interest
            <select value={aoi} onChange={(e) => setAoi(e.target.value)}>
              {meta.aois.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
            </select>
          </label>
          <label>Before<input type="date" value={before} onChange={(e) => setBefore(e.target.value)} /></label>
          <label>After<input type="date" value={after} onChange={(e) => setAfter(e.target.value)} /></label>
          <label>Min patch (ha)
            <input type="number" step={0.1} min={0.05} max={50} value={minHa} onChange={(e) => setMinHa(Number(e.target.value))} />
          </label>
          <label className="wide">Sensor
            <select value={sensor} onChange={(e) => setSensor(e.target.value)}>
              <option value="auto">Auto (radar added if cloudy)</option>
              <option value="optical">Optical (Sentinel-2)</option>
              <option value="radar">Radar (Sentinel-1)</option>
              <option value="fusion">Optical + radar</option>
            </select>
          </label>
          <label>Lease boundaries
            <input type="file" accept=".json,.geojson" onChange={(e) => onFile(e.target.files?.[0])} />
            {leaseName && <small>{leaseName}</small>}
          </label>
          <label className="wide">Assumed pit depth: {depth} m
            <input type="range" min={1} max={10} step={0.5} value={depth} onChange={(e) => setDepth(Number(e.target.value))} />
          </label>
          <button className="primary wide" onClick={run} disabled={loading}>{loading ? "Analysing…" : "Detect changes"}</button>
        </div>
        <ErrorBox error={error} />
        {loading && !data && <Spinner label="Building cloud-free composites…" />}
        {data && sm && (
          <>
            <div className="stats">
              <Stat label="change alerts" value={sm.alerts} sub={`${data.before} → ${data.after}`} />
              <Stat label="high priority" value={sm.high_priority} accent sub="outside any lease" />
              <Stat label="forest lost" value={`${sm.area_ha_by_kind.deforestation} ha`} />
              <Stat label="mining / excavation" value={`${(sm.area_ha_by_kind.riverbed_mining + sm.area_ha_by_kind.excavation).toFixed(1)} ha`} />
            </div>
            <div className="banner">
              <b>Estimated royalty loss: {inr(sm.total_royalty_loss_inr.central)}</b>{" "}
              (range {inr(sm.total_royalty_loss_inr.low)}–{inr(sm.total_royalty_loss_inr.high)} at 1.5–6 m depth; {depth} m selected)
              <small>
                Unpermitted riverbed/excavation patches only · {sm.bulk_density_t_m3} t/m³ · royalty ₹{sm.rates.royalty + sm.rates.emf + sm.rates.dmf}/t
                ({sm.rates.state_key}, {sm.rates.status}) · <a href={sm.rates.source} target="_blank" rel="noreferrer">source</a>
                {sm.rates.status !== "verified" && " · rate not independently verified"}. Rough estimate, not an assessment.
              </small>
            </div>
            <Section title="Alerts">
              <div className="alerts">
                {data.alerts.map((a) => (
                  <div key={a.id} style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                  <button className={`alert alert-${a.priority}`} onClick={() => fly(a)}>
                    <span className="alert-kind" style={{ background: KIND_COLOR[a.kind] }} />
                    <span className="alert-main">
                      <b>{a.id}</b> {KIND_LABEL[a.kind]} · {a.area_ha} ha
                      <small>
                        {a.evidence.ndvi_before !== undefined && `NDVI ${a.evidence.ndvi_before} → ${a.evidence.ndvi_after} · `}
                        {a.evidence.d_vv_db !== undefined && `VV ${a.evidence.d_vv_db} dB, VH ${a.evidence.d_vh_db} dB · `}
                        detected by {a.detected_by ?? "optical"} · conf {Math.round(a.confidence * 100)}%
                        {a.inside_lease === true && " · inside lease"}
                        {a.inside_lease === false && " · NO lease"}
                        {a.value_estimate && ` · ${inr(a.value_estimate.central.royalty_loss_inr)} royalty (${inr(a.value_estimate.low.royalty_loss_inr)}–${inr(a.value_estimate.high.royalty_loss_inr)})`}
                      </small>
                    </span>
                    <span className={`pill pill-${a.priority}`}>{a.priority}</span>
                  </button>
                  <a className="ghost" style={{ alignSelf: "flex-end", fontSize: 12, padding: "4px 10px" }} target="_blank" rel="noreferrer"
                    href={api.evidenceLandUrl(data.aoi.id, a.id, data.before, data.after)}>Download evidence pack</a>
                  </div>
                ))}
                {data.alerts.length === 0 && <p className="muted">No significant change above the minimum patch size.</p>}
              </div>
            </Section>
            <p className="muted small">Threshold z = {sm.change_threshold_z} · {sm.resolution_m} m pixels · {sm.valid_pixel_pct}% cloud-free{sm.sensor_used && sm.sensor_used !== "optical" ? ` · sensor: ${sm.sensor_used}` : ""}{sm.detected_by_counts ? ` · both ${sm.detected_by_counts.both} / optical ${sm.detected_by_counts.optical} / radar ${sm.detected_by_counts.radar}` : ""}.
              Alerts are leads for field verification, not proof of illegality.</p>
            <ProvenanceBox p={data.provenance} />
          </>
        )}
      </aside>
      <div className="mapwrap">
        <div ref={container} className="map" />
        <div className="map-tools column">
          <label className="swipe">Before
            <input type="range" min={0} max={100} value={swipe} onChange={(e) => setSwipe(Number(e.target.value))} />
            After</label>
          <label><input type="checkbox" checked={showChange} onChange={(e) => setShowChange(e.target.checked)} /> change overlay</label>
        </div>
        <Legend items={[
          ...(Object.keys(KIND_LABEL) as LandKind[]).map((k) => ({ color: KIND_COLOR[k], label: KIND_LABEL[k] })),
          { color: "#22c55e", label: "legal lease", shape: "line" as const },
        ]} />
      </div>
    </div>
  );
}
