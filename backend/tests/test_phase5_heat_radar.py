"""Phase 5 (#11 heat vulnerability, #12 cool roofs, #9 Sentinel-1 fusion): engine tests on synthetic data + API."""
import numpy as np
from fastapi.testclient import TestClient

from app.engines import heat_vulnerability as hv
from app.engines import sar_change as sc
from app.main import app

client = TestClient(app)


def test_liang_albedo_known_values():
    # all-bands reflectance r gives r * (0.356+0.130+0.373+0.085+0.072) - 0.0018 = 1.016 r - 0.0018
    a = hv.liang_albedo(*(np.full(3, 0.25) for _ in range(5)))
    assert np.allclose(a, 1.016 * 0.25 - 0.0018)


def test_hvi_minmax_and_mean():
    lst = np.array([[30.0, 40.0], [35.0, np.nan]])
    pop = np.array([[0.0, 100.0], [50.0, 10.0]])
    fvc = np.array([[1.0, 0.0], [0.5, 0.2]])
    out = hv.hvi(lst, pop, fvc)
    assert np.isclose(out["index"][0, 1], 1.0) and np.isclose(out["index"][0, 0], 0.0)
    assert np.isnan(out["index"][1, 1])
    assert np.isclose(out["index"][1, 0], (0.5 + 0.5 + 0.5) / 3)


def test_albedo_fit_recovers_coefficient_and_roof_delta():
    rng = np.random.default_rng(1)
    ndvi = rng.uniform(0.1, 0.6, (80, 80))
    alb = rng.uniform(0.1, 0.35, (80, 80))
    from app.engines.indices import fvc_from_ndvi
    lst = 45 - 8 * fvc_from_ndvi(ndvi) - 12 * alb + rng.normal(0, 0.1, (80, 80))
    m = hv.fit_albedo_model(lst, ndvi, alb)
    assert abs(m["cooling_c_per_unit_albedo"] + 12) < 0.5 and m["usable"]
    sel = np.ones((2, 2), bool)
    d, painted = hv.cool_roof_delta(np.full((2, 2), 0.2), np.full((2, 2), 0.5), -12.0, 100, sel)
    assert np.allclose(d, -12 * 0.5 * (0.6 - 0.2)) and np.allclose(painted, 0.5)
    d0, _ = hv.cool_roof_delta(np.full((2, 2), 0.2), np.full((2, 2), 0.5), +3.0, 100, sel)
    assert (d0 == 0).all()  # non-physical fit -> scenario disabled


def test_sar_pit_detected_and_fusion_flags():
    from app.engines.land_watch import Grid
    H = W = 60
    bb = (77.0, 30.0, 77.01, 30.01)
    rng = np.random.default_rng(0)
    vv0 = -13 + rng.normal(0, .3, (H, W)); vh0 = -20 + rng.normal(0, .3, (H, W))
    vv0[:, 5:10] = -22  # river
    vv1, vh1 = vv0.copy(), vh0.copy()
    vv1[20:35, 12:25] = -23  # new water pit beside the river
    g = Grid(bb, (H, W), 10.0)
    out = sc.detect_sar(sc.SarScene(vv0, vh0), sc.SarScene(vv1, vh1), g, 0.1)
    assert [a["kind"] for a in out["alerts"]] == ["riverbed_mining"]
    optical = [{"id": "O1", "lat": out["alerts"][0]["lat"], "lon": out["alerts"][0]["lon"], "area_ha": 1.0,
                "confidence": 0.5, "evidence": {}}, {"id": "O2", "lat": 31, "lon": 78, "area_ha": 1.0,
                                                      "confidence": 0.5, "evidence": {}}]
    merged, _ = sc.fuse(optical, out["alerts"])
    assert merged[0]["detected_by"] == "both" and merged[1]["detected_by"] == "optical" and len(merged) == 2


def test_vulnerability_endpoint():
    d = client.post("/api/city-lens/vulnerability", json={"city": "delhi"}).json()
    assert len(d["top"]) == 20 and d["top"][0]["hvi"] >= d["top"][-1]["hvi"]
    assert set(d["top"][0]["components"]) == {"lst", "pop_density", "no_canopy"}
    assert all(0 <= f["properties"]["hvi"] <= 1 for f in d["cells"]["features"])


def test_simulator_cool_roofs_and_vulnerable_target():
    base = client.post("/api/city-lens/simulate", json={"city": "delhi", "top_n": 20}).json()["result"]
    roofs = client.post("/api/city-lens/simulate", json={"city": "delhi", "top_n": 20, "cool_roof_pct": 50,
                                                          "target": "vulnerable"}).json()["result"]
    assert base["components"]["roofs_mean_c"] == 0
    assert roofs["components"]["roofs_mean_c"] < 0 and roofs["components"]["roof_area_painted_ha"] > 0


def test_land_watch_radar_and_fusion_modes():
    r = client.post("/api/land-watch", json={"sensor": "radar"}).json()
    assert r["summary"]["sensor_used"] == "radar" and r["alerts"]
    assert all(a["detected_by"] == "radar" for a in r["alerts"])
    f = client.post("/api/land-watch", json={"sensor": "fusion"}).json()
    assert f["summary"]["detected_by_counts"]["both"] >= 3
    assert client.post("/api/land-watch", json={}).json()["summary"]["sensor_used"] == "optical"
