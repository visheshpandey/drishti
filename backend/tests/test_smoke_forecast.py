"""Forward trajectories + smoke-forecast puff model + /api/smoke-forecast (demo mode)."""
import numpy as np
from fastapi.testclient import TestClient

from app.engines import smoke_forecast as sf
from app.engines.trajectory import WindField, advect_many, forward_ensemble, forward_trajectory
from app.geo import haversine_km
from app.main import app


def uniform_wind(speed=10.0, direction=270.0, hours=80, lat0=28.0):
    lats = np.arange(lat0 - 2, lat0 + 2.01, 0.5)
    lons = np.arange(70.0, 82.01, 0.5)
    t = np.arange(hours, dtype=float)
    spd = np.full((hours, len(lats), len(lons)), speed)
    drc = np.full_like(spd, direction)
    return WindField.from_speed_dir(t, lats, lons, spd, drc)


def test_forward_trajectory_uniform_westerly():
    w = uniform_wind(10, 270)  # wind FROM the west -> parcel moves east
    tr = forward_trajectory(w, 28.0, 72.0, 0.0, 24)
    d = haversine_km(28.0, 72.0, tr.lat[-1], tr.lon[-1])
    assert abs(d - 240) < 6
    assert tr.lon[-1] > tr.lon[0] and abs(tr.lat[-1] - tr.lat[0]) < 0.05


def test_forward_ensemble_size_and_spread():
    w = uniform_wind()
    ens = forward_ensemble(w, 28.0, 72.0, 0.0, 12)
    assert len(ens) == 27
    ends = np.array([t.lon[-1] for t in ens])
    assert ends.std() > 0  # perturbed speeds give spread


def test_advect_many_matches_scalar():
    w = uniform_wind(12, 300)
    la, lo = advect_many(w, np.array([28.0]), np.array([72.0]), np.array([0.0]), np.arange(0, 25.0))
    ref = forward_trajectory(w, 28.0, 72.0, 0.0, 24, substeps=2)
    assert abs(la[0, -1] - ref.lat[-1]) < 0.02 and abs(lo[0, -1] - ref.lon[-1]) < 0.02


def test_diurnal_weights():
    w = sf.diurnal_weights()
    assert abs(w.sum() - 1) < 1e-9
    assert 13 <= int(np.argmax(w)) <= 16


def test_group_sources_sums_frp():
    s = sf.group_sources([(30.01, 75.01, 5.0), (30.02, 75.02, 7.0), (31.5, 74.0, 3.0)])
    assert len(s) == 2 and abs(s.strength.sum() - 15.0) < 1e-9 and s.strength[0] == 12.0


def test_puff_reaches_city_downwind_at_right_time():
    w = uniform_wind(10, 270)
    src = sf.Sources(np.array([28.0]), np.array([72.0]), np.array([100.0]))
    # city ~ 120 km east of the source -> arrival ~ 12 h after release
    lon_c = 72.0 + 120 / (111.2 * np.cos(np.radians(28.0)))
    city = sf.CityPoint("c", 28.0, lon_c)
    off = sf.CityPoint("off", 31.5, 72.0)  # upwind-ish, north of the plume
    res = sf.simulate(w, src, [city, off], 0.0, 48)
    idx = res["index"]["c"]
    assert idx.max() > 0
    assert idx.max() > 50 * res["index"]["off"].max()
    # earliest release is hour 0; peak is a weighted mix of releases, so it lies within the release window + transit
    assert 8 <= int(np.argmax(idx)) <= 36


def test_no_sources_gives_zero_index():
    w = uniform_wind()
    res = sf.simulate(w, sf.group_sources([]), [sf.CityPoint("c", 28.0, 75.0)], 0.0, 24)
    assert res["index"]["c"].sum() == 0


def test_shallow_boundary_layer_concentrates_smoke():
    w = uniform_wind(10, 270)
    src = sf.Sources(np.array([28.0]), np.array([74.0]), np.array([100.0]))
    city = sf.CityPoint("c", 28.0, 75.0)
    shape = (len(w.times_h), len(w.lats), len(w.lons))
    lo = sf.simulate(w, src, [city], 0.0, 36, blh=np.full(shape, 250.0))["index"]["c"].max()
    hi = sf.simulate(w, src, [city], 0.0, 36, blh=np.full(shape, 2500.0))["index"]["c"].max()
    assert lo > 5 * hi


def test_risk_bands():
    assert sf.risk_band(10, 100) == "low"
    assert sf.risk_band(30, 100) == "moderate"
    assert sf.risk_band(61, 100) == "high"
    assert sf.risk_band(5, None) == "unrated"


client = TestClient(app)


def test_smoke_forecast_endpoint_demo():
    r = client.post("/api/smoke-forecast", json={"hours_ahead": 48, "cities": ["delhi", "ludhiana", "patna"]})
    assert r.status_code == 200, r.text
    d = r.json()
    assert {c["id"] for c in d["cities"]} == {"delhi", "ludhiana", "patna"}
    c = d["cities"][0]
    assert len(c["series"]) == 49 and "index" in c["series"][0]
    assert c["peak_risk"] in {"low", "moderate", "high", "unrated"}
    assert len(d["puffs_by_hour"]) == 49
    assert d["assumptions"] and d["provenance"]["mode"] == "demo"
    assert d["provenance"]["notes"]


def test_smoke_forecast_24h_and_unknown_city():
    r = client.post("/api/smoke-forecast", json={"hours_ahead": 24, "cities": ["delhi"]})
    assert r.status_code == 200 and len(r.json()["cities"][0]["series"]) == 25
    assert client.post("/api/smoke-forecast", json={"cities": ["atlantis"]}).status_code == 404
    assert client.post("/api/smoke-forecast", json={"hours_ahead": 30}).status_code == 422
