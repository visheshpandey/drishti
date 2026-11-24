import numpy as np

from app.engines.monitor_gap import covered_mask, optimise


def _grid(n=40, step=0.005):
    lats = 28.0 + np.arange(n) * step
    lons = 77.0 + np.arange(n) * step
    return lats, lons


def test_greedy_picks_known_optimum_first():
    lats, lons = _grid()
    pop = np.zeros((40, 40))
    pm = np.full((40, 40), 100.0)
    pop[10:14, 10:14] = 50      # small blob
    pop[25:31, 25:31] = 500     # big blob (6x6 cells), the obvious first site
    r = optimise(pop, pm, lats, lons, monitors=[], k=2, radius_km=3.0)
    first = r["sites"][0]
    assert 25 <= np.argmin(abs(lats - first["lat"])) <= 31 and 25 <= np.argmin(abs(lons - first["lon"])) <= 31
    assert first["people_newly_covered"] >= 500 * 36 * 0.99
    assert r["coverage_after_pct"] > r["coverage_before_pct"]


def test_pm_weighting_changes_choice():
    lats, lons = _grid()
    pop = np.zeros((40, 40))
    pm = np.full((40, 40), 50.0)
    pop[5:9, 5:9] = 100
    pop[30:34, 30:34] = 100  # same people, but 5x worse air
    pm[30:34, 30:34] = 250.0
    r = optimise(pop, pm, lats, lons, monitors=[], k=1, radius_km=1.0)
    assert np.argmin(abs(lats - r["sites"][0]["lat"])) >= 28


def test_existing_monitor_covers_population():
    lats, lons = _grid()
    pop = np.ones((40, 40))
    m = covered_mask(lats, lons, [(lats[20], lons[20])], 1.0)
    assert m[20, 20] and not m[0, 0]
    r = optimise(pop, np.full((40, 40), 80.0), lats, lons, [(lats[20], lons[20])], k=3, radius_km=1.0)
    assert 0 < r["coverage_before_pct"] < r["coverage_after_pct"] <= 100
    g = [s["people_newly_covered"] for s in r["sites"]]
    assert g == sorted(g, reverse=True)  # greedy gains never increase


def test_north_to_south_rows_work():
    lats, lons = _grid()
    lats = lats[::-1]
    pop = np.zeros((40, 40))
    pop[5:9, 30:34] = 100
    r = optimise(pop, np.full((40, 40), 90.0), lats, lons, [], k=1, radius_km=1.0)
    s = r["sites"][0]
    assert abs(s["lat"] - lats[7]) < 0.01 and abs(s["lon"] - lons[32]) < 0.01
