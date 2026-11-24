"""One-page evidence brief that links all three layers, for officials who will not open a dashboard."""
from __future__ import annotations

import html
from datetime import datetime, timezone

from .models import AirTraceRequest, CityLensRequest, CitySimRequest, LandWatchRequest
from .services import air_service, city_service, land_service


def _e(x) -> str:
    return html.escape(str(x))


def build_brief(city: str, aoi: str) -> str:
    air = air_service.run(AirTraceRequest(city=city, members=27))
    land = land_service.run(LandWatchRequest(aoi=aoi))
    heat = city_service.run(CityLensRequest(city=city))
    sim = city_service.simulate(CitySimRequest(city=city, canopy_add_pct=10, target="hottest", top_n=25))["result"]

    modes = {air["provenance"].mode, land["provenance"].mode, heat["provenance"].mode}
    demo_banner = "" if modes == {"live"} else (
        '<div class="warn">Contains demo (synthetic) data. Do not use for enforcement. '
        'Configure API keys for live data.</div>')
    rows = "".join(
        f"<tr><td>{_e(c['label'])}</td><td>{c['fire_count']}</td><td>{c['total_frp_mw']}</td>"
        f"<td>{c['share_pct']}%</td><td>{c['mean_transport_h']} h</td></tr>" for c in air["clusters"][:6])
    alerts = "".join(
        f"<tr><td>{_e(a['id'])}</td><td>{_e(a['kind'].replace('_', ' '))}</td><td>{a['area_ha']}</td>"
        f"<td>{a['lat']:.4f}, {a['lon']:.4f}</td><td>{_e(a['priority'])}</td>"
        f"<td>{'-' if a['inside_lease'] is None else ('yes' if a['inside_lease'] else 'NO')}</td></tr>"
        for a in land["alerts"][:8])
    share = air["summary"]["fire_share"]
    share_txt = (f"{share['today_share_pct']}% (~{share['today_fire_ugm3']} &micro;g/m&sup3;, R&sup2; {share['r2']}, "
                 f"{share['n_days']} days)" if share.get("reliable") else "not reliable enough to state")
    now = datetime.now(timezone.utc).strftime("%d %b %Y %H:%M UTC")
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Drishti brief - {_e(air['city']['name'])}</title>
<style>
body{{font:14px/1.45 system-ui,sans-serif;color:#1c2b24;max-width:860px;margin:24px auto;padding:0 20px}}
h1{{color:#1F4D3A;margin:0}} h2{{color:#1F4D3A;border-bottom:2px solid #E4EEE2;padding-bottom:4px;margin-top:28px}}
table{{border-collapse:collapse;width:100%}} td,th{{border-bottom:1px solid #e5e7eb;padding:6px;text-align:left}}
th{{background:#E4EEE2}} .warn{{background:#fff4e5;border:1px solid #C2551E;color:#8a3a12;padding:8px 12px;margin:12px 0}}
.k{{display:inline-block;margin-right:24px}} .k b{{display:block;font-size:22px;color:#C2551E}}
small{{color:#5b6b63}} @media print{{.noprint{{display:none}}}}
</style></head><body>
<h1>Drishti evidence brief: {_e(air['city']['name'])}</h1><small>Generated {now}</small>
{demo_banner}
<h2>1. Air Trace: where today's smoke came from</h2>
<div class="k"><b>{air['summary']['fires_on_path']}</b>fires on the air path</div>
<div class="k"><b>{_e(air['summary']['top_source'] or '-')}</b>largest upwind source</div>
<div class="k"><b>{share_txt}</b>fire-linked PM2.5 today</div>
<p>{_e(air['summary']['interpretation'])}</p>
<table><tr><th>Source area</th><th>Fires</th><th>FRP (MW)</th><th>Share of fire influence</th><th>Transport time</th></tr>{rows}</table>
<h2>2. Land Watch: {_e(land['aoi']['name'])}</h2>
<p>Compared {land['before']} with {land['after']}. {land['summary']['alerts']} change patches,
{land['summary']['high_priority']} high priority.</p>
<table><tr><th>ID</th><th>Type</th><th>Area (ha)</th><th>Location</th><th>Priority</th><th>Inside lease</th></tr>{alerts}</table>
<h2>3. City Lens: heat and trees</h2>
<p>Mean land surface temperature {heat['summary']['lst_mean_c']} &deg;C; {heat['summary']['hotspot_cells']} statistically
significant hot-spot cells (Getis-Ord Gi*, 95%). Hot spots average {heat['summary']['hotspot_mean_canopy_pct']}% canopy vs
{heat['summary']['city_mean_canopy_pct']}% city-wide. Local cooling: {heat['model']['cooling_c_per_10pct_canopy']} &deg;C LST per
+10 percentage points of canopy (R&sup2; {heat['model']['r2']}).</p>
<p><b>Scenario:</b> +10 pp canopy in the 25 hottest cells &rarr; {sim['canopy_added_ha']} ha of canopy
(~{sim['trees_needed_est']:,} trees), {sim['mean_lst_cooling_treated_c']} &deg;C cooler surfaces
(~{sim['approx_air_cooling_treated_c']} &deg;C air) in those cells.</p>
<h2>Data and limits</h2>
<small>Fires: NASA FIRMS VIIRS 375 m. Winds: Open-Meteo. PM2.5: OpenAQ / CAMS. Imagery: Sentinel-2 L2A, Landsat 8/9 C2 L2
via Microsoft Planetary Computer. Trajectories are a 2-D kinematic ensemble, not a full dispersion model; change
alerts are leads for field verification, not proof of illegality. Methods: docs/METHODOLOGY.md.</small>
<p class="noprint"><button onclick="print()">Save as PDF</button></p>
</body></html>"""
