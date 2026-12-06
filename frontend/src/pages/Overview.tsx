import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Tab } from "../App";
import { api } from "../api";
import type { PmMapResponse } from "../types";
import "../overview3d.css";
import Globe3D, { indexDistricts, pmColor, type District } from "../components/Globe3D";

const STAGES: { id: Tab | null; kicker: string; title: string; body: string; cta?: string; data?: string }[] = [
  {
    id: null, kicker: "Drishti · दृष्टि · “vision”", title: "Satellite vision for India's air, land and cities.",
    body: "Pollution is invisible from the ground. Move your cursor across India to see what the satellites see.",
  },
  {
    id: "air", kicker: "01 · Air Trace", title: "Whose smoke is in my city's air today?",
    body: "A 27-member back-trajectory ensemble from the city is matched in space and time to VIIRS fire detections, then checked against a week of PM2.5. Every fire cluster gets a share, health impact and tonnes emitted.",
    cta: "Open Air Trace", data: "NASA FIRMS · Open-Meteo · OpenAQ / CAMS",
  },
  {
    id: "forecast", kicker: "02 · Forecast", title: "Where will the smoke go next?",
    body: "A fire-cell puff model advects hourly emissions forward 48 hours and flags the cities that will cross their worst-of-week level.",
    cta: "Open Forecast", data: "FIRMS VIIRS · Open-Meteo forecast",
  },
  {
    id: "land", kicker: "03 · Land Watch", title: "Where is land being dug or cleared illegally?",
    body: "Cloud-masked Sentinel-2 composites, change-vector analysis and a lease-boundary check, with the royalty rupees lost to unpermitted mining.",
    cta: "Open Land Watch", data: "Sentinel-2 L2A · lease GeoJSON",
  },
  {
    id: "pm", kicker: "04 · Every district", title: "Every district, monitor or not.",
    body: "Each column is one district's estimated PM2.5. Hover to read it, click to fly in.",
    cta: "Open PM2.5 Map", data: "OpenAQ · CAMS · Open-Meteo · FIRMS",
  },
];

const TOOLS: { id: Tab | "brief"; title: string; q: string; icon: string }[] = [
  { id: "air", title: "Air Trace", q: "Whose smoke is in my air?", icon: "M4 20c6-8 10 0 16-6M14 6l4 2-2 4" },
  { id: "forecast", title: "Forecast", q: "Where does it go next?", icon: "M3 12h4l3-8 4 16 3-8h4" },
  { id: "land", title: "Land Watch", q: "Who is digging illegally?", icon: "M3 20h18M6 20l4-8 3 4 2-3 4 7" },
  { id: "city", title: "City Lens", q: "Which wards overheat?", icon: "M12 3v4M12 17v4M3 12h4M17 12h4M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z" },
  { id: "pm", title: "PM2.5 Map", q: "Every district, every day", icon: "M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z" },
  { id: "brief", title: "Evidence brief", q: "One page an official can act on", icon: "M6 3h9l3 3v15H6zM9 10h6M9 14h6M9 18h3" },
];

const PIPE = [
  { t: "Detect", d: "Fires, dug-up land and hot roofs are picked up from orbit, every day, at 10 to 375 m.", src: "VIIRS · Sentinel-2 · Landsat" },
  { t: "Trace", d: "Winds are run backwards from the city to find which fires its air passed over, and when.", src: "27-member trajectory ensemble" },
  { t: "Quantify", d: "Each source gets a share, tonnes emitted, health equivalents and an uncertainty range.", src: "FRP emissions · PM2.5 model" },
  { t: "Act", d: "A one-page evidence brief names the districts, sites and wards an official can act on.", src: "Evidence brief (HTML / PDF)" },
];
const SOURCES = [
  { n: "NASA FIRMS", w: "active fires" }, { n: "Sentinel-2", w: "land change, 10 m" }, { n: "Landsat 8/9", w: "surface heat" },
  { n: "Open-Meteo", w: "winds & forecast" }, { n: "CAMS", w: "modelled PM2.5" }, { n: "OpenAQ", w: "ground monitors" },
  { n: "WorldPop", w: "population" }, { n: "datameet", w: "district boundaries" },
];

const rgb = (v: number) => { const [r, g, b] = pmColor(v); return `rgb(${r | 0},${g | 0},${b | 0})`; };

