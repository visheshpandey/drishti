"""Complaint-ready evidence packs (PDF via WeasyPrint, HTML fallback) for Land Watch alerts and Air Trace.

Design rules
- The evidence *data* is a plain dict; its SHA-256 (canonical JSON) is printed in the footer of every page.
  The hash excludes the generation time and the case-id date so identical inputs give an identical hash.
- If WeasyPrint (or its native Pango/HarfBuzz libraries) is unavailable the caller gets the same document as
  HTML with a visible note. Nothing here raises to the HTTP layer for a missing PDF engine.
- Letters are neutral and factual: they cite coordinates, dates and areas, and ask for verification. They never
  name or accuse individuals. Satellite change alerts are leads for field verification, not proof.
"""
from __future__ import annotations

import base64
import hashlib
import html
import io
import json
import logging
import os
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

from fastapi import HTTPException

from .models import AirTraceRequest, LandWatchRequest, WhatIfRequest
from .regions import AOIS, CITIES, nearest_district
from .services import air_service, land_service

log = logging.getLogger("drishti.evidence")

VERSION = "1.0.0"
IST = timezone(timedelta(hours=5, minutes=30))
FONT_DIR = Path(__file__).resolve().parent / "assets" / "fonts"
PUBLIC_APP_URL = os.getenv("PUBLIC_APP_URL", "http://localhost:5173").rstrip("/")

_TTL_S = 600
_CACHE: dict[tuple, tuple[float, tuple[bytes, str, str | None]]] = {}
_LOCK = threading.Lock()


def _e(x) -> str:
    return html.escape("" if x is None else str(x))


# ---------------------------------------------------------------- hashing / ids
def canonical_json(data) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def evidence_hash(data) -> str:
    return hashlib.sha256(canonical_json(data).encode("utf-8")).hexdigest()


def case_id(kind: str, ident: str, today: date | None = None) -> str:
    d = today or datetime.now(IST).date()
    return f"DRISHTI-{kind}-{ident}-{d:%Y%m%d}".upper().replace(" ", "")


# ---------------------------------------------------------------- PDF engine
def render_pdf(doc_html: str) -> tuple[bytes | None, str | None]:
    """Return (pdf_bytes, None) or (None, reason). Never raises."""
    try:
        from weasyprint import HTML  # lazy: needs Pango/HarfBuzz native libraries
    except Exception as exc:  # ImportError, or OSError when the native libs are missing
        return None, f"WeasyPrint unavailable ({type(exc).__name__}); install requirements-pdf.txt and Pango."
    try:
        return HTML(string=doc_html, base_url=str(FONT_DIR)).write_pdf(), None
    except Exception as exc:  # noqa: BLE001
        log.warning("PDF render failed: %s", exc)
        return None, f"PDF rendering failed ({type(exc).__name__})."


# ---------------------------------------------------------------- images
def _pil():
    try:
        from PIL import Image, ImageDraw
        return Image, ImageDraw
    except Exception:  # noqa: BLE001
        return None, None


def _decode(data_url: str):
    Image, _ = _pil()
    if Image is None or not data_url:
        return None
    raw = base64.b64decode(data_url.split(",", 1)[1])
    return Image.open(io.BytesIO(raw)).convert("RGBA")


def _png_url(img) -> str:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def land_crops(land: dict, alert: dict, patch: dict | None, out_px: int = 420) -> dict[str, str]:
    """Before / after true-colour and change-class crops around the patch, with the patch outline drawn."""
    Image, ImageDraw = _pil()
    if Image is None:
        return {}
    (w, s), (e, n) = land["bounds"]
    out: dict[str, str] = {}
    ring = []
    if patch and patch.get("coordinates"):
        ring = patch["coordinates"][0]
    for key in ("before_rgb", "after_rgb", "change"):
        img = _decode(land["images"].get(key, ""))
        if img is None:
            continue
        W, H = img.size
        px = lambda lon: (lon - w) / (e - w) * W  # noqa: E731
        py = lambda lat: (n - lat) / (n - s) * H  # noqa: E731
        pts = [(px(x), py(y)) for x, y in ring] or [(px(alert["lon"]), py(alert["lat"]))]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        half = max(max(xs) - min(xs), max(ys) - min(ys), 6) * 1.2 + 12
        box = [int(max(0, cx - half)), int(max(0, cy - half)), int(min(W, cx + half)), int(min(H, cy + half))]
        crop = img.crop(box)
        bg = Image.new("RGBA", crop.size, (70, 74, 72, 255))  # masked/cloud pixels are transparent
        crop = Image.alpha_composite(bg, crop)
        scale = out_px / max(crop.size)
        crop = crop.resize((max(1, int(crop.size[0] * scale)), max(1, int(crop.size[1] * scale))), Image.NEAREST)
        d = ImageDraw.Draw(crop)
        poly = [((x - box[0]) * scale, (y - box[1]) * scale) for x, y in pts]
        if len(poly) >= 3:
            d.line(poly + [poly[0]], fill=(255, 220, 0, 255), width=3)
        else:
            x, y = poly[0]
            d.ellipse([x - 8, y - 8, x + 8, y + 8], outline=(255, 220, 0, 255), width=3)
        out[key] = _png_url(crop.convert("RGB"))
    return out


