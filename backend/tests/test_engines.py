"""Unit tests with hand-built inputs whose correct answer is known."""
import numpy as np
import pytest

from app.engines import air_trace as at
from app.engines import city_lens as cl
from app.engines import land_watch as lw
from app.engines.indices import bsi, fvc_from_ndvi, ndvi, otsu_threshold
from app.engines.trajectory import WindField, back_trajectory, ensemble
from app.geo import haversine_km, point_in_polygon, wind_to_uv


# ---------------- geo ----------------
def test_haversine_delhi_to_bathinda():
    # Delhi (28.61, 77.21) to Bathinda (30.21, 74.95) is ~ 280 km
    assert 270 < float(haversine_km(28.61, 77.21, 30.21, 74.95)) < 290


def test_wind_from_west_blows_east():
    u, v = wind_to_uv(np.array(10.0), np.array(270.0))
    assert u == pytest.approx(10.0) and abs(v) < 1e-9


def test_point_in_polygon():
    ring = [[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]
    assert point_in_polygon(0.5, 0.5, ring)
    assert not point_in_polygon(1.5, 0.5, ring)


# ---------------- trajectories ----------------
def _uniform_wind(speed=10.0, direction=270.0, hours=60):
    lats, lons = np.arange(25, 33, 0.5), np.arange(72, 80, 0.5)
    t = np.arange(hours, dtype=float)
    shape = (len(t), len(lats), len(lons))
    return WindField.from_speed_dir(t, lats, lons, np.full(shape, speed), np.full(shape, direction))


def test_back_trajectory_goes_upwind_at_wind_speed():
    w = _uniform_wind(10.0, 270.0)  # westerly: air came from the west
    tr = back_trajectory(w, 28.6, 77.2, t_arrival_h=50, hours_back=24)
    assert tr.lon[-1] < tr.lon[0]  # started west of the city
    dist = float(haversine_km(tr.lat[0], tr.lon[0], tr.lat[-1], tr.lon[-1]))
    assert dist == pytest.approx(240, rel=0.02)
    assert abs(tr.lat[-1] - tr.lat[0]) < 0.01


def test_ensemble_size_and_spread():
    w = _uniform_wind()
    trajs = ensemble(w, 28.6, 77.2, 50, 24, members=27)
    assert len(trajs) == 27
    ends = np.array([[t.lat[-1], t.lon[-1]] for t in trajs])
    assert ends[:, 0].std() > 0.01  # perturbations actually spread the members


# ---------------- attribution ----------------
def test_upwind_fire_beats_crosswind_fire():
    w = _uniform_wind(10.0, 270.0)
    trajs = ensemble(w, 28.6, 77.2, 50, 36, members=9)
    upwind = at.Fire(28.6, 77.2 - 2.2, age_h=21, frp=10)  # ~215 km west, on the path at ~21 h
    crosswind = at.Fire(30.6, 77.2 - 2.2, age_h=21, frp=10)  # 220 km north of the path
    res = at.attribute([upwind, crosswind], trajs)
    assert res["per_fire"][0] > 50 * res["per_fire"][1]
    assert res["hit_rate"][0] > 0.5 and res["hit_rate"][1] == 0


def test_timing_window_matters():
    w = _uniform_wind(10.0, 270.0)
    trajs = ensemble(w, 28.6, 77.2, 50, 36, members=9)
    on_time = at.Fire(28.6, 77.2 - 2.2, age_h=21, frp=10)
    too_late = at.Fire(28.6, 77.2 - 2.2, age_h=5, frp=10)  # burned after the parcel had passed
    res = at.attribute([on_time, too_late], trajs)
    assert res["per_fire"][0] > 10 * res["per_fire"][1]


def test_fire_share_recovers_known_coefficient():
    rng = np.random.default_rng(1)
    fii = rng.uniform(0, 100, 10)
    pm = 120 + 0.8 * fii + rng.normal(0, 3, 10)
    out = at.estimate_fire_share(list(fii), list(pm))
    assert out["reliable"] and out["ugm3_per_unit_fii"] == pytest.approx(0.8, abs=0.1)


def test_fire_share_refuses_weak_link():
    rng = np.random.default_rng(2)
    out = at.estimate_fire_share(list(rng.uniform(0, 100, 8)), list(rng.uniform(100, 300, 8)))
    assert out["reliable"] is False and out["reason"]


# ---------------- indices / land watch ----------------
def test_indices_signs():
    assert ndvi(np.array(0.4), np.array(0.05)) > 0.7  # vegetation
    assert bsi(np.array(0.1), np.array(0.2), np.array(0.22), np.array(0.33)) > 0  # bare soil
    assert fvc_from_ndvi(np.array(0.9)) == 1 and fvc_from_ndvi(np.array(0.1)) == 0


def test_otsu_splits_bimodal():
    rng = np.random.default_rng(0)
    v = np.concatenate([rng.normal(0, 1, 5000), rng.normal(10, 1, 5000)])
    assert 3 < otsu_threshold(v) < 7


def _scene(h, w, spectrum):
    return lw.Scene(*[np.full((h, w), b, float) for b in spectrum])


def test_land_watch_finds_clearing_and_respects_lease():
    h = w = 120
    forest = (0.03, 0.06, 0.035, 0.38, 0.18, 0.08)
    soil = (0.10, 0.14, 0.18, 0.22, 0.32, 0.27)
    rng = np.random.default_rng(0)
    before = _scene(h, w, forest)
    after = _scene(h, w, forest)
    for s in (before, after):
        for k in ("blue", "green", "red", "nir", "swir1", "swir2"):
            setattr(s, k, getattr(s, k) * (1 + rng.normal(0, 0.02, (h, w))))
    for i, k in enumerate(("blue", "green", "red", "nir", "swir1", "swir2")):
        getattr(after, k)[40:70, 40:80] = soil[i]
    grid = lw.Grid((77.0, 30.0, 77.0125, 30.0108), (h, w), 10.0)
    out = lw.detect(before, after, grid, min_patch_ha=0.3)
    defo = [a for a in out["alerts"] if a["kind"] == "deforestation"]
    assert len(defo) == 1
    assert defo[0]["area_ha"] == pytest.approx(30 * 40 * 0.01, rel=0.1)  # 1200 px * 0.01 ha
    assert defo[0]["priority"] == "high"

    # same clearing, but inside a legal lease -> low priority
    lat, lon = defo[0]["lat"], defo[0]["lon"]
    lease = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {}, "geometry": {
        "type": "Polygon", "coordinates": [[[lon - .01, lat - .01], [lon + .01, lat - .01], [lon + .01, lat + .01],
                                            [lon - .01, lat + .01], [lon - .01, lat - .01]]]}}]}
    out2 = lw.detect(before, after, grid, 0.3, lease)
    assert out2["alerts"][0]["inside_lease"] is True and out2["alerts"][0]["priority"] == "low"


