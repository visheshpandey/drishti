"""PM2.5 map + monitor-gap in demo mode (offline)."""
import time

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_pm_map_demo():
    t0 = time.time()
    r = client.get("/api/pm-map?date=2026-11-20")
    assert r.status_code == 200, r.text
    d = r.json()
    assert time.time() - t0 < 60  # includes training the demo model once (<30 s on a laptop)
    feats = d["districts"]["features"]
    assert len(feats) > 600
    p = feats[0]["properties"]
    for k in ("pm25", "p10", "p90", "cigarettes_per_day", "naqi_category", "has_monitor", "n_monitors"):
        assert k in p
    assert all(f["properties"]["p10"] <= f["properties"]["pm25"] <= f["properties"]["p90"] for f in feats)
    assert 0 < d["summary"]["pct_without_monitor"] < 100
    # demo numbers are always labelled as such
    assert d["provenance"]["mode"] == "demo" and d["provenance"]["notes"]
    assert d["is_demo_model"] is True and d["model_card"]["data_kind"] == "demo"
    assert "DEMO" in d["model_card"]["label"]
    v = d["model_card"]["validation"]
    assert v["model"]["rmse"] < v["cams_raw"]["rmse"]  # the synthetic CAMS is deliberately biased


def test_pm_map_bad_date():
    assert client.get("/api/pm-map?date=2999-01-01").status_code == 422
    assert client.get("/api/pm-map?date=nope").status_code == 422


def test_monitor_gap_demo():
    r = client.post("/api/monitor-gap", json={"city": "delhi", "k": 5, "radius_km": 2})
    assert r.status_code == 200, r.text
    d = r.json()
    assert len(d["sites"]) == 5
    assert d["coverage_after_pct"] > d["coverage_before_pct"]
    assert d["people_newly_covered"] == sum(s["people_newly_covered"] for s in d["sites"])
    assert d["provenance"]["mode"] in ("demo", "mixed") and d["provenance"]["notes"]
    assert d["uncovered"]["features"]
    assert client.post("/api/monitor-gap", json={"city": "atlantis"}).status_code == 404
    assert client.post("/api/monitor-gap", json={"city": "delhi", "radius_km": 50}).status_code == 422


def test_demo_pipeline_under_30s():
    from app.services import pm_service

    t0 = time.time()
    b = pm_service.train_demo(save=False)
    assert time.time() - t0 < 30
    assert b["card"]["data_kind"] == "demo" and "NOTHING about real accuracy" in b["card"]["verdict"]
