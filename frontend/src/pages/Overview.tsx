import type { Tab } from "../App";

const LAYERS: { id: Tab; title: string; q: string; how: string; data: string; icon: string }[] = [
  {
    id: "air",
    title: "Air Trace",
    q: "Whose smoke is in my city's air today?",
    how: "27-member back-trajectory ensemble from the city, matched in space and time to VIIRS fire detections, then checked against 7 days of PM2.5.",
    data: "NASA FIRMS VIIRS 375 m · Open-Meteo winds · OpenAQ / CAMS PM2.5",
    icon: "M4 20c6-8 10 0 16-6M14 6l4 2-2 4",
  },
  {
    id: "land",
    title: "Land Watch",
    q: "Where is land being dug up or cleared illegally?",
    how: "Cloud-masked Sentinel-2 composites, change-vector analysis with spectral rules, and a lease-boundary check on every patch.",
    data: "Sentinel-2 L2A 10 m · lease GeoJSON upload",
    icon: "M3 20h18M6 20l4-8 3 4 2-3 4 7",
  },
  {
    id: "city",
    title: "City Lens",
    q: "Which neighbourhoods overheat, and how many trees would fix it?",
    how: "Landsat surface temperature, Getis-Ord Gi* hot spots, and a cooling model fitted on the city's own pixels drive a tree-planting simulator.",
    data: "Landsat 8/9 C2 L2 (thermal + NDVI)",
    icon: "M12 3v4M12 17v4M3 12h4M17 12h4M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z",
  },
];

export default function Overview({ go, mode }: { go: (t: Tab) => void; mode: string }) {
  return (
    <div className="overview">
      <section className="hero">
        <p className="eyebrow">Drishti · दृष्टि · “vision”</p>
        <h1>Satellite vision for India's air, land and cities.</h1>
        <p>
          Drishti links three questions that are usually answered by three different agencies: where pollution comes
          from, where land is being damaged, and where a city is overheating. All three run on free satellite data and
          give evidence an official can act on.
        </p>
        <div className="hero-cta">
          <button className="primary" onClick={() => go("air")}>Start with Air Trace →</button>
          <span className="muted small">Server mode: <b>{mode}</b>{mode !== "live" && " (demo scenario used where keys are missing)"}</span>
        </div>
      </section>
      <section className="cards">
        {LAYERS.map((l) => (
          <button key={l.id} className="card" onClick={() => go(l.id)}>
            <svg viewBox="0 0 24 24" width="34" height="34" aria-hidden>
              <path d={l.icon} stroke="#C2551E" strokeWidth="2" fill="none" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
            <h3>{l.title}</h3>
            <p className="q">{l.q}</p>
            <p>{l.how}</p>
            <p className="muted small">{l.data}</p>
          </button>
        ))}
      </section>
      <section className="flow">
        <h3>How the layers connect</h3>
        <ol>
          <li><b>Source:</b> a crop fire in Sangrur or a quarry in the Aravallis is detected from orbit.</li>
          <li><b>Spread:</b> winds carry its smoke and dust; trajectories show the path and the timing.</li>
          <li><b>Impact:</b> the city's PM2.5 and heat are mapped down to 500 m cells.</li>
          <li><b>Action:</b> a one-page evidence brief names the districts, sites and neighbourhoods to act on.</li>
        </ol>
      </section>
    </div>
  );
}
