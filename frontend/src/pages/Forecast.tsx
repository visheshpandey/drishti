import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import { api } from "../api";
import type { ForecastCity, Meta, RiskBand, SmokeForecastResponse } from "../types";
import { addLayerOnce, setGeoJSON, useMap } from "../components/useMap";
import { ErrorBox, Legend, ProvenanceBox, Section, Spinner, Stat } from "../components/ui";

const EMPTY: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: [] };
const RISK_COLOR: Record<RiskBand, string> = { high: "#b3261e", moderate: "#e8a33d", low: "#4d8a6e", unrated: "#9aa5a0" };
const RISK_LABEL: Record<RiskBand, string> = { high: "High", moderate: "Moderate", low: "Low", unrated: "Not rated" };

const ist = (iso: string, withDay = true) =>
  new Date(iso).toLocaleString("en-IN", {
    timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hour12: false,
    ...(withDay ? { weekday: "short", day: "numeric", month: "short" } : {}),
  }) + " IST";

function Spark({ city, hour }: { city: ForecastCity; hour: number }) {
  const W = 120, H = 28;
  const v = city.series.map((p) => p.index);
  const max = Math.max(1e-9, ...v);
  const x = (i: number) => (W * i) / Math.max(1, v.length - 1);
  const y = (val: number) => H - 3 - ((H - 6) * val) / max;
  const pts = v.map((val, i) => `${x(i).toFixed(1)},${y(val).toFixed(1)}`).join(" ");
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} role="img" aria-label={`${city.name} smoke index over the forecast`}>
      <polyline points={pts} fill="none" stroke={RISK_COLOR[city.peak_risk]} strokeWidth={1.6} />
      <line x1={x(hour)} x2={x(hour)} y1={0} y2={H} stroke="#ff8a3d" strokeWidth={1} opacity={0.8} />
    </svg>
  );
}