def qr_data_url(text: str) -> str:
    try:
        import qrcode
        from qrcode.image.svg import SvgPathImage
        img = qrcode.make(text, image_factory=SvgPathImage, box_size=10, border=1)
        buf = io.BytesIO()
        img.save(buf)
        return "data:image/svg+xml;base64," + base64.b64encode(buf.getvalue()).decode()
    except Exception as exc:  # noqa: BLE001
        log.info("QR code unavailable: %s", exc)
        return ""


def air_map_png(air: dict) -> str:
    """Trajectory map: ensemble paths, fires sized by influence, city marker. No basemap tiles needed."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import numpy as np
    except Exception:  # noqa: BLE001
        return ""
    fig, ax = plt.subplots(figsize=(6.4, 5.0), dpi=130)
    try:
        for f in air["trajectories"]["features"]:
            c = np.array(f["geometry"]["coordinates"])
            if c.ndim == 2 and len(c) > 1:
                ax.plot(c[:, 0], c[:, 1], color="#1F4D3A", alpha=0.35, lw=0.8)
        fires = air["fires"]["features"]
        if fires:
            xy = np.array([f["geometry"]["coordinates"] for f in fires])
            inf = np.array([f["properties"].get("influence_norm", 0.0) for f in fires])
            order = np.argsort(inf)
            ax.scatter(xy[order, 0], xy[order, 1], s=4 + 60 * inf[order], c=inf[order], cmap="YlOrRd",
                       edgecolors="none", alpha=0.8)
        for i, c in enumerate(air["clusters"][:5], 1):
            ax.annotate(f"{i}. {c['district'] or c['label']}", (c["lon"], c["lat"]), fontsize=7,
                        xytext=(4, 4), textcoords="offset points", color="#222")
        ax.plot(air["city"]["lon"], air["city"]["lat"], marker="*", color="#1b5cd6", ms=14, mec="white")
        ax.annotate(air["city"]["name"], (air["city"]["lon"], air["city"]["lat"]), fontsize=8, fontweight="bold",
                    xytext=(6, -10), textcoords="offset points", color="#1b5cd6")
        ax.set_aspect(1 / np.cos(np.radians(air["city"]["lat"])))
        ax.set_xlabel("longitude (E)", fontsize=8)
        ax.set_ylabel("latitude (N)", fontsize=8)
        ax.tick_params(labelsize=7)
        ax.grid(alpha=0.25)
        ax.set_title("Back-trajectories (green) and fire detections (colour = influence)", fontsize=9)
        buf = io.BytesIO()
        fig.savefig(buf, format="png", bbox_inches="tight")
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    finally:
        plt.close(fig)


# ---------------------------------------------------------------- shared HTML pieces
_CSS = """
@page { size: A4; margin: 16mm 14mm 18mm 14mm;
  @bottom-left { content: "%(case)s  |  SHA-256: %(hash)s"; font: 6.5pt monospace; color: #555; }
  @bottom-right { content: "Page " counter(page) " of " counter(pages); font: 7pt sans-serif; color: #555; } }
body { font: 10pt/1.45 %(fam)s; color: #1c2b24; }
h1 { color: #1F4D3A; font-size: 18pt; margin: 0 0 2pt; } h2 { color: #1F4D3A; font-size: 12pt;
  border-bottom: 1.5px solid #cfe0cf; padding-bottom: 2pt; margin: 14pt 0 5pt; break-after: avoid; }
table { border-collapse: collapse; width: 100%%; margin: 4pt 0; } td, th { border-bottom: 0.5pt solid #d8dedb;
  padding: 3pt 5pt; text-align: left; vertical-align: top; } th { background: #E4EEE2; font-size: 9pt; }
.banner { background: #fff4e5; border: 1px solid #C2551E; color: #8a3a12; padding: 6pt 9pt; margin: 8pt 0; font-weight: bold; }
.note { background: #eef3fb; border: 1px solid #9db4dd; padding: 5pt 9pt; margin: 8pt 0; }
.meta td { border: none; padding: 1.5pt 5pt; } small, .small { color: #5b6b63; font-size: 8.5pt; }
.imgs { display: flex; gap: 6pt; } .imgs figure { margin: 0; flex: 1; text-align: center; font-size: 8pt; }
.imgs img { width: 100%%; border: 0.5pt solid #999; } .qr { float: right; width: 90pt; text-align: center; font-size: 7pt; }
.qr img { width: 90pt; } .letter { page-break-before: always; border: 0.5pt solid #bbb; padding: 10pt 14pt; }
.letter p { margin: 5pt 0; } .mono { font-family: monospace; font-size: 8pt; word-break: break-all; }
.hi { font-family: %(hifam)s; line-height: 1.7; }
"""

_FAM = '"Noto Sans", "Noto Sans Devanagari", "Nirmala UI", "Segoe UI", sans-serif'
_HIFAM = '"Noto Sans Devanagari", "Noto Sans", "Nirmala UI", Mangal, sans-serif'


def _font_faces() -> str:
    faces = []
    for fam, reg, bold in (("Noto Sans", "NotoSans-Regular.ttf", "NotoSans-Bold.ttf"),
                           ("Noto Sans Devanagari", "NotoSansDevanagari-Regular.ttf", "NotoSansDevanagari-Bold.ttf")):
        for fn, wt in ((reg, 400), (bold, 700)):
            p = FONT_DIR / fn
            if p.is_file():
                faces.append(f'@font-face {{ font-family: "{fam}"; font-weight: {wt}; src: url("{p.as_uri()}"); }}')
    return "\n".join(faces)


def _shell(title: str, body: str, case: str, digest: str, for_pdf: bool, pdf_note: str | None) -> str:
    css = _CSS % {"case": case, "hash": digest, "fam": _FAM, "hifam": _HIFAM}
    faces = _font_faces() if for_pdf else ""
    note = ""
    if pdf_note:
        note = (f'<div class="note"><b>PDF engine not available on this server.</b> {_e(pdf_note)} '
                f'This is the same evidence pack as HTML: use your browser\'s Print &rarr; Save as PDF.</div>')
    foot = "" if for_pdf else (f'<p class="mono">{_e(case)} | SHA-256 of evidence data: {digest}</p>'
                               '<style>@media print{.noprint{display:none}}</style>')
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{_e(title)}</title>'
            f'<style>{faces}\n{css}</style></head><body>{note}{body}{foot}</body></html>')


def _mode_banner(mode: str) -> str:
    if mode == "live":
        return ""
    label = "DEMO (synthetic)" if mode == "demo" else "MIXED (some inputs are demo/synthetic)"
    return (f'<div class="banner">DATA MODE: {label}. This pack contains synthetic data and must not be filed '
            f'or used for enforcement. Configure live data sources and regenerate.</div>')


def _links(lat: float, lon: float) -> tuple[str, str]:
    return (f"https://www.google.com/maps?q={lat:.6f},{lon:.6f}",
            f"https://www.openstreetmap.org/?mlat={lat:.6f}&mlon={lon:.6f}#map=16/{lat:.6f}/{lon:.6f}")


def _inr(v) -> str:
    return "-" if v is None else "INR " + f"{int(v):,}"


# ---------------------------------------------------------------- Land Watch
RULES = {
    "riverbed_mining": "New open water / wet sand beside a formerly dry bank (MNDWI rise > 0.25 near mapped water)",
    "deforestation": "Dense-vegetation loss (NDVI fall > 0.25 where NDVI before > forest threshold)",
    "excavation": "Bare-soil gain (BSI rise > 0.08) with low NDVI after and no water signal",
    "other_change": "Statistical change only (change z-score above threshold); no physical rule fired",
}
KIND_HI = {
    "riverbed_mining": "नदी-तल क्षेत्र में खनन जैसा परिवर्तन",
    "deforestation": "वन/वनस्पति आवरण में कमी",
    "excavation": "खुदाई या खनन-गड्ढे जैसा भूमि परिवर्तन",
    "other_change": "भूमि-उपयोग में परिवर्तन",
}
KIND_EN = {
    "riverbed_mining": "riverbed mining-like change",
    "deforestation": "loss of dense vegetation",
    "excavation": "excavation / pit-like change",
    "other_change": "land-surface change",
}


def _lease_en(v) -> str:
    return {True: "inside a known lease boundary (verify permitted limits)",
            False: "outside all known lease boundaries",
            None: "lease boundaries not available for this check"}[v]


def _lease_hi(v) -> str:
    return {True: "ज्ञात लीज़ सीमा के भीतर (अनुमत सीमा/मात्रा की जाँच आवश्यक)",
            False: "ज्ञात लीज़ सीमाओं के बाहर",
            None: "लीज़ सीमा का डेटा उपलब्ध नहीं"}[v]


def land_letters(ev: dict) -> str:
    a, loc = ev["alert"], ev["location"]
    dist = loc["district"] or "[District]"
    state = loc["state"] or "[State]"
    demo = ev["data_mode"] != "live"
    warn_en = ('<p><b>[DEMO DATA - DO NOT SEND. Regenerate this pack with live data before filing.]</b></p>'
               if demo else "")
    warn_hi = ('<p><b>[डेमो डेटा - इसे न भेजें। भेजने से पहले लाइव डेटा के साथ रिपोर्ट दोबारा बनाएँ।]</b></p>'
               if demo else "")
    coords = f"{a['lat']:.6f} N, {a['lon']:.6f} E"
    en = f"""<div class="letter"><h2>Draft complaint letter (English)</h2>{warn_en}
<p>To,<br>The District Mining Officer,<br>{_e(dist)}, {_e(state)}</p>
<p>Copy to: The Member Secretary, State Pollution Control Board, {_e(state)}</p>
<p>Date: [Date]</p>
<p><b>Subject: Request for field verification of satellite-detected land change at {coords} (Case {_e(ev['case_id'])})</b></p>
<p>Sir/Madam,</p>
<p>I, [Complainant name], resident of [Address], phone [Phone], wish to bring the following to your notice.</p>
<p>An automated analysis of open Sentinel-2 satellite imagery comparing {_e(ev['before'])} with {_e(ev['after'])}
shows a {_e(KIND_EN[a['kind']])} of about {a['area_ha']} hectares near {_e(loc['nearest'])}, at coordinates
{coords} (Google Maps: {_e(loc['google'])}). The patch lies {_e(_lease_en(a['inside_lease']))}.</p>
<p>This is a satellite-derived lead and not proof of any violation. I respectfully request that your office
inspect the site, verify whether the activity is covered by a valid lease or permission, and take such action
as is permitted under the applicable rules if it is not.</p>
<p>The attached evidence report (Case {_e(ev['case_id'])}, integrity hash {ev['hash'][:16]}&hellip;) contains the
imagery, measurements and method.</p>
<p>Yours faithfully,<br>[Complainant name]<br>[Address]<br>[Phone]</p></div>"""
    hi = f"""<div class="letter hi"><h2>शिकायत पत्र का प्रारूप (हिन्दी)</h2>{warn_hi}
<p>सेवा में,<br>जिला खनन अधिकारी,<br>{_e(dist)}, {_e(state)}</p>
<p>प्रतिलिपि: सदस्य सचिव, राज्य प्रदूषण नियंत्रण बोर्ड, {_e(state)}</p>
<p>दिनांक: [दिनांक]</p>
<p><b>विषय: निर्देशांक {coords} पर उपग्रह चित्रों में दिखे भूमि परिवर्तन के स्थल-निरीक्षण हेतु अनुरोध
(प्रकरण {_e(ev['case_id'])})</b></p>
<p>महोदय/महोदया,</p>
<p>मैं, [शिकायतकर्ता का नाम / Complainant name], निवासी [पता / Address], दूरभाष [फ़ोन / Phone], आपके संज्ञान में
निम्नलिखित बात लाना चाहता/चाहती हूँ।</p>
<p>खुले Sentinel-2 उपग्रह चित्रों के स्वचालित विश्लेषण में {_e(ev['before'])} और {_e(ev['after'])} की तुलना करने पर
{_e(loc['nearest'])} के निकट निर्देशांक {coords} (गूगल मैप्स: {_e(loc['google'])}) पर लगभग {a['area_ha']} हेक्टेयर
क्षेत्र में {KIND_HI[a['kind']]} दिखाई दिया है। यह क्षेत्र {_lease_hi(a['inside_lease'])}।</p>
<p>यह उपग्रह-आधारित संकेत मात्र है, किसी उल्लंघन का प्रमाण नहीं। मेरा विनम्र अनुरोध है कि आपका कार्यालय स्थल का
निरीक्षण करे, यह सत्यापित करे कि यह गतिविधि किसी वैध पट्टे या अनुमति के अंतर्गत है या नहीं, और यदि नहीं है तो
लागू नियमों के अनुसार उचित कार्रवाई करे।</p>
<p>संलग्न साक्ष्य रिपोर्ट (प्रकरण {_e(ev['case_id'])}, अखंडता हैश {ev['hash'][:16]}&hellip;) में चित्र, माप और
विधि दी गई है।</p>
<p>भवदीय,<br>[शिकायतकर्ता का नाम / Complainant name]<br>[पता / Address]<br>[फ़ोन / Phone]</p></div>"""
    return en + hi


def build_land_evidence(aoi_id: str, alert_id: str, before: date | None = None, after: date | None = None) -> dict:
    """Collect the evidence data (no timestamps, so the hash is stable) plus render-only extras."""
    if aoi_id not in AOIS:
        raise HTTPException(404, f"unknown AOI '{aoi_id}'. Options: {', '.join(AOIS)}")
    land = land_service.run(LandWatchRequest(aoi=aoi_id, before=before, after=after))
    alert = next((a for a in land["alerts"] if a["id"] == alert_id), None)
    if alert is None:
        raise HTTPException(404, f"alert '{alert_id}' not found in {aoi_id} for {land['before']}..{land['after']}. "
                                 f"Available: {', '.join(a['id'] for a in land['alerts']) or 'none'}")
    patch = next((f["geometry"] for f in land["patches"]["features"] if f["properties"]["id"] == alert_id), None)
    nd = nearest_district(alert["lat"], alert["lon"])
    g, osm = _links(alert["lat"], alert["lon"])
    sm = land["summary"]
    prov = land["provenance"]
    mode = prov.mode
    data = {
        "kind": "land",
        "aoi": {"id": aoi_id, "name": land["aoi"]["name"]},
        "before": str(land["before"]), "after": str(land["after"]),
        "scenes": sm.get("scenes") or [],
        "valid_pixel_pct": sm.get("valid_pixel_pct"),
        "resolution_m": sm.get("resolution_m"),
        "change_threshold_z": sm.get("change_threshold_z"),
        "alert": alert,
        "rates": sm.get("rates"), "bulk_density_t_m3": sm.get("bulk_density_t_m3"), "depth_m": sm.get("depth_m"),
        "data_mode": mode,
        "software_version": VERSION,
    }
    digest = evidence_hash(data)
    return {
        **data,
        "hash": digest,
        "case_id": case_id("LAND", f"{aoi_id}-{alert_id}"),
        "location": {"district": nd["district"], "state": nd["state"],
                     "nearest": f"{nd['label']} (~{nd['distance_km']} km from the district HQ point)"
                     if nd["district"] else nd["label"], "google": g, "osm": osm},
        "provenance_notes": list(prov.notes),
        "sources": [s.get("name") if isinstance(s, dict) else str(s) for s in prov.sources],
        "_land": land, "_patch": patch,
    }


def land_html(ev: dict, for_pdf: bool, pdf_note: str | None = None) -> str:
    a, loc, e = ev["alert"], ev["location"], ev["alert"]["evidence"]
    land = ev["_land"]
    crops = land_crops(land, a, ev["_patch"])
    now = datetime.now(IST).strftime("%d %b %Y %H:%M IST")
    live_url = f"{PUBLIC_APP_URL}/?tab=land&aoi={quote(ev['aoi']['id'])}&alert={quote(a['id'])}"
    qr = qr_data_url(live_url)
    ve = a.get("value_estimate")
    rates = ev.get("rates") or {}
    scenes = ", ".join(ev["scenes"]) if ev["scenes"] else ("synthetic scenario (no real scenes)" if ev["data_mode"] != "live" else "-")

    def fig(key, cap):
        return f'<figure><img src="{crops[key]}" alt="{cap}"><figcaption>{cap}</figcaption></figure>' if key in crops else ""

    imgs = (f'<div class="imgs">{fig("before_rgb", "Before: " + ev["before"])}{fig("after_rgb", "After: " + ev["after"])}'
            f'{fig("change", "Change classes")}</div><small>True-colour Sentinel-2 composites. Yellow outline = alert '
            f'patch. Grey = cloud/no-data. Change map: red riverbed, orange excavation, green-brown forest loss.</small>'
            ) if crops else "<p><small>Image crops unavailable on this server (Pillow missing).</small></p>"
    if ve:
        royalty = (f'<table><tr><th></th><th>Low ({ve["low"]["depth_m"]} m)</th><th>Central ({ve["central"]["depth_m"]} m)</th>'
                   f'<th>High ({ve["high"]["depth_m"]} m)</th></tr>'
                   f'<tr><td>Material (tonnes)</td><td>{ve["low"]["tonnes"]:,}</td><td>{ve["central"]["tonnes"]:,}</td><td>{ve["high"]["tonnes"]:,}</td></tr>'
                   f'<tr><td>Royalty loss</td><td>{_inr(ve["low"]["royalty_loss_inr"])}</td><td>{_inr(ve["central"]["royalty_loss_inr"])}</td><td>{_inr(ve["high"]["royalty_loss_inr"])}</td></tr></table>'
                   f'<small>Assumptions: area x pit depth x bulk density {ev.get("bulk_density_t_m3")} t/m&sup3; x '
                   f'(royalty {rates.get("royalty")} + EMF {rates.get("emf", 0)} + DMF {rates.get("dmf", 0)}) INR/tonne '
                   f'[rate set: {_e(rates.get("state_key"))}, status: {_e(rates.get("status"))}; source: {_e(rates.get("source"))}]. '
                   f'Depths are scenario values, not measurements. Rough estimate, not an assessment.</small>')
    else:
        royalty = ("<p>No royalty estimate: this alert type is not eligible, or the patch lies inside a known lease "
                   "(a lease would carry its own royalty).</p>")
    body = f"""
<div class="qr"><img src="{qr}" alt="QR"><br>Live view of this alert</div>
<h1>Drishti evidence pack: Land Watch</h1>
<table class="meta"><tr><td><b>Case ID</b></td><td>{_e(ev['case_id'])}</td></tr>
<tr><td><b>Generated</b></td><td>{now}</td></tr><tr><td><b>Drishti version</b></td><td>{VERSION}</td></tr>
<tr><td><b>Area of interest</b></td><td>{_e(ev['aoi']['name'])}</td></tr></table>
{_mode_banner(ev['data_mode'])}
<h2>1. Location</h2>
<table class="meta"><tr><td>Latitude / longitude</td><td>{a['lat']:.6f}, {a['lon']:.6f}</td></tr>
<tr><td>Nearest district (approx.)</td><td>{_e(loc['nearest'])}</td></tr>
<tr><td>Google Maps</td><td>{_e(loc['google'])}</td></tr><tr><td>OpenStreetMap</td><td>{_e(loc['osm'])}</td></tr>
<tr><td>Live app view</td><td class="small">{_e(live_url)}</td></tr></table>
<small>District is the nearest district-HQ point in an approximate gazetteer (about 5 km), not an administrative boundary.</small>
<h2>2. Imagery</h2>{imgs}
<h2>3. Evidence table</h2>
<table><tr><th>Item</th><th>Value</th></tr>
<tr><td>Alert / type</td><td>{_e(a['id'])} / {_e(a['kind'].replace('_', ' '))}</td></tr>
<tr><td>Composite dates (before &rarr; after)</td><td>{_e(ev['before'])} &rarr; {_e(ev['after'])}</td></tr>
<tr><td>Scene IDs</td><td class="small">{_e(scenes)}</td></tr>
<tr><td>Cloud-free pixels</td><td>{_e(ev['valid_pixel_pct'])}%</td></tr>
<tr><td>NDVI before &rarr; after</td><td>{e['ndvi_before']} &rarr; {e['ndvi_after']} (change {e['d_ndvi']})</td></tr>
<tr><td>BSI change / MNDWI change</td><td>{e['d_bsi']} / {e['d_mndwi']}</td></tr>
<tr><td>Change z-score (threshold {_e(ev['change_threshold_z'])})</td><td>{e['change_z']}</td></tr>
<tr><td>Area</td><td>{a['area_ha']} ha</td></tr><tr><td>Confidence / priority</td><td>{round(a['confidence'] * 100)}% / {_e(a['priority'])}</td></tr>
<tr><td>Lease status</td><td>{_e(_lease_en(a['inside_lease']))}</td></tr>
<tr><td>Rule that fired</td><td>{_e(RULES[a['kind']])}</td></tr></table>
<h2>4. Estimated royalty loss</h2>{royalty}
<h2>5. Integrity</h2>
<p>SHA-256 of the canonical JSON of the evidence data (excluding generation time):</p>
<p class="mono">{ev['hash']}</p>
<p><small>The same hash is printed in the footer of every page. Re-running with identical inputs reproduces it.</small></p>
<h2>6. Methodology and limits</h2>
<p><small>Cloud-masked median Sentinel-2 L2A composites ({_e(ev['resolution_m'])} m pixels) from two dates are
compared with NDVI, BSI and MNDWI differences; pixels above a robust z-score threshold are grouped into patches
and labelled by physical rules. Results depend on cloud cover, season and crop cycles. <b>This is a lead for field
verification, not proof of illegality.</b> Full method: docs/METHODOLOGY.md. Data sources:
{_e(', '.join(s for s in ev['sources'] if s) or 'n/a')}.</small></p>
{''.join(f'<p><small>Note: {_e(n)}</small></p>' for n in ev['provenance_notes'])}
{land_letters(ev)}"""
    return _shell(f"Drishti evidence pack {ev['case_id']}", body, ev["case_id"], ev["hash"], for_pdf, pdf_note)


# ---------------------------------------------------------------- Air Trace
def air_letters(ev: dict) -> str:
    c = ev["city"]
    top = ev["top"]
    state = ev["state"] or "[State]"
    demo = ev["data_mode"] != "live"
    warn_en = '<p><b>[DEMO DATA - DO NOT SEND. Regenerate with live data before filing.]</b></p>' if demo else ""
    warn_hi = '<p><b>[डेमो डेटा - इसे न भेजें। भेजने से पहले लाइव डेटा के साथ दोबारा बनाएँ।]</b></p>' if demo else ""
    names = ", ".join(t["label"] for t in top[:3]) or "-"
    ncr = c["id"] in {"delhi", "gurugram", "noida", "ghaziabad", "faridabad", "panipat", "meerut"}
    to_en = ("The Chairperson, Commission for Air Quality Management in NCR and Adjoining Areas (CAQM)<br>"
             "Copy to: The Member Secretary, State Pollution Control Board") if ncr else \
            f"The Member Secretary, State Pollution Control Board, {_e(state)}"
    to_hi = ("अध्यक्ष, राष्ट्रीय राजधानी क्षेत्र एवं समीपवर्ती क्षेत्रों में वायु गुणवत्ता प्रबंधन आयोग (CAQM)<br>"
             "प्रतिलिपि: सदस्य सचिव, राज्य प्रदूषण नियंत्रण बोर्ड") if ncr else \
            f"सदस्य सचिव, राज्य प्रदूषण नियंत्रण बोर्ड, {_e(state)}"
    share = ev["summary"].get("fire_share") or {}
    pm_en = (f" Fire smoke is estimated to contribute about {share.get('today_fire_ugm3')} &micro;g/m&sup3; of today's PM2.5 "
             f"(statistical estimate, R&sup2; {share.get('r2')})." if share.get("reliable") else "")
    pm_hi = (f" आज के PM2.5 में आग के धुएँ का अनुमानित योगदान लगभग {share.get('today_fire_ugm3')} &micro;g/m&sup3; है "
             f"(सांख्यिकीय अनुमान)।" if share.get("reliable") else "")
    en = f"""<div class="letter"><h2>Draft letter (English)</h2>{warn_en}
<p>To,<br>{to_en}</p><p>Date: [Date]</p>
<p><b>Subject: Request to review crop-residue fire control in upwind districts affecting {_e(c['name'])} air quality (Case {_e(ev['case_id'])})</b></p>
<p>Sir/Madam,</p>
<p>I, [Complainant name], resident of [Address], phone [Phone], submit the attached analysis for your review.</p>
<p>Satellite fire detections (NASA FIRMS VIIRS, 375 m) combined with an ensemble of wind back-trajectories for
{_e(ev['arrival'])} indicate that the districts with the largest estimated influence on air reaching {_e(c['name'])} were:
{_e(names)}. Together the top three account for about {ev['summary'].get('top3_share_pct')}% of the fire influence
reaching the city. Estimated PM2.5 emitted by detected fires in the window is
{ev['emitted']['low']}&ndash;{ev['emitted']['high']} tonnes (central {ev['emitted']['central']}).{pm_en}</p>
<p>These are modelled estimates, not measurements of any individual fire's contribution. I request that your office
review enforcement and alternative crop-residue management measures in these districts and share the actions
taken.</p><p>Yours faithfully,<br>[Complainant name]<br>[Address]<br>[Phone]</p></div>"""
    hi = f"""<div class="letter hi"><h2>पत्र का प्रारूप (हिन्दी)</h2>{warn_hi}
<p>सेवा में,<br>{to_hi}</p><p>दिनांक: [दिनांक]</p>
<p><b>विषय: {_e(c['name'])} की वायु गुणवत्ता को प्रभावित करने वाले ऊपरी-हवा वाले जिलों में पराली/फसल-अवशेष जलाने की
समीक्षा हेतु अनुरोध (प्रकरण {_e(ev['case_id'])})</b></p>
<p>महोदय/महोदया,</p>
<p>मैं, [शिकायतकर्ता का नाम / Complainant name], निवासी [पता / Address], दूरभाष [फ़ोन / Phone], संलग्न विश्लेषण आपकी
समीक्षा हेतु प्रस्तुत करता/करती हूँ।</p>
<p>उपग्रह से मिले आग के आँकड़ों (NASA FIRMS VIIRS, 375 मी.) और हवा की पिछली दिशा (बैक-ट्रैजेक्ट्री) के समूह-विश्लेषण
({_e(ev['arrival'])}) के अनुसार {_e(c['name'])} तक पहुँचने वाली हवा पर सबसे अधिक अनुमानित प्रभाव इन जिलों का रहा:
{_e(names)}। इन तीनों का कुल योगदान शहर तक पहुँचने वाले आग-प्रभाव का लगभग {ev['summary'].get('top3_share_pct')}% है।
अवधि में दर्ज आग से उत्सर्जित PM2.5 का अनुमान {ev['emitted']['low']}&ndash;{ev['emitted']['high']} टन
(मध्य मान {ev['emitted']['central']} टन) है।{pm_hi}</p>
<p>ये मॉडल-आधारित अनुमान हैं, किसी एक आग के योगदान का मापन नहीं। मेरा अनुरोध है कि आपका कार्यालय इन जिलों में
नियंत्रण-प्रवर्तन तथा फसल-अवशेष प्रबंधन के वैकल्पिक उपायों की समीक्षा करे और की गई कार्रवाई से अवगत कराए।</p>
<p>भवदीय,<br>[शिकायतकर्ता का नाम / Complainant name]<br>[पता / Address]<br>[फ़ोन / Phone]</p></div>"""
    return en + hi


def build_air_evidence(city_id: str) -> dict:
    if city_id not in CITIES:
        raise HTTPException(404, f"unknown city '{city_id}'. Options: {', '.join(CITIES)}")
    air = air_service.run(AirTraceRequest(city=city_id))
    clusters = air["clusters"]
    top3 = [c["label"] for c in clusters[:3]]
    wi = None
    if top3:
        wi = air_service.what_if(WhatIfRequest(city=city_id, arrival=air["arrival"],
                                               reductions={k: 100.0 for k in top3}))["result"]
    c = air["city"]
    st = nearest_district(c["lat"], c["lon"])
    summ = air["summary"]
    keep = ("pm25_today", "fires_in_window", "fires_on_path", "total_frp_mw", "top_source", "top3_share_pct",
            "central_path_km", "fire_share", "interpretation")
    data = {
        "kind": "air",
        "city": {"id": c["id"], "name": c["name"], "lat": c["lat"], "lon": c["lon"]},
        "arrival": air["arrival"].isoformat() if hasattr(air["arrival"], "isoformat") else str(air["arrival"]),
        "summary": {k: summ.get(k) for k in keep},
        "emitted": summ["pm25_emitted_tonnes"],
        "top": [{k: cl.get(k) for k in ("label", "district", "state", "fire_count", "total_frp_mw", "share_pct",
                                         "mean_transport_h", "pm25_tonnes")} for cl in clusters[:8]],
        "what_if_top3": {"stopped": top3, "result": wi},
        "data_mode": air["provenance"].mode,
        "software_version": VERSION,
    }
    digest = evidence_hash(data)
    return {**data, "hash": digest, "case_id": case_id("AIR", c["id"]), "state": st["state"],
            "provenance_notes": list(air["provenance"].notes),
            "sources": [s.get("name") if isinstance(s, dict) else str(s) for s in air["provenance"].sources],
            "_air": air}


def air_html(ev: dict, for_pdf: bool, pdf_note: str | None = None) -> str:
    c, s = ev["city"], ev["summary"]
    now = datetime.now(IST).strftime("%d %b %Y %H:%M IST")
    mp = air_map_png(ev["_air"])
    rows = "".join(
        f"<tr><td>{i}</td><td>{_e(t['label'])}</td><td>{t['fire_count']}</td><td>{t['total_frp_mw']}</td>"
        f"<td>{(t['pm25_tonnes'] or {}).get('central', '-')} ({(t['pm25_tonnes'] or {}).get('low', '-')}&ndash;"
        f"{(t['pm25_tonnes'] or {}).get('high', '-')})</td><td>{t['share_pct']}%</td><td>{t['mean_transport_h']} h</td></tr>"
        for i, t in enumerate(ev["top"], 1))
    wi = ev["what_if_top3"]["result"]
    if wi is None:
        wi_txt = "<p>No fire sources on the air path today; no scenario to run.</p>"
    elif wi.get("reliable") and wi.get("pm25_before") is not None:
        wi_txt = (f"<p>If burning in <b>{_e(', '.join(ev['what_if_top3']['stopped']))}</b> stopped entirely, fire influence "
                  f"would fall {abs(wi['influence_change_pct'])}% and today's PM2.5 would be about "
                  f"<b>{wi['pm25_after']} &micro;g/m&sup3;</b> instead of {wi['pm25_before']} (change {wi['delta_pm25']}). "
                  f"Statistical estimate from a regression of PM2.5 on fire influence; not a dispersion model.</p>")
    else:
        wi_txt = (f"<p>Stopping the top three sources would cut fire influence by {abs(wi['influence_change_pct'])}%. "
                  f"{_e(wi.get('reason') or '')}</p>")
    sh = s.get("fire_share") or {}
    share_txt = (f"{sh.get('today_share_pct')}% (about {sh.get('today_fire_ugm3')} &micro;g/m&sup3;; R&sup2; {sh.get('r2')}, "
                 f"{sh.get('n_days')} days)" if sh.get("reliable") else "not reliable enough to state")
    body = f"""
<h1>Drishti evidence pack: Air Trace, {_e(c['name'])}</h1>
<table class="meta"><tr><td><b>Case ID</b></td><td>{_e(ev['case_id'])}</td></tr>
<tr><td><b>Generated</b></td><td>{now}</td></tr><tr><td><b>Drishti version</b></td><td>{VERSION}</td></tr>
<tr><td><b>Arrival time of traced air (UTC)</b></td><td>{_e(ev['arrival'])}</td></tr>
<tr><td><b>Receptor</b></td><td>{c['lat']:.4f}, {c['lon']:.4f}</td></tr></table>
{_mode_banner(ev['data_mode'])}
<h2>1. Summary</h2>
<p>PM2.5 today: {_e(s.get('pm25_today'))} &micro;g/m&sup3;. Fires in window: {s['fires_in_window']}; on the air path:
{s['fires_on_path']}; total FRP {s['total_frp_mw']} MW. Estimated PM2.5 emitted by detected fires:
{ev['emitted']['central']} t (range {ev['emitted']['low']}&ndash;{ev['emitted']['high']}). Fire-linked share of today's
PM2.5: {share_txt}.</p><p>{_e(s.get('interpretation'))}</p>
<h2>2. Trajectory map</h2>{f'<img src="{mp}" style="width:100%;max-width:520pt">' if mp else '<p><small>Map unavailable (matplotlib missing).</small></p>'}
<h2>3. Top source districts</h2>
<table><tr><th>#</th><th>Source area</th><th>Fires</th><th>FRP (MW)</th><th>PM2.5 emitted, t (low&ndash;high)</th><th>Share of influence</th><th>Transport</th></tr>{rows}</table>
<small>District labels are nearest district-HQ points (approximate). PM2.5 emitted is estimated from FRP with assumed
burn durations and emission factors (docs/METHODOLOGY.md).</small>
<h2>4. What-if: stop the top three sources</h2>{wi_txt}
<h2>5. Integrity</h2><p>SHA-256 of the canonical JSON of the evidence data (excluding generation time):</p>
<p class="mono">{ev['hash']}</p>
<h2>6. Methodology and limits</h2>
<p><small>NASA FIRMS VIIRS 375 m fire detections are linked to {_e(c['name'])} by a 27-member ensemble of 2-D kinematic
back-trajectories from Open-Meteo winds. Influence is a transport-weighted proximity score, not a measured
contribution; the PM2.5 link is a regression and is shown only when its fit is reliable. Not a full dispersion
model. <b>Lead for review, not proof of any party's responsibility.</b> Sources: {_e(', '.join(x for x in ev['sources'] if x) or 'n/a')}.</small></p>
{''.join(f'<p><small>Note: {_e(n)}</small></p>' for n in ev['provenance_notes'])}
{air_letters(ev)}"""
    return _shell(f"Drishti evidence pack {ev['case_id']}", body, ev["case_id"], ev["hash"], for_pdf, pdf_note)


# ---------------------------------------------------------------- entry points
def _cached(key: tuple, make):
    now = time.time()
    with _LOCK:
        hit = _CACHE.get(key)
        if hit and now - hit[0] < _TTL_S:
            return hit[1]
    val = make()
    with _LOCK:
        _CACHE[key] = (now, val)
        while len(_CACHE) > 16:
            _CACHE.pop(next(iter(_CACHE)))
    return val


def _package(ev: dict, html_fn) -> tuple[bytes, str, str | None]:
    """Returns (body, media_type, pdf_note). Falls back to HTML when the PDF engine is missing."""
    pdf, reason = render_pdf(html_fn(ev, True))
    if pdf is not None:
        return pdf, "application/pdf", None
    return html_fn(ev, False, reason).encode("utf-8"), "text/html; charset=utf-8", reason


def land_pack(aoi: str, alert_id: str, before: date | None = None, after: date | None = None):
    def make():
        ev = build_land_evidence(aoi, alert_id, before, after)
        out = _package(ev, land_html)
        return (*out, ev["case_id"], ev["hash"])
    return _cached(("land", aoi, alert_id, before, after, datetime.now(IST).date()), make)


def air_pack(city: str):
    def make():
        ev = build_air_evidence(city)
        out = _package(ev, air_html)
        return (*out, ev["case_id"], ev["hash"])
    return _cached(("air", city, datetime.now(IST).date()), make)
