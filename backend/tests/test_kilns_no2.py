"""Brick kilns on the air path (#8) and Sentinel-5P NO2 (#10): engines on synthetic data + API in demo mode."""
import numpy as np
from fastapi.testclient import TestClient

from app.demo import no2_synthetic
from app.engines import kilns as k
from app.engines import no2
from app.engines.trajectory import Trajectory
from app.main import app

client = TestClient(app)


def _traj():
    age = np.arange(0, 49, 1.0)
    return [Trajectory(member=0, age_h=age, lat=np.full_like(age, 28.0), lon=77.0 - 0.05 * age)]  # parcels from the west


def _kiln_set(pts, types=None):
    pts = np.array(pts, float)
    n = len(pts)
    return k.KilnSet(pts[:, 0], pts[:, 1], np.array(types or ["FCBK"] * n, dtype=object),
                     np.array(["D"] * n, dtype=object), np.array(["S"] * n, dtype=object), "test")


def test_kiln_scoring_on_and_off_path():
    tr = _traj()
    ks = _kiln_set([(28.0, 76.0), (28.05, 75.0), (31.0, 76.0), (28.0, 90.0)])
    res = k.score(ks, tr)
    assert res["hit_rate"][0] == 1 and res["hit_rate"][1] == 1  # on the corridor
    assert res["hit_rate"][2] == 0 and res["hit_rate"][3] == 0  # 330 km north / far east
    out = k.summarize(ks, res, month=12)
    assert out["kilns_on_path"] == 2 and out["season_active"] is True
    assert "pm25_share" not in out and "share_pct" not in str(out["top_districts"])
    assert k.summarize(ks, res, month=8)["season_active"] is False


def test_zigzag_factor_lowers_weighted_count():
    tr = _traj()
    a = k.summarize(_kiln_set([(28.0, 76.0)] * 1, ["FCBK"]), k.score(_kiln_set([(28.0, 76.0)]), tr), 12)
    ks = _kiln_set([(28.0, 76.0)], ["Zigzag"])
    b = k.summarize(ks, k.score(ks, tr), 12)
    assert b["top_districts"][0]["weighted_kilns"] < a["top_districts"][0]["weighted_kilns"]


def test_air_trace_has_kilns_block():
    d = client.post("/api/air-trace", json={"city": "delhi", "hours_back": 48, "members": 9}).json()
    kl = d["kilns"]
    assert kl["available"] and kl["kilns_on_path"] >= 0 and "caveat" in kl
    assert "not a share of PM2.5" in kl["caveat"]


def test_no2_binning_and_hotspot_with_plant():
    bbox = (77.0, 27.0, 79.0, 29.0)
    rows, cols = no2.grid_shape(bbox)
    rng = np.random.default_rng(0)
    lat = rng.uniform(27, 29, 60000)
    lon = rng.uniform(77, 79, 60000)
    val = 5 + 60 * np.exp(-((lat - 28.0) ** 2 + (lon - 78.0) ** 2) / (2 * 0.1 ** 2))
    qa = np.where(rng.random(60000) < 0.2, 0.3, 0.9)  # 20% low-quality pixels must be dropped
    tot, cnt = no2.bin_orbit(lat, lon, val, qa, bbox)
    assert abs(cnt.sum() - (qa >= 0.75).sum()) < 5
    f = no2.mean_field(tot, cnt)
    plants = [{"name": "TestPlant", "fuel": "Coal", "capacity_mw": 500.0, "lat": 28.05, "lon": 78.02},
              {"name": "FarPlant", "fuel": "Gas", "capacity_mw": 10.0, "lat": 27.2, "lon": 77.2}]
    hs = no2.hotspots(f, bbox, plants=plants)
    assert hs and abs(hs[0]["lat"] - 28.0) < 0.1 and abs(hs[0]["lon"] - 78.0) < 0.1
    assert hs[0]["plant"]["name"] == "TestPlant" and hs[0]["plant"]["distance_km"] < 15
    assert no2.nearest_plant(28.0, 78.0, plants[1:]) is None


def test_no2_png_and_demo_field():
    f, _ = no2_synthetic.demo_no2_mean((76.0, 27.0, 79.0, 30.0))
    img = no2.colorize(f, 40)
    assert img.shape == (*f.shape, 4) and img.dtype == np.uint8


def test_no2_endpoint_demo():
    r = client.get("/api/no2", params={"bbox": "68,6.5,97.5,37.1", "days": 14})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["image"].startswith("data:image/png;base64,") and d["hotspots"]
    assert d["provenance"]["mode"] == "demo" and d["provenance"]["notes"]
    assert client.get("/api/no2", params={"bbox": "1,2,3"}).status_code == 400
    assert client.get("/api/no2", params={"bbox": "0,0,100,60"}).status_code == 400