export default function Forecast({ meta, onProvenance }: { meta: Meta; onProvenance: (m: string) => void }) {
  const [hoursAhead, setHoursAhead] = useState<24 | 48>(48);
  const [data, setData] = useState<SmokeForecastResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [hour, setHour] = useState(0);
  const [playing, setPlaying] = useState(false);
  const { container, map, ready } = useMap([77.0, 29.8], 5.4);
  const cityIds = useMemo(() => meta.cities.map((c) => c.id), [meta]);
  const hourRef = useRef(0);
  hourRef.current = hour;

  const run = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const d = await api.smokeForecast({ hours_ahead: hoursAhead, cities: cityIds });
      setData(d);
      setHour(0);
      setPlaying(false);
      onProvenance(d.provenance.mode);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, [hoursAhead, cityIds, onProvenance]);

  useEffect(() => {
    run();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ---- static layers: cities coloured by peak risk
  useEffect(() => {
    const m = map.current;
    if (!m || !ready || !data) return;
    setGeoJSON(m, "fc-cities", {
      type: "FeatureCollection",
      features: data.cities.map((c) => ({
        type: "Feature",
        properties: { name: c.name, risk: c.peak_risk, color: RISK_COLOR[c.peak_risk] },
        geometry: { type: "Point", coordinates: [c.lon, c.lat] },
      })),
    });
    setGeoJSON(m, "fc-puffs", EMPTY);
    addLayerOnce(m, {
      id: "fc-puffs", type: "circle", source: "fc-puffs",
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 4, ["*", ["get", "sigma"], 0.18], 8, ["*", ["get", "sigma"], 2.6]],
        "circle-color": "#5b3a29",
        "circle-opacity": ["interpolate", ["linear"], ["get", "w"], 0, 0.04, 1, 0.5],
        "circle-blur": 0.9,
      },
    });
    addLayerOnce(m, {
      id: "fc-cities", type: "circle", source: "fc-cities",
      paint: { "circle-radius": 7, "circle-color": ["get", "color"], "circle-stroke-color": "#fff", "circle-stroke-width": 2.5 },
    });
    addLayerOnce(m, {
      id: "fc-city-labels", type: "symbol", source: "fc-cities",
      layout: { "text-field": ["get", "name"], "text-size": 11.5, "text-offset": [0, 1.3], "text-font": ["Noto Sans Bold"] },
      paint: { "text-color": "#f3f7f4", "text-halo-color": "rgba(5,9,13,.92)", "text-halo-width": 1.8 },
    });
    const b = new maplibregl.LngLatBounds();
    data.cities.forEach((c) => b.extend([c.lon, c.lat]));
    m.fitBounds(b, { padding: 70, duration: 800, maxZoom: 6.5 });
  }, [data, ready, map]);

  // ---- per-hour puff cloud
  useEffect(() => {
    const m = map.current;
    if (!m || !ready || !data) return;
    const frame = data.puffs_by_hour[Math.min(hour, data.puffs_by_hour.length - 1)];
    setGeoJSON(m, "fc-puffs", {
      type: "FeatureCollection",
      features: (frame?.puffs ?? []).map(([lat, lon, w, sigma]) => ({
        type: "Feature",
        properties: { w, sigma },
        geometry: { type: "Point", coordinates: [lon, lat] },
      })),
    });
  }, [hour, data, ready, map]);

  // ---- play
  useEffect(() => {
    if (!playing || !data) return;
    const n = data.puffs_by_hour.length;
    const id = setInterval(() => setHour((h) => (h + 1 >= n ? 0 : h + 1)), 350);
    return () => clearInterval(id);
  }, [playing, data]);

  const frameTime = data?.puffs_by_hour[Math.min(hour, data.puffs_by_hour.length - 1)]?.t;
  const atRisk = (data?.cities ?? []).filter((c) => c.peak_risk === "high" || c.peak_risk === "moderate");
  const tomorrowTop = (data?.cities ?? []).slice(0, 12);

  return (
    <div className="layout">
      <aside className="panel">
        <h2>Smoke forecast</h2>
        <p className="lede">Where will smoke from today's fires go in the next {hoursAhead} hours? Each fire cell releases hourly puffs that drift with forecast winds; cities are rated against their own recent worst smoke day.</p>
        <div className="banner" role="note">
          <b>Forecast assumes today's fires keep burning. Estimate, not an official forecast.</b>
          <small>New fires, rain, and wind-forecast errors are not captured. Use official CPCB/IMD/SAFAR advisories for decisions.</small>
        </div>
        <div className="controls">
          <label>Horizon
            <select value={hoursAhead} onChange={(e) => setHoursAhead(Number(e.target.value) as 24 | 48)}>
              <option value={24}>24 hours</option>
              <option value={48}>48 hours</option>
            </select>
          </label>
          <button className="primary" onClick={run} disabled={loading}>{loading ? "Forecasting…" : "Update forecast"}</button>
        </div>
        <ErrorBox error={error} />
        {loading && !data && <Spinner label="Advecting smoke puffs through forecast winds…" />}
        {data && (
          <>
            <div className="stats">
              <Stat label="cities at moderate or high risk" value={atRisk.length} sub={`of ${data.cities.length} checked`} accent />
              <Stat label="fire sources (0.25° cells)" value={data.sources.count} sub={`${data.sources.total_frp_mw} MW total FRP`} />
            </div>
            <Section title="Cities at risk, ranked">
              {tomorrowTop.map((c) => (
                <div className="fc-row" key={c.id}>
                  <span className="fc-pill" style={{ background: RISK_COLOR[c.peak_risk] }}>{RISK_LABEL[c.peak_risk]}</span>
                  <div className="fc-main">
                    <b>{c.name}</b>
                    <div className="fc-meta">
                      Peak {ist(c.peak_t)}
                      {c.peak_pct_of_ref != null && <> · {Math.round(c.peak_pct_of_ref)}% of its 7-day worst</>}
                    </div>
                    <div className="fc-meta">
                      {c.pm25_available && c.peak_pm25_increment != null
                        ? <>Fire-linked PM2.5 ≈ +{Math.round(c.peak_pm25_increment)} µg/m³ (≈{c.peak_cigarettes} cigarettes/day)</>
                        : <>PM2.5 increment not estimated{c.pm25_note ? `: ${c.pm25_note}` : ""}</>}
                    </div>
                  </div>
                  <Spark city={c} hour={hour} />
                </div>
              ))}
              {data.cities.length > tomorrowTop.length && <div className="foot">Showing top {tomorrowTop.length} of {data.cities.length}. Others rate lower.</div>}
            </Section>
            <Section title="Assumptions">
              <ul className="fc-assume">
                {data.assumptions.map((a) => <li key={a}>{a}</li>)}
              </ul>
            </Section>
            <ProvenanceBox p={data.provenance} />
          </>
        )}
      </aside>
      <div className="mapwrap">
        <div ref={container} className="map" />
        <div className="map-tools column fc-timebar">
          <div className="fc-timebar-row">
            <button onClick={() => setPlaying((p) => !p)} disabled={!data} aria-label={playing ? "Pause" : "Play"}>{playing ? "■ Pause" : "▶ Play"}</button>
            <b>{frameTime ? ist(frameTime) : "…"}</b>
            <span className="fc-meta">{data ? `+${hour} h` : ""}</span>
          </div>
          <input
            type="range" min={0} max={data ? data.puffs_by_hour.length - 1 : 0} step={1} value={hour}
            onChange={(e) => { setPlaying(false); setHour(Number(e.target.value)); }}
            disabled={!data} aria-label="Forecast hour"
          />
        </div>
        <Legend items={[
          { color: "#5b3a29", label: "smoke puffs (darker = more)", shape: "dot" },
          { color: RISK_COLOR.high, label: "high peak risk", shape: "dot" },
          { color: RISK_COLOR.moderate, label: "moderate", shape: "dot" },
          { color: RISK_COLOR.low, label: "low", shape: "dot" },
          { color: RISK_COLOR.unrated, label: "not rated", shape: "dot" },
        ]} />
      </div>
    </div>
  );
}
