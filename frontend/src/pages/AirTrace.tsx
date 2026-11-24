import { useCallback, useEffect, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import { api } from "../api";
import type { AirTraceResponse, Meta } from "../types";
import { addLayerOnce, setGeoJSON, useMap } from "../components/useMap";
import { BarList, ErrorBox, Legend, PmFiiChart, ProvenanceBox, Section, Spinner, Stat } from "../components/ui";

const EMPTY: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: [] };

export default function AirTrace({ meta, onProvenance }: { meta: Meta; onProvenance: (m: string) => void }) {
  const [city, setCity] = useState("delhi");
  const [hours, setHours] = useState(48);
  const [arrival, setArrival] = useState("");
  const [data, setData] = useState<AirTraceResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [playing, setPlaying] = useState(false);
  const { container, map, ready } = useMap([76.2, 29.6], 5.6);
  const anim = useRef<number | null>(null);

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
        "line-color": ["case", ["get", "is_central"], "#1F4D3A", "#4d8a6e"],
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
      paint: { "circle-radius": 9, "circle-color": "#1F4D3A", "circle-stroke-color": "#fff", "circle-stroke-width": 3 },
    });
    addLayerOnce(m, {
      id: "cluster-labels", type: "symbol", source: "clusters",
      layout: { "text-field": ["get", "label"], "text-size": 12, "text-offset": [0, 1.2], "text-font": ["Noto Sans Bold"] },
      paint: { "text-color": "#7a1f0a", "text-halo-color": "#fff", "text-halo-width": 1.6 },
    });
    addLayerOnce(m, {
      id: "city-label", type: "symbol", source: "city",
      layout: { "text-field": ["get", "name"], "text-size": 13, "text-offset": [0, 1.4], "text-font": ["Noto Sans Bold"] },
      paint: { "text-color": "#1F4D3A", "text-halo-color": "#fff", "text-halo-width": 2 },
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
            </div>
            <p className="interp">{s.interpretation}</p>
            <Section title="Source areas (share of fire influence)">
              <BarList items={data.clusters.slice(0, 8).map((c) => ({
                label: c.label, value: c.share_pct,
                hint: `${c.fire_count} fires · ${c.total_frp_mw} MW · ~${c.mean_transport_h} h transport`,
              }))} />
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
          { color: "#1F4D3A", label: "central trajectory", shape: "line" },
          { color: "#4d8a6e", label: "ensemble members", shape: "line" },
          { color: "#C2551E", label: "fire on path (size = FRP)", shape: "dot" },
          { color: "#9aa5a0", label: "fire off path", shape: "dot" },
        ]} />
      </div>
    </div>
  );
}
