import { useCallback, useEffect, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import { api } from "../api";
import type { CityLensResponse, CitySimResponse, Meta } from "../types";
import { addLayerOnce, fitBbox, setGeoJSON, useMap } from "../components/useMap";
import { ErrorBox, Legend, ProvenanceBox, Section, Spinner, Stat } from "../components/ui";

type View = "heat" | "canopy" | "hotspots" | "cooling";

const HEAT_RAMP = ["#2c7bb6", "#abd9e9", "#ffffbf", "#fdae61", "#d7191c"];

export default function CityLens({ meta, onProvenance }: { meta: Meta; onProvenance: (m: string) => void }) {
  const [city, setCity] = useState("delhi");
  const [season, setSeason] = useState<"summer" | "winter">("summer");
  const [cellM, setCellM] = useState(500);
  const [data, setData] = useState<CityLensResponse | null>(null);
  const [sim, setSim] = useState<CitySimResponse | null>(null);
  const [canopy, setCanopy] = useState(10);
  const [target, setTarget] = useState<"hottest" | "all" | "selected">("hottest");
  const [topN, setTopN] = useState(25);
  const [selected, setSelected] = useState<string[]>([]);
  const [view, setView] = useState<View>("heat");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { container, map, ready } = useMap([77.1, 28.64], 9.6);
  const debounce = useRef<number | undefined>(undefined);

  const run = useCallback(async () => {
    setLoading(true);
    setError(null);
    setSim(null);
    try {
      const d = await api.cityLens({ city, season, cell_m: cellM });
      setData(d);
      onProvenance(d.provenance.mode);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, [city, season, cellM, onProvenance]);

  useEffect(() => {
    run();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // simulation re-runs (debounced) whenever the slider or target changes
  useEffect(() => {
    if (!data) return;
    window.clearTimeout(debounce.current);
    debounce.current = window.setTimeout(async () => {
      try {
        const s = await api.simulate({ city, season, cell_m: cellM, canopy_add_pct: canopy, target, top_n: topN, cell_ids: selected });
        setSim(s);
      } catch (e) {
        setError((e as Error).message);
      }
    }, 250);
    return () => window.clearTimeout(debounce.current);
  }, [canopy, target, topN, selected, data, city, season, cellM]);

  const range = data ? [data.summary.lst_p5_c, data.summary.lst_p95_c] : [30, 45];

  useEffect(() => {
    const m = map.current;
    if (!m || !ready || !data) return;
    setGeoJSON(m, "cells", sim?.cells ?? data.cells);
    const [lo, hi] = range;
    const step = (hi - lo) / 4;
    const lstProp = view === "cooling" ? "lst_after_c" : "lst_c";
    const color: maplibregl.ExpressionSpecification =
      view === "canopy"
        ? ["interpolate", ["linear"], ["get", "canopy_pct"], 0, "#f3efe4", 10, "#b7d4a8", 25, "#4d8a6e", 45, "#1F4D3A"]
        : view === "hotspots"
          ? ["case", ["get", "hotspot"], "#d7191c", ["get", "coldspot"], "#2c7bb6", "#e5e7eb"]
          : ["interpolate", ["linear"], ["coalesce", ["get", lstProp], ["get", "lst_c"]],
              ...HEAT_RAMP.flatMap((c, i) => [lo + step * i, c])] as maplibregl.ExpressionSpecification;
    addLayerOnce(m, { id: "cells", type: "fill", source: "cells", paint: { "fill-color": "#ccc", "fill-opacity": 0.72 } });
    addLayerOnce(m, {
      id: "cells-treated", type: "line", source: "cells",
      filter: ["<", ["coalesce", ["get", "delta_c"], 0], -0.01],
      paint: { "line-color": "#1F4D3A", "line-width": 1.6 },
    });
    m.setPaintProperty("cells", "fill-color", color);
    setGeoJSON(m, "selected", {
      type: "FeatureCollection",
      features: (data.cells.features as GeoJSON.Feature[]).filter((f) => selected.includes(String(f.properties?.id))),
    });
    addLayerOnce(m, { id: "selected", type: "line", source: "selected", paint: { "line-color": "#C2551E", "line-width": 2.5 } });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, sim, view, selected, ready, map]);

  useEffect(() => {
    const m = map.current;
    if (m && ready && data) fitBbox(m, data.city.bbox, 20);
  }, [data, ready, map]);

  useEffect(() => {
    const m = map.current;
    if (!m || !ready) return;
    const popup = new maplibregl.Popup({ closeButton: false, closeOnClick: false });
    const onMove = (e: maplibregl.MapLayerMouseEvent) => {
      const p = e.features?.[0]?.properties as Record<string, number | string | boolean> | undefined;
      if (!p) return;
      popup.setLngLat(e.lngLat).setHTML(
        `<b>${p.lst_c} °C</b> surface · canopy ${p.canopy_pct}%<br/>Gi* z = ${p.gi_z}${p.hotspot ? " · <b>hot spot</b>" : ""}` +
          (p.delta_c !== undefined && Number(p.delta_c) < 0 ? `<br/>with trees: <b>${p.lst_after_c} °C</b> (${p.delta_c})` : ""),
      ).addTo(m);
    };
    const onLeave = () => popup.remove();
    const onClick = (e: maplibregl.MapLayerMouseEvent) => {
      const id = String(e.features?.[0]?.properties?.id ?? "");
      if (!id) return;
      setTarget("selected");
      setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));
    };
    const attach = () => {
      if (!m.getLayer("cells")) return false;
      m.on("mousemove", "cells", onMove);
      m.on("mouseleave", "cells", onLeave);
      m.on("click", "cells", onClick);
      return true;
    };
    let attached = attach();
    const retry = () => { if (!attached) attached = attach(); };
    m.on("idle", retry);
    return () => {
      m.off("idle", retry);
      m.off("mousemove", "cells", onMove);
      m.off("mouseleave", "cells", onLeave);
      m.off("click", "cells", onClick);
      popup.remove();
    };
  }, [ready, map]);

  const r = sim?.result;
  const md = data?.model;
  return (
    <div className="layout">
      <aside className="panel">
        <h2>City Lens</h2>
        <p className="lede">Landsat surface temperature shows which neighbourhoods overheat; a cooling model fitted on the city's own data estimates what new tree canopy would do.</p>
        <div className="controls">
          <label>City
            <select value={city} onChange={(e) => setCity(e.target.value)}>
              {meta.cities.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </label>
          <label>Season
            <select value={season} onChange={(e) => setSeason(e.target.value as "summer" | "winter")}>
              <option value="summer">Summer (Apr–Jun)</option>
              <option value="winter">Winter (Dec–Feb)</option>
            </select>
          </label>
          <label>Cell size
            <select value={cellM} onChange={(e) => setCellM(Number(e.target.value))}>
              {[300, 500, 1000].map((c) => <option key={c} value={c}>{c} m</option>)}
            </select>
          </label>
          <button className="primary" onClick={() => { setSelected([]); run(); }} disabled={loading}>{loading ? "Loading…" : "Map heat"}</button>
        </div>
        <ErrorBox error={error} />
        {loading && !data && <Spinner label="Compositing Landsat scenes…" />}
        {data && md && (
          <>
            <div className="stats">
              <Stat label="mean surface temp" value={`${data.summary.lst_mean_c} °C`} sub={`5–95%: ${data.summary.lst_p5_c}–${data.summary.lst_p95_c} °C`} />
              <Stat label="hot-spot cells (Gi*, 95%)" value={data.summary.hotspot_cells} accent
                sub={`${data.summary.hotspot_mean_canopy_pct ?? "–"}% canopy vs ${data.summary.city_mean_canopy_pct}% city`} />
              <Stat label="cooling per +10 pp canopy" value={`${Math.abs(md.cooling_c_per_10pct_canopy)} °C`} sub={`surface temp · R² ${md.r2}`} />
            </div>
            <Section title="Tree-planting simulator">
              <label className="slider">Add canopy: <b>+{canopy} pp</b>
                <input type="range" min={0} max={40} value={canopy} onChange={(e) => setCanopy(Number(e.target.value))} />
              </label>
              <div className="seg">
                {(["hottest", "selected", "all"] as const).map((t) => (
                  <button key={t} className={target === t ? "on" : ""} onClick={() => setTarget(t)}>
                    {t === "hottest" ? `Hottest ${topN}` : t === "selected" ? `Selected (${selected.length})` : "Whole city"}
                  </button>
                ))}
              </div>
              {target === "hottest" && (
                <label className="slider">Cells to treat: <b>{topN}</b>
                  <input type="range" min={5} max={200} step={5} value={topN} onChange={(e) => setTopN(Number(e.target.value))} />
                </label>
              )}
              {target === "selected" && <p className="muted small">Click cells on the map to select or deselect them.</p>}
              {r && (
                <div className="stats sim">
                  <Stat label="cooler surfaces (treated)" value={`−${r.mean_lst_cooling_treated_c} °C`} sub={`≈ −${r.approx_air_cooling_treated_c} °C air`} accent />
                  <Stat label="new canopy" value={`${r.canopy_added_ha} ha`} sub={`≈ ${r.trees_needed_est.toLocaleString()} trees`} />
                  <Stat label="treated cells, mean" value={r.treated_mean_lst_before_c === null ? "–" : `${r.treated_mean_lst_before_c} → ${r.treated_mean_lst_after_c} °C`}
                    sub={`extreme-heat cells ${r.extreme_heat_cells_before} → ${r.extreme_heat_cells_after}`} />
                </div>
              )}
            </Section>
            <p className="muted small">Model: {md.method}, {md.n_pixels.toLocaleString()} pixels. Air-temperature effect is roughly 0.4× the surface effect.</p>
            <ProvenanceBox p={data.provenance} />
          </>
        )}
      </aside>
      <div className="mapwrap">
        <div ref={container} className="map" />
        <div className="map-tools">
          <div className="seg">
            {(["heat", "canopy", "hotspots", "cooling"] as View[]).map((v) => (
              <button key={v} className={view === v ? "on" : ""} onClick={() => setView(v)}>
                {v === "cooling" ? "With trees" : v[0].toUpperCase() + v.slice(1)}
              </button>
            ))}
          </div>
        </div>
        <Legend items={
          view === "canopy"
            ? [{ color: "#f3efe4", label: "0%" }, { color: "#4d8a6e", label: "25%" }, { color: "#1F4D3A", label: "45%+" }]
            : view === "hotspots"
              ? [{ color: "#d7191c", label: "hot spot (Gi* z > 1.96)" }, { color: "#2c7bb6", label: "cool spot" }]
              : HEAT_RAMP.map((c, i) => ({ color: c, label: `${(range[0] + ((range[1] - range[0]) / 4) * i).toFixed(0)} °C` }))
        } />
      </div>
    </div>
  );
}
