import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import type { Meta } from "./types";
import AirTrace from "./pages/AirTrace";
import Forecast from "./pages/Forecast";
import LandWatch from "./pages/LandWatch";
import CityLens from "./pages/CityLens";
import PmMap from "./pages/PmMap";
import Overview from "./pages/Overview";
import { ErrorBox, Spinner } from "./components/ui";
import AskDrishti from "./components/AskDrishti";

export type Tab = "overview" | "air" | "forecast" | "land" | "city" | "pm";
const TABS: { id: Tab; label: string; num?: string }[] = [
  { id: "overview", label: "Overview" },
  { id: "air", label: "Air Trace", num: "01" },
  { id: "forecast", label: "Forecast", num: "02" },
  { id: "land", label: "Land Watch", num: "03" },
  { id: "city", label: "City Lens", num: "04" },
  { id: "pm", label: "PM2.5 Map", num: "05" },
];

function tabFromHash(): Tab {
  const h = window.location.hash.replace("#", "") as Tab;
  return TABS.some((t) => t.id === h) ? h : "overview";
}

export default function App() {
  const [tab, setTab] = useState<Tab>(tabFromHash());
  const [meta, setMeta] = useState<Meta | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [mode, setMode] = useState<string>("");

  useEffect(() => {
    api.meta().then(setMeta).catch((e) => setError(`Cannot reach the Drishti API (${e.message}). Is the backend running on :8000?`));
    const onHash = () => setTab(tabFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const go = useCallback((t: Tab) => {
    window.location.hash = t;
    setTab(t);
  }, []);
  // every page starts at the top, and the data badge belongs to the page that set it
  useEffect(() => { window.scrollTo({ top: 0 }); setMode(""); }, [tab]);
  const cur = TABS.find((t) => t.id === tab);
  const onProvenance = useCallback((m: string) => setMode(m), []);

  return (
    <div className={`app${tab === "overview" ? " app-dark" : ""}`}>
      <header className="topbar">
        <a className="brand" href="#overview" onClick={() => go("overview")}>
          <svg viewBox="0 0 32 32" width="26" height="26" aria-hidden>
            <circle cx="16" cy="16" r="14" />
            <path d="M6 18c5-6 9 2 14-4 2-2 4-2 6-1" strokeWidth="3" fill="none" strokeLinecap="round" />
          </svg>
          Drishti <small>दृष्टि</small>
        </a>
        <nav>
          {TABS.map((t) => (
            <button key={t.id} className={tab === t.id ? "on" : ""} aria-current={tab === t.id ? "page" : undefined} onClick={() => go(t.id)}>{t.num && <span className="num">{t.num}</span>}{t.label}</button>
          ))}
        </nav>
        <div className="topbar-right">
          {mode && <span className={`badge badge-${mode}`} title="Where the numbers on screen come from">{mode === "live" ? "LIVE DATA" : mode === "mixed" ? "PARTLY DEMO" : "DEMO DATA"}</span>}
          {meta && <a className="ghost" href={api.briefUrl("delhi", meta.aois[0]?.id ?? "")} target="_blank" rel="noreferrer">Evidence brief ↗</a>}
        </div>
      </header>
      <main>
        <ErrorBox error={error} />
        {!meta && !error && <div className="boot"><Spinner label="Connecting to the Drishti API…" /></div>}
        {meta && tab === "overview" && <Overview go={go} mode={meta.mode} briefHref={api.briefUrl("delhi", meta.aois[0]?.id ?? "")} />}
        {meta && tab !== "overview" && (
          <div className="page" key={tab} style={{ ["--k" as string]: `"${cur?.num ?? ""} · Instrument"` }}>
            {tab === "air" && <AirTrace meta={meta} onProvenance={onProvenance} />}
            {tab === "forecast" && <Forecast meta={meta} onProvenance={onProvenance} />}
            {tab === "land" && <LandWatch meta={meta} onProvenance={onProvenance} />}
            {tab === "city" && <CityLens meta={meta} onProvenance={onProvenance} />}
            {tab === "pm" && <PmMap meta={meta} onProvenance={onProvenance} />}
          </div>
        )}
      </main>
      <AskDrishti go={go as (t: never) => void} />
    </div>
  );
}