function Words({ text, as: As = "h2" }: { text: string; as?: "h1" | "h2" }) {
  return <As className="words">{text.split(" ").map((w, i) => <span key={i} className="w" style={{ ["--i" as string]: i }}>{w}&nbsp;</span>)}</As>;
}

function CountUp({ value, decimals = 0, ms = 1400 }: { value: number; decimals?: number; ms?: number }) {
  const [v, setV] = useState(0);
  useEffect(() => {
    let raf = 0; const t0 = performance.now();
    const step = () => { const p = Math.min((performance.now() - t0) / ms, 1); setV(value * (1 - Math.pow(1 - p, 3))); if (p < 1) raf = requestAnimationFrame(step); };
    step(); return () => cancelAnimationFrame(raf);
  }, [value, ms]);
  return <>{v.toFixed(decimals)}</>;
}

/** Buttons lean toward the cursor. */
function magnet(e: React.PointerEvent<HTMLElement>) {
  const el = e.currentTarget, r = el.getBoundingClientRect();
  el.style.transform = `translate(${(e.clientX - r.left - r.width / 2) * 0.25}px, ${(e.clientY - r.top - r.height / 2) * 0.35}px)`;
}
const unmagnet = (e: React.PointerEvent<HTMLElement>) => { e.currentTarget.style.transform = ""; };

