"""Evidence packs: PDF when WeasyPrint+Pango are installed, otherwise the HTML fallback (never a 500)."""
from fastapi.testclient import TestClient

from app import evidence
from app.main import app

client = TestClient(app)
LAND = "/api/evidence/land/yamuna-yamunanagar/RIV-001.pdf"


def _is_pdf(r) -> bool:
    return r.headers["content-type"].startswith("application/pdf")


def test_land_pack_pdf_or_html_fallback():
    r = client.get(LAND)
    assert r.status_code == 200
    if _is_pdf(r):
        assert r.content.startswith(b"%PDF")
    else:
        assert r.headers["x-drishti-pdf"] == "unavailable"
        assert "PDF engine not available" in r.text and "DRISHTI-LAND-" in r.text


def test_land_html_contents_and_hindi():
    ev = evidence.build_land_evidence("yamuna-yamunanagar", "RIV-001")
    h = evidence.land_html(ev, for_pdf=False)
    assert "DEMO (synthetic)" in h  # demo banner
    assert "जिला खनन अधिकारी" in h and "शिकायतकर्ता का नाम" in h  # Hindi letter present
    assert "[Complainant name]" in h and "State Pollution Control Board" in h
    assert "not proof" in h
    assert ev["case_id"].startswith("DRISHTI-LAND-YAMUNA-YAMUNANAGAR-RIV-001-")
    assert ev["hash"] in h


def test_hash_stable_and_sensitive():
    a = evidence.build_land_evidence("yamuna-yamunanagar", "RIV-001")
    b = evidence.build_land_evidence("yamuna-yamunanagar", "RIV-001")
    assert a["hash"] == b["hash"] and len(a["hash"]) == 64
    assert evidence.evidence_hash({"x": 1, "y": 2}) == evidence.evidence_hash({"y": 2, "x": 1})
    assert evidence.evidence_hash({"x": 1}) != evidence.evidence_hash({"x": 2})


def test_land_unknown_alert_and_aoi():
    assert client.get("/api/evidence/land/yamuna-yamunanagar/NOPE-999.pdf").status_code == 404
    assert client.get("/api/evidence/land/atlantis/RIV-001.pdf").status_code == 404


def test_air_pack():
    r = client.get("/api/evidence/air/delhi.pdf")
    assert r.status_code == 200
    if _is_pdf(r):
        assert r.content.startswith(b"%PDF")
    else:
        assert "Air Trace" in r.text and "पत्र का प्रारूप" in r.text
    assert client.get("/api/evidence/air/atlantis.pdf").status_code == 404


def test_air_html_what_if_and_letter():
    ev = evidence.build_air_evidence("delhi")
    h = evidence.air_html(ev, for_pdf=False)
    assert "What-if" in h and "Commission for Air Quality Management" in h
    assert ev["hash"] in h and ev["what_if_top3"]["stopped"]


def test_render_pdf_never_raises():
    pdf, reason = evidence.render_pdf("<html><body>x</body></html>")
    assert (pdf is not None and pdf.startswith(b"%PDF")) or (pdf is None and reason)