def test_land_watch_no_change_no_alerts():
    s = _scene(60, 60, (0.05, 0.09, 0.07, 0.30, 0.22, 0.13))
    rng = np.random.default_rng(3)
    for k in ("blue", "green", "red", "nir", "swir1", "swir2"):
        setattr(s, k, getattr(s, k) * (1 + rng.normal(0, 0.01, (60, 60))))
    out = lw.detect(s, s, lw.Grid((0, 0, 0.0054, 0.0054), (60, 60), 10.0))
    assert out["alerts"] == []


# ---------------- city lens ----------------
def test_cooling_fit_recovers_slope():
    rng = np.random.default_rng(0)
    nd = rng.uniform(0.1, 0.8, (200, 200))
    fvc = fvc_from_ndvi(nd)
    lst = 42 - 8 * fvc + rng.normal(0, 0.4, nd.shape)
    m = cl.fit_cooling(cl.HeatGrid((0, 0, 1, 1), lst, nd, 100.0))
    assert m["cooling_c_per_unit_fvc"] == pytest.approx(-8, abs=0.3)
    assert m["r2"] > 0.8


def test_gi_star_flags_hot_block():
    v = np.full((30, 30), 30.0) + np.random.default_rng(0).normal(0, 0.3, (30, 30))
    v[10:15, 10:15] += 6
    z = cl.getis_ord_gi_star(v)
    assert z[12, 12] > 1.96 and z[25, 25] < 1.96


