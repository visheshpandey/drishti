import type { ReactNode } from "react";
import type { Provenance } from "../types";
import { healthText } from "./HealthBadge";

export function Stat({ label, value, sub, accent }: { label: string; value: ReactNode; sub?: ReactNode; accent?: boolean }) {
  return (
    <div className={`stat${accent ? " stat-accent" : ""}`}>
      <div className="stat-value">{value}</div>
      <div className="stat-label">{label}</div>
      {sub && <div className="stat-sub">{sub}</div>}
    </div>
  );
}

export function Section({ title, children, right }: { title: string; children: ReactNode; right?: ReactNode }) {
  return (
    <section className="section">
      <div className="section-head">
        <h3>{title}</h3>
        {right}
      </div>
      {children}
    </section>
  );
}

export function BarList({ items, unit = "%", max }: { items: { label: string; value: number; hint?: string }[]; unit?: string; max?: number }) {
  const m = max ?? Math.max(1, ...items.map((i) => i.value));
  return (
    <div className="barlist">
      {items.map((it) => (
        <div className="bar-row" key={it.label} title={it.hint}>
          <div className="bar-label">{it.label}</div>
          <div className="bar-track">
            <div className="bar-fill" style={{ width: `${(100 * it.value) / m}%` }} />
          </div>
          <div className="bar-val">
            {it.value}
            {unit}
          </div>
        </div>
      ))}
    </div>
  );
}

/** PM2.5 bars with the fire-influence index as a line: shows whether smoke tracks pollution. */
export function PmFiiChart({ days, pm, fii }: { days: string[]; pm: (number | null)[]; fii: number[] }) {
  const W = 340, H = 140, P = 24;
  const pmMax = Math.max(1, ...pm.map((v) => v ?? 0));
  const fMax = Math.max(1e-6, ...fii);
  const bw = (W - 2 * P) / days.length;
  const pts = fii.map((v, i) => `${P + bw * (i + 0.5)},${H - P - ((H - 2 * P) * v) / fMax}`).join(" ");
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="chart" role="img" aria-label="Daily PM2.5 and fire influence">
      {pm.map((v, i) => {
        const h = ((H - 2 * P) * (v ?? 0)) / pmMax;
        return <rect key={i} x={P + bw * i + 3} y={H - P - h} width={bw - 6} height={h} rx={3} className="chart-bar"><title>{`${days[i]}: ${v == null ? "no data" : Math.round(v) + " µg/m³ " + healthText(v)}`}</title></rect>;
      })}
      <polyline points={pts} className="chart-line" />
      {fii.map((v, i) => (
        <circle key={i} cx={P + bw * (i + 0.5)} cy={H - P - ((H - 2 * P) * v) / fMax} r={3} className="chart-dot" />
      ))}
      {days.map((d, i) => (
        <text key={d} x={P + bw * (i + 0.5)} y={H - 6} className="chart-tick" textAnchor="middle">
          {d.slice(5)}
        </text>
      ))}
      <text x={P} y={12} className="chart-legend">■ PM2.5 (µg/m³, max {Math.round(pmMax)})</text>
      <text x={W - P} y={12} className="chart-legend chart-legend-line" textAnchor="end">● fire influence</text>
    </svg>
  );
}

export function ProvenanceBox({ p }: { p?: Provenance }) {
  if (!p) return null;
  return (
    <details className={`prov prov-${p.mode}`} open={p.mode !== "live"}>
      <summary>
        Data: <b>{p.mode.toUpperCase()}</b> · {new Date(p.generated_at).toLocaleString()}
      </summary>
      <ul>
        {p.sources.map((s) => (
          <li key={s.name}>
            <span className={`dot dot-${s.mode}`} /> {s.name} <small>({s.mode}{s.detail ? `, ${s.detail}` : ""})</small>
          </li>
        ))}
      </ul>
      {p.notes.map((n) => (
        <p key={n} className="prov-note">{n}</p>
      ))}
    </details>
  );
}

export function Legend({ items }: { items: { color: string; label: string; shape?: "dot" | "line" | "box" }[] }) {
  return (
    <div className="legend">
      {items.map((i) => (
        <span key={i.label}>
          <i className={`lg-${i.shape ?? "box"}`} style={{ background: i.color }} />
          {i.label}
        </span>
      ))}
    </div>
  );
}

export function ErrorBox({ error }: { error: string | null }) {
  return error ? <div className="error">⚠ {error}</div> : null;
}

export function Spinner({ label }: { label: string }) {
  return (
    <div className="spinner">
      <span className="spin" /> {label}
    </div>
  );
}
