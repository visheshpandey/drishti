import { useCallback, useEffect, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import { api } from "../api";
import type { AirTraceResponse, Meta, WhatIfResult } from "../types";
import { addLayerOnce, setGeoJSON, useMap } from "../components/useMap";
import { HealthBadge } from "../components/HealthBadge";
import { No2Card, No2Toggle, useNo2Layer } from "../components/No2Layer";
import { ErrorBox, Legend, PmFiiChart, ProvenanceBox, Section, Spinner, Stat } from "../components/ui";

const EMPTY: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: [] };

export default function AirTrace({ meta, onProvenance }: { meta: Meta; onProvenance: (m: string) => void }) {
  const [city, setCity] = useState("delhi");
  const [hours, setHours] = useState(48);
  const [arrival, setArrival] = useState("");
  const [data, setData] = useState<AirTraceResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [playing, setPlaying] = useState(false);
  const [reductions, setReductions] = useState<Record<string, number>>({});
  const [wi, setWi] = useState<WhatIfResult | null>(null);
  const [wiError, setWiError] = useState<string | null>(null);
  const { container, map, ready } = useMap([76.2, 29.6], 5.6);
  const anim = useRef<number | null>(null);
  const [showKilns, setShowKilns] = useState(true);
  const [showNo2, setShowNo2] = useState(false);
  const no2Bbox = data ? [data.city.lon - 5, data.city.lat - 3.5, data.city.lon + 5, data.city.lat + 3.5] : null;
  const no2 = useNo2Layer(map, ready, showNo2, no2Bbox);

  const run = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const d = await api.airTrace({
        city,
        hours_back: hours,
        members: 27,
        arrival: arrival ? new Date(arrival).toISOString() : undefined,
      });
      setData(d);
      setReductions({});
      setWi(null);
      onProvenance(d.provenance.mode);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, [city, hours, arrival, onProvenance]);

  useEffect(() => {
    run();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ---- map layers
  useEffect(() => {
    const m = map.current;
    if (!m || !ready || !data) return;
    setGeoJSON(m, "traj", data.trajectories);
    setGeoJSON(m, "fires", data.fires);
    setGeoJSON(m, "parcels", EMPTY);
    setGeoJSON(m, "city", {
      type: "Feature",
      properties: { name: data.city.name },
      geometry: { type: "Point", coordinates: [data.city.lon, data.city.lat] },
    });
    setGeoJSON(m, "clusters", {
      type: "FeatureCollection",
      features: data.clusters.slice(0, 6).map((c) => ({
        type: "Feature",
        properties: { label: `${c.district ?? c.label} ${c.share_pct}%` },
        geometry: { type: "Point", coordinates: [c.lon, c.lat] },
      })),
    });
    addLayerOnce(m, {
      id: "fires-glow", type: "circle", source: "fires",
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["get", "influence_norm"], 0, 0, 1, 18],
        "circle-color": "#C2551E", "circle-opacity": 0.18, "circle-blur": 0.8,
      },
    });
    addLayerOnce(m, {
      id: "fires", type: "circle", source: "fires",
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["sqrt", ["get", "frp"]], 0.5, 1.8, 10, 6],
        "circle-color": ["interpolate", ["linear"], ["get", "influence_norm"], 0, "#9aa5a0", 0.05, "#e8a33d", 0.4, "#C2551E", 1, "#7a1f0a"],
        "circle-stroke-width": 0.5, "circle-stroke-color": "#fff",
      },
    });
    addLayerOnce(m, {
      id: "traj", type: "line", source: "traj",
      layout: { "line-cap": "round", "line-join": "round" },
      paint: {
        "line-color": ["case", ["get", "is_central"], "#f3f7f4", "#6fb79a"],
        "line-width": ["case", ["get", "is_central"], 3.2, 1],
        "line-opacity": ["case", ["get", "is_central"], 0.95, 0.4],
      },
    });
    addLayerOnce(m, {
      id: "parcels", type: "circle", source: "parcels",
      paint: { "circle-radius": 3.5, "circle-color": "#5b3a29", "circle-opacity": 0.75 },
    });
    addLayerOnce(m, {
      id: "city", type: "circle", source: "city",
      paint: { "circle-radius": 9, "circle-color": "#0f1b20", "circle-stroke-color": "#ffb27a", "circle-stroke-width": 3 },
    });
    addLayerOnce(m, {
      id: "cluster-labels", type: "symbol", source: "clusters",
      layout: { "text-field": ["get", "label"], "text-size": 12, "text-offset": [0, 1.2], "text-font": ["Noto Sans Bold"] },
      paint: { "text-color": "#ffb27a", "text-halo-color": "rgba(5,9,13,.92)", "text-halo-width": 1.6 },
    });
    addLayerOnce(m, {
      id: "city-label", type: "symbol", source: "city",
      layout: { "text-field": ["get", "name"], "text-size": 13, "text-offset": [0, 1.4], "text-font": ["Noto Sans Bold"] },
      paint: { "text-color": "#f3f7f4", "text-halo-color": "rgba(5,9,13,.92)", "text-halo-width": 2 },
    });

    const b = new maplibregl.LngLatBounds();
    data.trajectories.features.forEach((f) => (f.geometry as GeoJSON.LineString).coordinates.forEach((c) => b.extend(c as [number, number])));
    data.clusters.slice(0, 5).forEach((c) => b.extend([c.lon, c.lat]));
    m.fitBounds(b, { padding: 60, duration: 900 });

    const popup = new maplibregl.Popup({ closeButton: false, closeOnClick: false });
    const onMove = (e: maplibregl.MapLayerMouseEvent) => {
      const p = e.features?.[0]?.properties as Record<string, number | string> | undefined;
      if (!p) return;
      m.getCanvas().style.cursor = "pointer";
      popup.setLngLat(e.lngLat).setHTML(
        `<b>Fire</b> · ${p.sat}<br/>FRP ${p.frp} MW · ${p.age_h} h before arrival<br/>On-path in ${Math.round(Number(p.hit_rate) * 100)}% of ensemble runs`,
      ).addTo(m);
    };
    const onLeave = () => { m.getCanvas().style.cursor = ""; popup.remove(); };
    m.on("mousemove", "fires", onMove);
    m.on("mouseleave", "fires", onLeave);
    return () => { m.off("mousemove", "fires", onMove); m.off("mouseleave", "fires", onLeave); popup.remove(); };
  }, [data, ready, map]);

  // ---- brick kilns on the air path (a count layer; never a PM2.5 share)
  useEffect(() => {
    const m = map.current;
    if (!m || !ready || !data) return;
    setGeoJSON(m, "kilns", data.kilns?.geojson ?? EMPTY);
    addLayerOnce(m, {
      id: "kilns", type: "circle", source: "kilns",
      layout: { visibility: showKilns ? "visible" : "none" },
      paint: {
        "circle-radius": 3, "circle-color": ["match", ["get", "type"], "Zigzag", "#4aa3df", "CFCBK", "#b38be0", "#e0b44a"],
        "circle-opacity": 0.8, "circle-stroke-width": 0.4, "circle-stroke-color": "#0f1b20",
      },
    }, m.getLayer("traj") ? "traj" : undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, ready, map]);

  useEffect(() => {
    const m = map.current;
    if (m && ready && m.getLayer("kilns")) m.setLayoutProperty("kilns", "visibility", showKilns ? "visible" : "none");
  }, [showKilns, data, ready, map]);

  // ---- what-if: re-estimate today's PM2.5 when sliders move (debounced; backend caches the trace)
  useEffect(() => {
    const active = Object.fromEntries(Object.entries(reductions).filter(([, v]) => v > 0));
    if (!data || Object.keys(active).length === 0) { setWi(null); setWiError(null); return; }
    const h = setTimeout(async () => {
      try {
        const r = await api.whatIf({ city: data.city.id, hours_back: hours, members: 27, arrival: data.arrival, reductions: active });
        setWi(r.result);
        setWiError(null);
      } catch (e) {
        setWiError((e as Error).message);
      }
    }, 300);
    return () => clearTimeout(h);
  }, [reductions, data, hours]);

  // dim the fires of districts that are switched off
  useEffect(() => {
    const m = map.current;
    if (!m || !ready || !data || !m.getLayer("fires")) return;
    const off = Object.entries(reductions).filter(([, v]) => v >= 100).map(([k]) => k);
    const dim: maplibregl.ExpressionSpecification = ["case", ["in", ["get", "cluster"], ["literal", off]], 0.08, 1];
    m.setPaintProperty("fires", "circle-opacity", dim);
    m.setPaintProperty("fires", "circle-stroke-opacity", dim);
    m.setPaintProperty("fires-glow", "circle-opacity", ["case", ["in", ["get", "cluster"], ["literal", off]], 0, 0.18]);
  }, [reductions, data, ready, map]);

  const setRed = (label: string, v: number) => setReductions((r) => ({ ...r, [label]: v }));
  const stopTop3 = () => setReductions(Object.fromEntries((data?.clusters ?? []).slice(0, 3).map((c) => [c.label, 100])));

  // ---- animate air parcels flowing from sources to the city (forward in time)
  useEffect(() => {
    const m = map.current;
    if (!m || !ready || !data) return;
    if (!playing) {
      if (anim.current) cancelAnimationFrame(anim.current);
      setGeoJSON(m, "parcels", EMPTY);
      return;
    }
    const lines = data.trajectories.features.map((f) => (f.geometry as GeoJSON.LineString).coordinates);
    const n = lines[0].length;
    const start = performance.now();
    const dur = 6000;
    const tick = (t: number) => {
      const k = ((t - start) % dur) / dur; // 0 -> 1
      const pos = (n - 1) * (1 - k); // walk from oldest point to arrival
      const i = Math.floor(pos), f = pos - i;
      setGeoJSON(m, "parcels", {
        type: "FeatureCollection",
        features: lines.map((l) => {
          const a = l[Math.min(i, n - 1)], b = l[Math.max(i - 1, 0)];
          return { type: "Feature", properties: {}, geometry: { type: "Point", coordinates: [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f] } };
        }),
      });
      anim.current = requestAnimationFrame(tick);
    };
    anim.current = requestAnimationFrame(tick);
    return () => { if (anim.current) cancelAnimationFrame(anim.current); };
  }, [playing, data, ready, map]);

  const s = data?.summary;
  const share = s?.fire_share;
  return (
    <div className="layout">
      <aside className="panel">
        <h2>Air Trace</h2>
        <p className="lede">Where did the smoke in a city's air come from? Ensemble back-trajectories from the city are matched against NASA VIIRS fire detections and timed to when each fire was burning.</p>
        <div className="controls">
          <label>City
            <select value={city} onChange={(e) => setCity(e.target.value)}>
              {meta.cities.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </label>
          <label>Look back
            <select value={hours} onChange={(e) => setHours(Number(e.target.value))}>
              {[24, 36, 48, 72, 96].map((h) => <option key={h} value={h}>{h} hours</option>)}
            </select>
          </label>
          <label className="wide">Arrival time (local, blank = now)
            <input type="datetime-local" value={arrival} onChange={(e) => setArrival(e.target.value)} />
          </label>
          <button className="primary wide" onClick={run} disabled={loading}>{loading ? "Tracing…" : "Trace sources"}</button>
        </div>
        <ErrorBox error={error} />
        {loading && !data && <Spinner label="Running 27-member trajectory ensemble…" />}
        {data && s && (
          <>
            <div className="stats">
              <Stat label="fires on the air path" value={s.fires_on_path} sub={`of ${s.fires_in_window} detected`} />
              <Stat label="largest upwind source" value={s.top_source ?? "None"} accent />
              <Stat
                label="fire-linked PM2.5 today"
                value={share?.reliable ? `${share.today_share_pct}%` : "n/a"}
                sub={share?.reliable ? `≈${share.today_fire_ugm3} µg/m³ · R² ${share.r2}` : "link too weak to state"}
              />
              <Stat label="air path, last 48 h" value={`${s.central_path_km} km`} sub={`${s.mean_transport_speed_kmh} km/h mean`} />
              <Stat
                label={`${data.city.name} PM2.5 today`}
                value={s.pm25_today != null ? `${s.pm25_today} µg/m³` : "n/a"}
                sub={<HealthBadge pm25={s.pm25_today} />}
              />
              <Stat
                label="PM2.5 emitted by fires (t, est.)"
                value={`${s.pm25_emitted_tonnes.central}`}
                sub={`range ${s.pm25_emitted_tonnes.low}–${s.pm25_emitted_tonnes.high} t (burn 0.5–2 h per detection)`}
              />
            </div>
            {share?.reliable && share.today_fire_ugm3 != null && (
              <p className="foot" style={{ marginTop: 0 }}>
                Fire smoke today ≈ <HealthBadge pm25={share.today_fire_ugm3} cigarettesOnly />
              </p>
            )}
            <p className="interp">{s.interpretation}</p>
            {data.kilns && (
              <Section title="Brick kilns on the air path" right={
                <label className="chk" style={{ display: "flex", gap: 6, alignItems: "center" }}>
                  <input type="checkbox" checked={showKilns} onChange={(e) => setShowKilns(e.target.checked)} /> Brick kilns
                </label>}>
                {data.kilns.available ? (
                  <>
                    <p className="interp" style={{ marginTop: 0 }}>
                      <b>{data.kilns.kilns_on_path.toLocaleString("en-IN")} kilns</b> on today's air path
                      {data.kilns.top_districts.length ? ` (top: ${data.kilns.top_districts.slice(0, 3).map((d) => `${d.district ?? d.label} ${d.kilns_on_path}`).join(", ")})` : ""}.
                    </p>
                    {data.kilns.top_districts.slice(0, 5).map((d) => (
                      <div className="src-row" key={d.label} style={{ gridTemplateColumns: "1fr" }}>
                        <span className="src-name">{d.label} · {d.kilns_on_path} kilns</span>
                        <span className="src-meta">{Object.entries(d.by_type).map(([t, n]) => `${n} ${t}`).join(" · ")}</span>
                      </div>
                    ))}
                    <div className="foot">
                      {data.kilns.season_note} {data.kilns.caveat} {data.kilns.demo_set ? "DEMO kiln set (real data file not installed)." : `Source: ${data.kilns.source}.`}
                    </div>
                  </>
                ) : <div className="foot">{data.kilns.reason ?? "Kiln layer unavailable."}</div>}
              </Section>
            )}
            <Section title="Satellite NO₂ (Sentinel-5P)" right={<No2Toggle on={showNo2} onChange={setShowNo2} loading={no2.loading} />}>
              {showNo2 ? <No2Card data={no2.data} error={no2.error} /> : <div className="foot">Toggle to overlay the 14-day mean tropospheric NO₂ column and its power-plant-labelled hotspots.</div>}
            </Section>
            <Section title="Source areas: what if they stopped burning?" right={<button onClick={stopTop3}>Stop top-3 districts</button>}>
              {data.clusters.slice(0, 8).map((c) => {
                const red = reductions[c.label] ?? 0;
                const t = c.pm25_tonnes;
                return (
                  <div className="src-row" key={c.id}>
                    <input type="checkbox" aria-label={`Switch off ${c.label}`} checked={red >= 100}
                      onChange={(e) => setRed(c.label, e.target.checked ? 100 : 0)} />
                    <span className="src-name" title={c.label}>{c.label} · {c.share_pct}%</span>
                    <span title={t ? `Assumes each detection burned 0.5 / 1 / 2 h (range ${t.low}–${t.high} t). FRP x duration x 0.368 kg/MJ (Wooster 2005) x 8.8 g PM2.5/kg (rice straw).` : ""}>
                      {t ? `${t.central} t` : ""}
                    </span>
                    <span className="src-meta">{c.fire_count} fires · {c.total_frp_mw} MW · ~{c.mean_transport_h} h transport · PM2.5 emitted (t, est.)</span>
                    <label className="src-slider">
                      <input type="range" min={0} max={100} step={5} value={red} onChange={(e) => setRed(c.label, Number(e.target.value))} />
                      <span>{red}% stopped</span>
                    </label>
                  </div>
                );
              })}
              {wiError && <ErrorBox error={wiError} />}
              {wi && (
                <div className="whatif-card">
                  {wi.reliable && wi.pm25_before != null && wi.pm25_after != null ? (
                    <>
                      <b>{data.city.name} PM2.5 today {wi.pm25_before} → {wi.pm25_after} µg/m³</b>{" "}
                      ({(wi.delta_pm25 ?? 0).toFixed(0)} · {(wi.delta_cigarettes ?? 0).toFixed(1)} cigarettes)
                      <div className="foot">Fire influence {wi.influence_change_pct}%. Uses the 7-day fitted fire-to-PM2.5 slope; a statistical estimate, not a forecast.</div>
                    </>
                  ) : (
                    <>
                      <b>Fire influence on {data.city.name} changes by {wi.influence_change_pct}%</b>
                      <div className="foot">{wi.reason ?? "PM2.5 change not estimated."}</div>
                    </>
                  )}
                </div>
              )}
              <div className="foot">Health context is approximate (Berkeley Earth cigarette equivalence, CPCB NAQI, WHO 2021).</div>
            </Section>
            <Section title="7-day check: does smoke track PM2.5?">
              <PmFiiChart days={data.pm25.days} pm={data.pm25.pm25} fii={data.pm25.fii} />
            </Section>
            <ProvenanceBox p={data.provenance} />
          </>
        )}
      </aside>
      <div className="mapwrap">
        <div ref={container} className="map" />
        <div className="map-tools">
          <button onClick={() => setPlaying((p) => !p)} disabled={!data}>{playing ? "■ Stop" : "▶ Play air flow"}</button>
        </div>
        <Legend items={[
          { color: "#f3f7f4", label: "central trajectory", shape: "line" },
          { color: "#4d8a6e", label: "ensemble members", shape: "line" },
          { color: "#C2551E", label: "fire on path (size = FRP)", shape: "dot" },
          { color: "#9aa5a0", label: "fire off path", shape: "dot" },
          ...(showKilns && data?.kilns?.available ? [
            { color: "#e0b44a", label: "brick kiln (FCBK)", shape: "dot" as const },
            { color: "#4aa3df", label: "brick kiln (zigzag)", shape: "dot" as const },
          ] : []),
          ...(showNo2 ? [{ color: "#F03B20", label: "NO₂ column (µmol/m², darker = higher)" }] : []),
        ]} />
      </div>
    </div>
  );
}
