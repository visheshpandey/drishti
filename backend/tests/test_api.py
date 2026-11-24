"""End-to-end API tests in demo mode (no network)."""
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_and_meta():
    assert client.get("/api/health").json()["ok"] is True
    meta = client.get("/api/meta").json()
    assert any(c["id"] == "delhi" for c in meta["cities"])
    assert len(meta["aois"]) >= 3


def test_air_trace():
    r = client.post("/api/air-trace", json={"city": "delhi", "hours_back": 48, "members": 27})
    assert r.status_code == 200, r.text
    d = r.json()
    assert len(d["trajectories"]["features"]) == 27
    assert d["clusters"] and abs(sum(c["share_pct"] for c in d["clusters"]) - 100) < 15
    assert d["provenance"]["mode"] == "demo"
    assert d["provenance"]["notes"]  # demo data is always disclosed
    assert len(d["pm25"]["days"]) == 7


def test_air_trace_unknown_city():
    assert client.post("/api/air-trace", json={"city": "atlantis"}).status_code == 404


def test_land_watch():
    r = client.post("/api/land-watch", json={"aoi": "yamuna-yamunanagar"})
    assert r.status_code == 200, r.text
    d = r.json()
    kinds = {a["kind"] for a in d["alerts"]}
    assert {"riverbed_mining", "deforestation", "excavation"} <= kinds
    assert any(a["inside_lease"] for a in d["alerts"])  # demo lease covers one pit
    assert d["images"]["change"].startswith("data:image/png;base64,")


def test_land_watch_bad_dates():
    r = client.post("/api/land-watch", json={"before": "2026-05-01", "after": "2026-01-01"})
    assert r.status_code == 422


def test_city_lens_and_simulation():
    d = client.post("/api/city-lens", json={"city": "delhi"}).json()
    assert d["model"]["cooling_c_per_unit_fvc"] < 0  # trees cool
    assert d["summary"]["hotspot_cells"] > 0
    s = client.post("/api/city-lens/simulate", json={"city": "delhi", "canopy_add_pct": 15, "top_n": 20}).json()
    assert s["result"]["cells_treated"] == 20
    assert s["result"]["extreme_heat_cells_after"] <= s["result"]["extreme_heat_cells_before"]


def test_brief_html():
    r = client.get("/api/brief?city=delhi")
    assert r.status_code == 200 and "Drishti evidence brief" in r.text and "demo" in r.text.lower()


def test_land_watch_rupee_estimate():
    r = client.post("/api/land-watch", json={"aoi": "yamuna-yamunanagar"}).json()
    tot = r["summary"]["total_royalty_loss_inr"]
    assert tot["low"] <= tot["central"] <= tot["high"]
    r2 = client.post("/api/land-watch", json={"aoi": "yamuna-yamunanagar", "depth_m": 10}).json()
    assert r2["summary"]["total_royalty_loss_inr"]["central"] >= tot["central"]
    assert all(("value_estimate" in a) for a in r["alerts"])


def test_air_trace_health_emissions_and_what_if():
    body = {"city": "delhi", "hours_back": 48, "members": 27}
    d = client.post("/api/air-trace", json=body).json()
    assert d["summary"]["pm25_today_health"]["cigarettes_per_day"] >= 0
    assert d["summary"]["pm25_emitted_tonnes"]["low"] < d["summary"]["pm25_emitted_tonnes"]["high"]
    assert all("pm25_tonnes" in c for c in d["clusters"])
    assert len(d["pm25"]["health"]) == len(d["pm25"]["days"])
    labels = {c["label"]: 100 for c in d["clusters"]}
    r = client.post("/api/air-trace/what-if", json={**body, "arrival": d["arrival"], "reductions": labels})
    assert r.status_code == 200
    res = r.json()["result"]
    assert "provenance" in r.json()
    if res["reliable"]:
        assert res["delta_pm25"] <= 0
    else:
        assert res["delta_pm25"] is None
    z = client.post("/api/air-trace/what-if", json={**body, "arrival": d["arrival"], "reductions": {}}).json()
    assert z["result"]["influence_change_pct"] == 0
    bad = client.post("/api/air-trace/what-if", json={**body, "arrival": d["arrival"], "reductions": {"Nowhere": 50}})
    assert bad.status_code == 400
