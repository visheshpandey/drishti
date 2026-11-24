// Plain-language PM2.5 health context. Mirrors backend/app/health.py.
// Cigarette equivalence: Berkeley Earth rule of thumb (22 ug/m3 for a day ~ 1 cigarette); approximate.
// Categories: CPCB NAQI PM2.5 24-h breakpoints. WHO 2021 24-h guideline: 15 ug/m3.
const NAQI: [number, string][] = [[30, "Good"], [60, "Satisfactory"], [90, "Moderate"], [120, "Poor"], [250, "Very Poor"]];

export function healthOf(pm25: number) {
  return {
    cigarettes: pm25 / 22,
    category: NAQI.find(([u]) => pm25 <= u)?.[1] ?? "Severe",
    who: pm25 / 15,
  };
}

export function healthText(pm25: number | null | undefined): string {
  if (pm25 == null || !Number.isFinite(pm25)) return "";
  const h = healthOf(pm25);
  return `≈ ${h.cigarettes.toFixed(1)} cigarettes/day · ${h.category} · ${h.who.toFixed(1)}x WHO`;
}

export function HealthBadge({ pm25, cigarettesOnly }: { pm25: number | null | undefined; cigarettesOnly?: boolean }) {
  if (pm25 == null || !Number.isFinite(pm25)) return null;
  const h = healthOf(pm25);
  const sev = pm25 > 120 ? "sev" : pm25 > 60 ? "mod" : "ok";
  return (
    <span className={`health-badge health-${sev}`} title="Approximate, Berkeley Earth cigarette equivalence; CPCB NAQI; WHO 2021 guideline">
      {cigarettesOnly ? `≈ ${h.cigarettes.toFixed(1)} cigarettes/day` : healthText(pm25)}
    </span>
  );
}