export default function Overview({ go, mode, briefHref }: { go: (t: Tab) => void; mode: string; briefHref?: string }) {
  const progress = useRef(0), focus = useRef<District | null>(null), hud = useRef<HTMLDivElement | null>(null);
  const stagesRef = useRef<HTMLDivElement>(null), carRef = useRef<HTMLDivElement>(null);
  const [data, setData] = useState<PmMapResponse | null>(null);
  const items = useMemo(() => indexDistricts(data?.districts ?? null), [data]);
  const [active, setActive] = useState(0);
  const [hover, setHover] = useState<{ d: District; x: number; y: number } | null>(null);
  const [sel, setSel] = useState<{ d: District; x: number; y: number } | null>(null);
  const [flipped, setFlipped] = useState(false);
  const [ready, setReady] = useState(false), [introGone, setIntroGone] = useState(false), [pct, setPct] = useState(0);
  const [query, setQuery] = useState("");
  const [carAngle, setCarAngle] = useState(0);
  const [atEnd, setAtEnd] = useState(false);
  const drag = useRef<{ x: number; a: number } | null>(null), carDrag = useRef(0);

  useEffect(() => { api.pmMap().then(setData).catch(() => setData(null)); }, []);

  // reveal-on-scroll for the closing sections
  useEffect(() => {
    const io = new IntersectionObserver((es) => es.forEach((e) => e.isIntersecting && e.target.classList.add("in")), { threshold: 0.2 });
    document.querySelectorAll("[data-reveal]").forEach((el) => io.observe(el));
    return () => io.disconnect();
  }, [data]);

  // loader: counts while the scene and data warm up, then lifts away
  useEffect(() => {
    let raf = 0; const t0 = performance.now();
    const step = () => { const p = Math.min((performance.now() - t0) / 1500, 1); setPct(Math.round(p * 100)); if (p < 1) raf = requestAnimationFrame(step); };
    step(); return () => cancelAnimationFrame(raf);
  }, []);
  useEffect(() => { if (ready && pct >= 100) { const t = setTimeout(() => setIntroGone(true), 250); return () => clearTimeout(t); } }, [ready, pct]);

  useEffect(() => {
    const on = () => {
      const st = stagesRef.current, car = carRef.current;
      if (st) {
        const max = st.offsetHeight - innerHeight;
        progress.current = max > 0 ? Math.min(Math.max(scrollY / max, 0), 1) : 0;
        setActive(Math.min(STAGES.length - 1, Math.round(progress.current * (STAGES.length - 1))));
      }
      if (car) {
        const top = car.offsetTop, span = car.offsetHeight - innerHeight;
        const p = Math.min(Math.max((scrollY - top) / span, 0), 1);
        setCarAngle(-p * 300 + carDrag.current);
        setAtEnd(scrollY > top + car.offsetHeight - innerHeight * 0.6);
      }
    };
    on(); addEventListener("scroll", on, { passive: true }); addEventListener("resize", on);
    return () => { removeEventListener("scroll", on); removeEventListener("resize", on); };
  }, []);

  const choose = useCallback((d: District | null, x = innerWidth / 2, y = innerHeight / 2) => {
    focus.current = d; setFlipped(false);
    setSel(d ? { d, x, y } : null);
  }, []);
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") choose(null); };
    addEventListener("keydown", k); return () => removeEventListener("keydown", k);
  }, [choose]);

  const onHover = useCallback((d: District | null, x: number, y: number) => setHover(d ? { d, x, y } : null), []);
  const onSelect = useCallback((d: District | null, x: number, y: number) => choose(d, x, y), [choose]);
  const onReady = useCallback(() => setReady(true), []);

  const matches = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (q.length < 2) return [];
    return items.filter((d) => d.name?.toLowerCase().includes(q) || d.state?.toLowerCase().includes(q)).slice(0, 6);
  }, [query, items]);

  const s = data?.summary, demo = data?.provenance?.mode !== "live";
  const worst = useMemo(() => (s?.worst ?? []).slice(0, 5).map((w) => ({ w, d: items.find((d) => d.name === w.name && d.state === w.state) ?? null })), [s, items]);

  return (
    <div className={`ov3d${atEnd ? " end" : ""}`}>
      <div className="globe-fixed">
        <Globe3D districts={items} progress={progress} focus={focus} hud={hud} onHover={onHover} onSelect={onSelect} onReady={onReady} />
        <div className="vignette" />
        <div className="scanline" />
      </div>

      {!introGone && (
        <div className={`loader ${ready && pct >= 100 ? "out" : ""}`}>
          <div className="loader-word">{"DRISHTI".split("").map((c, i) => <span key={i} style={{ ["--i" as string]: i }}>{c}</span>)}</div>
          <div className="loader-bar"><i style={{ width: `${pct}%` }} /></div>
          <div className="loader-pct">{pct.toString().padStart(3, "0")} · acquiring orbit</div>
        </div>
      )}

      <div className="hud-tl"><span className="rec" /> SAT-VIEW · {mode.toUpperCase()}{data && ` · ${data.date}`}</div>
      <div className="hud-bl" ref={hud} />
      <div className="hud-hint">Drag to spin · Hover a district · Click to fly in</div>

      <div ref={stagesRef}>
        {STAGES.map((st, i) => (
          <section key={i} className={`stage ${i % 2 ? "right" : "left"} ${active === i ? "on" : ""}`}>
            <div className="glass">
              <p className="eyebrow">{st.kicker}</p>
              <Words text={st.title} as={i === 0 ? "h1" : "h2"} />
              <p>{st.body}</p>
              {i === 0 && s && (
                <div className="ov-stats">
                  <div><b><CountUp value={s.n_districts} /></b><span>districts mapped</span></div>
                  <div><b><CountUp value={s.pct_without_monitor} decimals={0} />%</b><span>have no monitor</span></div>
                  <div><b><CountUp value={s.mean_pm25} decimals={1} /></b><span>mean PM2.5 µg/m³</span></div>
                </div>
              )}
              {i === 0 && (
                <div className="search">
                  <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Find your district…" aria-label="Find your district" />
                  {matches.length > 0 && (
                    <ul>{matches.map((d) => (
                      <li key={d.id}><button onClick={() => { choose(d); setQuery(""); }}>
                        <i style={{ background: rgb(d.pm25) }} />{d.name}<small>{d.state}</small><em>{d.pm25}</em>
                      </button></li>
                    ))}</ul>
                  )}
                </div>
              )}
              {i === STAGES.length - 1 && worst.length > 0 && (
                <ol className="worst">{worst.map(({ w, d }, k) => (
                  <li key={k}><button disabled={!d} onClick={() => d && choose(d)}>
                    <span>{k + 1}</span>{w.name}<small>{w.state}</small><em style={{ color: rgb(w.pm25) }}>{w.pm25}</em>
                  </button></li>
                ))}</ol>
              )}
              {i === STAGES.length - 1 && (
                <div className="ov-legend"><span>Good</span><i /><span>Severe</span></div>
              )}
              {st.data && <p className="src">{st.data}</p>}
              <div className="stage-cta">
                {st.cta && st.id && <button className="primary" onPointerMove={magnet} onPointerLeave={unmagnet} onClick={() => go(st.id!)}>{st.cta} →</button>}
                {i === 0 && <button className="primary" onPointerMove={magnet} onPointerLeave={unmagnet} onClick={() => go("air")}>Start with Air Trace →</button>}
                {i === 0 && <span className="scrollhint">Scroll to fly ↓</span>}
              </div>
              {i === 0 && demo && data && <p className="src">Demo scenario · synthetic numbers until live keys are set</p>}
            </div>
          </section>
        ))}
      </div>

      <section className="carousel" ref={carRef}>
        <div className="car-sticky">
          <p className="eyebrow">The toolkit</p>
          <Words text="Six instruments, one orbit." />
          <div className="car-stage"
            onPointerDown={(e) => { drag.current = { x: e.clientX, a: carDrag.current }; (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId); }}
            onPointerMove={(e) => { if (drag.current) { carDrag.current = drag.current.a + (e.clientX - drag.current.x) * 0.4; dispatchEvent(new Event("scroll")); } }}
            onPointerUp={() => { drag.current = null; }}>
            <div className="cylinder" style={{ transform: `translateZ(-380px) rotateX(-8deg) rotateY(${carAngle}deg)` }}>
              {TOOLS.map((t, i) => (
                <button key={i} className="tool" style={{ transform: `rotateY(${i * 60}deg) translateZ(380px)` }} onClick={() => (t.id === "brief" ? briefHref && window.open(briefHref, "_blank", "noopener") : go(t.id))}>
                  <svg viewBox="0 0 24 24" width="40" height="40" aria-hidden><path d={t.icon} stroke="#ff9a4d" strokeWidth="1.8" fill="none" strokeLinecap="round" strokeLinejoin="round" /></svg>
                  <h3>{t.title}</h3>
                  <p>{t.q}</p>
                  <span>Open →</span>
                </button>
              ))}
            </div>
          </div>
          <p className="src">Scroll or drag to turn · click a card to open it</p>
        </div>
      </section>

      <div className="ov-end">
        <section className="how" data-reveal>
          <p className="eyebrow">How it works</p>
          <Words text="From orbit to an order on a desk." />
          <ol className="pipeline">
            {PIPE.map((p, i) => (
              <li key={p.t} style={{ ["--i" as string]: i }}>
                <span className="pipe-n">{String(i + 1).padStart(2, "0")}</span>
                <h3>{p.t}</h3>
                <p>{p.d}</p>
                <small>{p.src}</small>
              </li>
            ))}
          </ol>
        </section>

        {data?.model_card && (
          <section className="trust" data-reveal>
            <div>
              <p className="eyebrow">Honest by design</p>
              <Words text="Every number says where it came from." />
              <p className="trust-lede">Each response carries a provenance block, every estimate has an uncertainty range, and the PM2.5 model is scored with spatial cross-validation against the CAMS baseline it has to beat.</p>
              <p className={`trust-flag ${data.model_card.data_kind === "demo" ? "demo" : ""}`}>{data.model_card.label}</p>
            </div>
            <div className="trust-grid">
              <div className="tcell big-cell"><b>{data.model_card.validation.model.r2.toFixed(2)}</b><span>model R² · {data.model_card.validation.design.split(",")[0]}</span></div>
              <div className="tcell"><b>{data.model_card.validation.cams_raw.r2.toFixed(2)}</b><span>raw CAMS R²</span></div>
              <div className="tcell"><b>{data.model_card.validation.model.rmse.toFixed(1)}</b><span>RMSE µg/m³</span></div>
              <div className="tcell"><b>{Math.round(data.model_card.validation.interval_80_coverage * 100)}%</b><span>of truths inside the 80% band</span></div>
            </div>
          </section>
        )}

        <section className="sources" data-reveal>
          <p className="eyebrow">Built on open data</p>
          <div className="src-chips">
            {SOURCES.map((x) => <span key={x.n}><b>{x.n}</b>{x.w}</span>)}
          </div>
        </section>

        <section className="finale" data-reveal>
          <Words text="Point it at your city." />
          <p>Trace today's smoke, forecast tomorrow's, and hand an official a one-page brief.</p>
          <div className="finale-cta">
            <button className="primary" onPointerMove={magnet} onPointerLeave={unmagnet} onClick={() => go("air")}>Trace my city's air →</button>
            {briefHref && <a className="ghost-btn" href={briefHref} target="_blank" rel="noreferrer">Open an evidence brief ↗</a>}
          </div>
        </section>

        <footer className="site-foot">
          <div className="foot-brand">
            <b>Drishti <span>दृष्टि</span></b>
            <p>Satellite and AI environmental forensics for India's air, land and cities.</p>
          </div>
          <div className="foot-col">
            <h4>Instruments</h4>
            {TOOLS.filter((t) => t.id !== "brief").map((t) => <button key={t.title} onClick={() => go(t.id as Tab)}>{t.title}</button>)}
          </div>
          <div className="foot-col">
            <h4>Data</h4>
            <span>NASA FIRMS · VIIRS</span><span>Copernicus Sentinel-2</span><span>USGS Landsat 8/9</span><span>Open-Meteo · CAMS</span><span>OpenAQ</span>
          </div>
          <div className="foot-col">
            <h4>Project</h4>
            <span>Server mode: {mode}</span><span>Open source · MIT licence</span><span>Not an official advisory</span>
          </div>
          <div className="foot-base">
            <span>© {new Date().getFullYear()} Drishti</span>
            <span>Estimates, not official measurements. Use CPCB / IMD / SAFAR advisories for decisions.</span>
          </div>
        </footer>
      </div>

      {hover && !sel && (
        <div className="tip" style={{ left: hover.x + 16, top: hover.y + 16 }}>
          <b>{hover.d.name}</b><small>{hover.d.state}</small>
          <div className="tip-v"><i style={{ background: rgb(hover.d.pm25) }} />{hover.d.pm25} µg/m³ · {hover.d.naqi_category}</div>
        </div>
      )}

      {sel && (
        <div className="dcard-wrap" key={sel.d.id} style={{ ["--ox" as string]: `${sel.x}px`, ["--oy" as string]: `${sel.y}px` }}>
          <div className={`dcard ${flipped ? "flip" : ""}`}>
            <div className="face front">
              <button className="x" onClick={() => choose(null)} aria-label="Close">×</button>
              <p className="eyebrow">{sel.d.state}</p>
              <h3>{sel.d.name}</h3>
              <div className="big" style={{ color: rgb(sel.d.pm25) }}><CountUp value={sel.d.pm25} decimals={1} ms={900} /><small>µg/m³ PM2.5</small></div>
              <p className="range">80% range {sel.d.p10}–{sel.d.p90} · NAQI <b>{sel.d.naqi_category}</b></p>
              <div className="meter"><i style={{ width: `${Math.min(sel.d.pm25 / 250, 1) * 100}%`, background: rgb(sel.d.pm25) }} /></div>
              <div className="row">
                <button className="ghost-btn" onClick={() => setFlipped(true)}>Health impact ↻</button>
                <button className="primary" onClick={() => go("pm")}>Open PM2.5 Map →</button>
              </div>
              <p className="src">{demo ? "Model estimate · DEMO data" : "Model estimate · live inputs"}</p>
            </div>
            <div className="face back">
              <button className="x" onClick={() => choose(null)} aria-label="Close">×</button>
              <p className="eyebrow">What this air means</p>
              <div className="hstats">
                <div><b>{sel.d.cigarettes_per_day}</b><span>cigarettes a day, equivalent</span></div>
                <div><b>{sel.d.who_multiple}×</b><span>the WHO daily guideline</span></div>
                <div><b>{sel.d.has_monitor ? sel.d.n_monitors : "0"}</b><span>{sel.d.has_monitor ? "monitors in district" : "monitors in district"}</span></div>
              </div>
              {!sel.d.has_monitor && sel.d.nearest_monitor_km != null && (
                <p className="range">Nearest monitor {sel.d.nearest_monitor_km} km away ({sel.d.nearest_monitor}).</p>
              )}
              <div className="row">
                <button className="ghost-btn" onClick={() => setFlipped(false)}>↺ Back</button>
                <button className="primary" onClick={() => go("air")}>Trace the smoke →</button>
              </div>
            </div>
          </div>
        </div>
      )}

      <div className="dots" aria-hidden>{STAGES.map((_, i) => <i key={i} className={active === i ? "on" : ""} />)}</div>
    </div>
  );
}
