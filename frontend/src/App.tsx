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

export type Tab = "overview" | "air" | "forecast" | "land" | "city" | "pm";
const TABS: { id: Tab; label: string }[] = [
  { id: "overview", label: "Overview" },
  { id: "air", label: "Air Trace" },
  { id: "forecast", label: "Forecast" },
  { id: "land", label: "Land Watch" },
  { id: "city", label: "City Lens" },
  { id: "pm", label: "PM2.5 Map" },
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
  const onProvenance = useCallback((m: string) => setMode(m), []);

  return (
    <div className="app">
      <header className="topbar">
        <a className="brand" href="#overview" onClick={() => go("overview")}>
          <svg viewBox="0 0 32 32" width="26" height="26" aria-hidden>
            <circle cx="16" cy="16" r="14" fill="#1F4D3A" />
            <path d="M6 18c5-6 9 2 14-4 2-2 4-2 6-1" stroke="#C2551E" strokeWidth="3" fill="none" strokeLinecap="round" />
          </svg>
          Drishti
        </a>
        <nav>
          {TABS.map((t) => (
            <button key={t.id} className={tab === t.id ? "on" : ""} onClick={() => go(t.id)}>{t.label}</button>
          ))}
        </nav>
        <div className="topbar-right">
          {mode && <span className={`badge badge-${mode}`} title="Where the numbers on screen come from">{mode === "live" ? "LIVE DATA" : mode === "mixed" ? "PARTLY DEMO" : "DEMO DATA"}</span>}
          {meta && <a className="ghost" href={api.briefUrl("delhi", meta.aois[0]?.id ?? "")} target="_blank" rel="noreferrer">Evidence brief ↗</a>}
        </div>
      </header>
      <main>
        <ErrorBox error={error} />
        {!meta && !error && <Spinner label="Connecting…" />}
        {meta && tab === "overview" && <Overview go={go} mode={meta.mode} />}
        {meta && tab === "air" && <AirTrace meta={meta} onProvenance={onProvenance} />}
        {meta && tab === "forecast" && <Forecast meta={meta} onProvenance={onProvenance} />}
        {meta && tab === "land" && <LandWatch meta={meta} onProvenance={onProvenance} />}
        {meta && tab === "city" && <CityLens meta={meta} onProvenance={onProvenance} />}
        {meta && tab === "pm" && <PmMap meta={meta} onProvenance={onProvenance} />}
      </main>
    </div>
  );
}