def test_simulation_cools_only_targeted_cells():
    rng = np.random.default_rng(0)
    nd = rng.uniform(0.1, 0.8, (100, 100))
    lst = 42 - 8 * fvc_from_ndvi(nd)
    hg = cl.HeatGrid((0, 0, 1, 1), lst, nd, 100.0)
    model = cl.fit_cooling(hg)
    agg = cl.aggregate(hg, 500)
    delta, res = cl.simulate(agg, model, 10, "hottest", 5, [], 500)
    assert (delta < 0).sum() == 5 and res["cells_treated"] == 5
    assert res["mean_lst_cooling_treated_c"] > 0
    assert res["trees_needed_est"] > 0


def test_mining_value_punjab():
    from app.engines import mining_value as mv
    assert mv.tonnes(1.0, 3.0, 1.6) == 48000
    rate = mv.rates_for("punjab")
    e = mv.estimate(1.0, rate, 3.0)
    assert e["tonnes"] == 48000 and e["royalty_loss_inr"] == 4_128_000  # Rs 41,28,000
    assert rate["status"] == "unverified"


def test_mining_value_eligibility():
    from app.engines import mining_value as mv
    r = mv.rates_for("nowhere")
    assert r["status"] == "assumed"
    assert mv.value_alert({"kind": "deforestation", "area_ha": 1, "inside_lease": None}, r) is None
    assert mv.value_alert({"kind": "excavation", "area_ha": 1, "inside_lease": True}, r) is None
    v = mv.value_alert({"kind": "riverbed_mining", "area_ha": 1, "inside_lease": False}, r)
    assert v["low"]["tonnes"] == 24000 and v["high"]["tonnes"] == 96000
    assert mv.value_alert({"kind": "excavation", "area_ha": 1, "inside_lease": None}, r, depth_m=3)["low"]["tonnes"] == 48000


# ---- emissions (#13) and what-if (#2)
def test_emissions_one_fire_ten_mw():
    from app.engines import emissions as em
    assert em.dry_matter_kg(10, 3600) == pytest.approx(13248.0)
    assert em.pm25_kg(10, 3600) == pytest.approx(116.58, abs=0.05)
    r = em.pm25_tonnes_range(10)
    assert r["low"] < r["central"] < r["high"]
    assert r["central"] == pytest.approx(0.1166, abs=1e-3)


def _share(reliable=True):
    if not reliable:
        return {"reliable": False, "reason": "weak"}
    return {"reliable": True, "b1": 0.5, "today_fire_ugm3": 0.5 * 100.0}


def test_what_if_full_reduction_removes_fire_pm():
    pf = np.array([40.0, 60.0])
    r = at.what_if(pf, ["A", "B"], 100.0, _share(), {"A": 100, "B": 100}, 180.0)
    assert r["delta_pm25"] == pytest.approx(-50.0)
    assert r["pm25_after"] == pytest.approx(130.0)


def test_what_if_zero_and_partial():
    pf = np.array([40.0, 60.0])
    assert at.what_if(pf, ["A", "B"], 100.0, _share(), {}, 180.0)["delta_pm25"] == 0
    r = at.what_if(pf, ["A", "B"], 100.0, _share(), {"B": 50}, 180.0)
    assert r["influence_change_pct"] == pytest.approx(-30.0)
    assert r["delta_pm25"] == pytest.approx(-15.0)


def test_what_if_unreliable_gives_no_pm_numbers():
    r = at.what_if(np.array([1.0]), ["A"], 10.0, _share(False), {"A": 100}, 150.0)
    assert r["delta_pm25"] is None and r["pm25_after"] is None
    assert r["influence_change_pct"] == -100.0 and r["reason"]
