import { useCallback, useEffect, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import { api } from "../api";
import type { MonitorGapResponse, Meta, PmMapResponse } from "../types";
import { addLayerOnce, fitBbox, setGeoJSON, useMap } from "../components/useMap";
import { No2Card, No2Toggle, useNo2Layer } from "../components/No2Layer";
import { ErrorBox, Legend, ProvenanceBox, Section, Spinner, Stat } from "../components/ui";

// CPCB NAQI PM2.5 24-h categories (same breakpoints as backend/app/health.py)
const NAQI: { upto: number; color: string; label: string }[] = [
  { upto: 30, color: "#2e9e4f", label: "Good ≤30" },
  { upto: 60, color: "#8cc63f", label: "Satisfactory ≤60" },
  { upto: 90, color: "#f2c230", label: "Moderate ≤90" },
  { upto: 120, color: "#f08a24", label: "Poor ≤120" },
  { upto: 250, color: "#d63a2f", label: "Very poor ≤250" },
  { upto: Infinity, color: "#7d1d3f", label: "Severe >250" },
];
const NAQI_STEP: maplibregl.ExpressionSpecification = [
  "step", ["get", "pm25"], NAQI[0].color, 30.0001, NAQI[1].color, 60.0001, NAQI[2].color, 90.0001, NAQI[3].color,
  120.0001, NAQI[4].color, 250.0001, NAQI[5].color,
];
const INDIA_BBOX = [68.1, 6.7, 97.4, 35.6];
const INDIA_BBOX_NO2 = [68, 6.5, 97.5, 37.1];
const fmt = (n: number) => n.toLocaleString("en-IN");

type Mode = "districts" | "gap";

export default function PmMap({ meta, onProvenance }: { meta: Meta; onProvenance: (m: string) => void }) {
  const [mode, setMode] = useState<Mode>("districts");
  const [onlyGaps, setOnlyGaps] = useState(false);
  const [data, setData] = useState<PmMapResponse | null>(null);
  const [gap, setGap] = useState<MonitorGapResponse | null>(null);
  const [city, setCity] = useState("delhi");
  const [k, setK] = useState(5);
  const [radius, setRadius] = useState(2);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const markers = useRef<maplibregl.Marker[]>([]);
  const { container, map, ready } = useMap([80.5, 22.5], 3.9);
  const [showNo2, setShowNo2] = useState(false);
  const no2 = useNo2Layer(map, ready, showNo2, INDIA_BBOX_NO2);

  const loadMap = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const d = await api.pmMap();
      setData(d);
      onProvenance(d.provenance.mode);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, [onProvenance]);

  const runGap = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const g = await api.monitorGap({ city, k, radius_km: radius });
      setGap(g);
      onProvenance(g.provenance.mode);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, [city, k, radius, onProvenance]);

  useEffect(() => {
    loadMap();
  }, [loadMap]);

  // ---- district choropleth
  useEffect(() => {
    const m = map.current;
    if (!m || !ready || !data) return;
    setGeoJSON(m, "districts", data.districts);
    addLayerOnce(m, { id: "d-fill", type: "fill", source: "districts", paint: { "fill-color": NAQI_STEP, "fill-opacity": 0.82 } });
    addLayerOnce(m, { id: "d-line", type: "line", source: "districts", paint: { "line-color": "#ffffff", "line-width": 0.4 } });
    addLayerOnce(m, {
      id: "d-nomon", type: "line", source: "districts", filter: ["==", ["get", "has_monitor"], false],
      paint: { "line-color": "#1b1b1b", "line-width": 0.7, "line-dasharray": [2, 2] }, layout: { visibility: "none" },
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, ready, map]);

  useEffect(() => {
    const m = map.current;
    if (!m || !ready || !m.getLayer("d-fill")) return;
    const show = mode === "districts";
    m.setFilter("d-fill", onlyGaps ? ["==", ["get", "has_monitor"], false] : null);
    m.setLayoutProperty("d-fill", "visibility", show ? "visible" : "none");
    m.setLayoutProperty("d-line", "visibility", show ? "visible" : "none");
    m.setLayoutProperty("d-nomon", "visibility", show && !onlyGaps ? "visible" : "none");
    if (show) fitBbox(m, INDIA_BBOX, 10);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode, onlyGaps, data, ready, map]);

  useEffect(() => {
    const m = map.current;
    if (!m || !ready || !data) return;
    const popup = new maplibregl.Popup({ closeButton: false, closeOnClick: false, maxWidth: "280px" });
    const onMove = (e: maplibregl.MapLayerMouseEvent) => {
      const p = e.features?.[0]?.properties as Record<string, string | number | boolean | null> | undefined;
      if (!p) return;
      const mon = p.has_monitor === true || p.has_monitor === "true";
      popup.setLngLat(e.lngLat).setHTML(
        `<b>${p.name}</b>, ${p.state}<br/><b>${p.pm25} µg/m³</b> (80% range ${p.p10}–${p.p90})<br/>` +
          `≈ ${p.cigarettes_per_day} cigarettes/day · ${p.naqi_category}<br/>` +
          (mon ? `${p.n_monitors} monitor(s) in district` : `<b>No monitor</b> in district`) +
          (p.nearest_monitor ? `<br/>nearest: ${p.nearest_monitor} (${p.nearest_monitor_km} km from centre)` : ""),
      ).addTo(m);
    };
    const onLeave = () => popup.remove();
    m.on("mousemove", "d-fill", onMove);
    m.on("mouseleave", "d-fill", onLeave);
    return () => {
      m.off("mousemove", "d-fill", onMove);
      m.off("mouseleave", "d-fill", onLeave);
      popup.remove();
    };
  }, [data, ready, map]);

  // ---- monitor gap layers
  useEffect(() => {
    const m = map.current;
    markers.current.forEach((x) => x.remove());
    markers.current = [];
    if (!m || !ready) return;
    const vis = mode === "gap" && gap ? "visible" : "none";
    if (gap) {
      setGeoJSON(m, "gap-unc", gap.uncovered);
      addLayerOnce(m, {
        id: "gap-unc", type: "fill", source: "gap-unc",
        paint: {
          "fill-color": ["interpolate", ["linear"], ["get", "pm25"], 40, "#f2c230", 90, "#f08a24", 150, "#d63a2f", 250, "#7d1d3f"],
          "fill-opacity": ["case", ["get", "covered_after"], 0.12, ["interpolate", ["linear"], ["get", "pop"], 50, 0.2, 5000, 0.75]],
        },
      });
    }
    if (m.getLayer("gap-unc")) m.setLayoutProperty("gap-unc", "visibility", vis);
    if (gap && mode === "gap") {
      gap.monitors.forEach((mo) => {
        const el = document.createElement("div");
        el.className = "pm-monitor";
        el.title = mo.name;
        markers.current.push(new maplibregl.Marker({ element: el }).setLngLat([mo.lon, mo.lat]).addTo(m));
      });
      gap.sites.forEach((s) => {
        const el = document.createElement("div");
        el.className = "pm-site";
        el.textContent = String(s.rank);
        el.title = `Proposed site ${s.rank}: ${fmt(s.people_newly_covered)} people newly covered`;
        markers.current.push(new maplibregl.Marker({ element: el }).setLngLat([s.lon, s.lat]).addTo(m));
      });
      fitBbox(m, gap.city.bbox, 20);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [gap, mode, ready, map]);

  useEffect(() => () => { markers.current.forEach((x) => x.remove()); }, []);

  const card = data?.model_card;
  const v = card?.validation;
  const demo = card?.data_kind !== "real";
  return (
    <div className="layout">
      <aside className="panel">
        <h2>PM2.5 Map</h2>
        <p className="lede">
          Over 64% of India's districts have no continuous air-quality monitor. This map estimates daily PM2.5 for every district
          from satellite-model (CAMS) air quality, weather and upwind fires, and says where monitors are missing.
        </p>
        <div className="seg">
          <button className={mode === "districts" ? "on" : ""} onClick={() => setMode("districts")}>All districts</button>
          <button className={mode === "gap" ? "on" : ""} onClick={() => { setMode("gap"); if (!gap) runGap(); }}>Monitor gaps (city)</button>
        </div>
        <ErrorBox error={error} />
        <No2Toggle on={showNo2} onChange={setShowNo2} loading={no2.loading} />
        {showNo2 && <No2Card data={no2.data} error={no2.error} />}

        {mode === "districts" && (
          <>
            <label className="pm-check">
              <input type="checkbox" checked={onlyGaps} onChange={(e) => setOnlyGaps(e.target.checked)} />
              Show only districts without monitors
            </label>
            {loading && !data && <Spinner label="Estimating PM2.5 for every district… (first live load can take a couple of minutes)" />}
            {data && card && v && (
              <>
                {demo && (
                  <div className="banner">
                    <b>DEMO model, synthetic data.</b> No model trained on real stations is installed, so the numbers below are
                    simulated to show the pipeline. They are not real PM2.5 estimates.
                    <small>To train on real data add OPENAQ_API_KEY and FIRMS_MAP_KEY to .env and run <code>python scripts/train_pm25.py</code>.</small>
                  </div>
                )}
                <div className="stats">
                  <Stat label="districts without a monitor" value={`${data.summary.pct_without_monitor}%`} accent
                    sub={`${data.summary.n_without_monitor} of ${data.summary.n_districts}`} />
                  <Stat label="mean district PM2.5" value={`${data.summary.mean_pm25} µg/m³`} sub={`for ${data.date}`} />
                </div>
                <Section title="Most polluted districts">
                  <div className="alerts">
                    {data.summary.worst.map((w) => (
                      <div className="src-row" key={w.name + w.state}>
                        <span />
                        <span className="src-name">{w.name}, {w.state}</span>
                        <b>{w.pm25} {w.has_monitor ? "" : "· no monitor"}</b>
                      </div>
                    ))}
                  </div>
                </Section>
                <Section title={`Model card${demo ? " (DEMO, synthetic)" : ""}`}>
                  <table className="pm-table">
                    <thead><tr><th /><th>R²</th><th>RMSE</th><th>MAE</th><th>bias</th></tr></thead>
                    <tbody>
                      <tr><td>Drishti model</td><td>{v.model.r2}</td><td>{v.model.rmse}</td><td>{v.model.mae}</td><td>{v.model.bias}</td></tr>
                      <tr><td>CAMS alone</td><td>{v.cams_raw.r2}</td><td>{v.cams_raw.rmse}</td><td>{v.cams_raw.mae}</td><td>{v.cams_raw.bias}</td></tr>
                      <tr><td>CAMS recalibrated</td><td>{v.cams_recalibrated.r2}</td><td>{v.cams_recalibrated.rmse}</td><td>{v.cams_recalibrated.mae}</td><td>{v.cams_recalibrated.bias}</td></tr>
                    </tbody>
                  </table>
                  <p className="muted small">
                    Spatial block CV (5 folds, 1°×1° blocks, no station in both train and test). µg/m³ except R². 80% interval covers{" "}
                    {Math.round(v.interval_80_coverage * 100)}% of held-out observations. {card.n_stations} stations, {fmt(card.n_samples)} station-days,{" "}
                    {card.training_dates.start} to {card.training_dates.end}.
                  </p>
                  <p className={demo ? "pm-verdict pm-verdict-demo" : "pm-verdict"}>{card.verdict}</p>
                  <p className="muted small">
                    Orientation only: the Stanford 10 km India dataset reports spatial-CV R² {card.benchmark.r2} with a different
                    method and period (<a href={card.benchmark.url} target="_blank" rel="noreferrer">source</a>).
                  </p>
                </Section>
                <details className="pm-how">
                  <summary>How this works</summary>
                  <p>
                    A gradient-boosted model learns the gap between ground monitors and the CAMS satellite-model forecast, using weather
                    (temperature, humidity, wind, boundary-layer height), upwind fire load, location and season. It then predicts at each
                    district centre. Two more models give an 80% range. Features: {card.features.join(", ")}.
                  </p>
                  <ul>{card.limitations.map((l) => <li key={l}>{l}</li>)}</ul>
                </details>
                <p className="muted small">Boundaries: {data.summary.boundaries}.</p>
                <ProvenanceBox p={data.provenance} />
              </>
            )}
          </>
        )}

        {mode === "gap" && (
          <>
            <div className="controls">
              <label>City
                <select value={city} onChange={(e) => setCity(e.target.value)}>
                  {meta.cities.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                </select>
              </label>
              <label>New sensors: <b>{k}</b>
                <input type="range" min={1} max={20} value={k} onChange={(e) => setK(Number(e.target.value))} />
              </label>
              <label className="wide">Coverage radius: <b>{radius} km</b>
                <input type="range" min={1} max={5} step={0.5} value={radius} onChange={(e) => setRadius(Number(e.target.value))} />
              </label>
              <button className="primary wide" onClick={runGap} disabled={loading}>{loading ? "Optimising…" : "Find best sites"}</button>
            </div>
            {loading && !gap && <Spinner label="Placing sensors…" />}
            {gap && (
              <>
                {gap.provenance.mode !== "live" && (
                  <div className="banner">
                    <b>{gap.provenance.mode === "demo" ? "DEMO data." : "Partly demo data."}</b> Monitor locations and/or PM2.5 are simulated
                    unless the provenance box below says LIVE.
                  </div>
                )}
                <div className="stats">
                  <Stat label="population within coverage" value={`${gap.coverage_before_pct}% → ${gap.coverage_after_pct}%`} accent
                    sub={`${gap.monitors.length} monitors now, +${gap.sites.length} proposed`} />
                  <Stat label="people newly covered" value={fmt(gap.people_newly_covered)} sub={`of ${fmt(gap.total_population)} in the area`} />
                </div>
                <Section title="Proposed sites (best first)">
                  <div className="alerts">
                    {gap.sites.map((s) => (
                      <button className="alert" key={s.rank} onClick={() => map.current?.flyTo({ center: [s.lon, s.lat], zoom: 12.5 })}>
                        <span className="alert-kind pm-rank">{s.rank}</span>
                        <span className="alert-main">
                          <b>{fmt(s.people_newly_covered)} people newly covered</b>
                          <small>{s.lat.toFixed(4)}, {s.lon.toFixed(4)} · {s.mean_pm25} µg/m³ ({s.naqi_category})</small>
                        </span>
                      </button>
                    ))}
                  </div>
                </Section>
                <p className="muted small">{gap.method} PM2.5 source: {gap.pm25_source}. Population: WorldPop 2020 (CC BY 4.0).</p>
                <ProvenanceBox p={gap.provenance} />
              </>
            )}
          </>
        )}
      </aside>
      <div className="mapwrap">
        <div ref={container} className="map" />
        {mode === "districts" ? (
          <Legend items={[...NAQI.map((n) => ({ color: n.color, label: n.label })), { color: "#ffffff", label: "dashed outline = no monitor" },
            ...(showNo2 ? [{ color: "#F03B20", label: "NO₂ column overlay (µmol/m²)" }] : [])]} />
        ) : (
          <Legend items={[
            { color: "#d63a2f", label: "uncovered population (darker = more people, worse air)" },
            { color: "#1d4ed8", label: "existing monitor", shape: "dot" },
            { color: "#C2551E", label: "proposed sensor", shape: "dot" },
          ]} />
        )}
      </div>
    </div>
  );
}
