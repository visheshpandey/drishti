from datetime import date

import numpy as np

from app.engines.pm_features import FEATURES, bearing_deg, block_groups, make_matrix, upwind_fire_load


def test_bearing_cardinal():
    assert abs(bearing_deg(28, 77, 29, 77) - 0) < 0.5
    assert abs(bearing_deg(28, 77, 28, 78) - 90) < 1.0


def test_upwind_fire_counts_downwind_does_not():
    # fire ~100 km north; wind blowing FROM the north (0 deg) carries its smoke to us
    fl, fo, fr = np.array([28.9]), np.array([77.0]), np.array([100.0])
    up = upwind_fire_load(28.0, 77.0, 0.0, fl, fo, fr)
    down = upwind_fire_load(28.0, 77.0, 180.0, fl, fo, fr)
    cross = upwind_fire_load(28.0, 77.0, 90.0, fl, fo, fr)
    assert up > 0.5 and down == 0.0 and cross < 1e-6


def test_fire_load_decays_with_distance_and_radius():
    fr = np.array([100.0])
    near = upwind_fire_load(28.0, 77.0, 0.0, np.array([28.5]), np.array([77.0]), fr)
    far = upwind_fire_load(28.0, 77.0, 0.0, np.array([30.5]), np.array([77.0]), fr)
    beyond = upwind_fire_load(28.0, 77.0, 0.0, np.array([33.0]), np.array([77.0]), fr)
    assert near > far > 0 and beyond == 0.0


def test_matrix_and_groups():
    X = make_matrix([50], [20], [60], [8], [700], [100], [1.0], [28.0], [77.0], [date(2026, 11, 1)])
    assert X.shape == (1, len(FEATURES))
    g = block_groups(np.array([28.1, 28.9, 29.1]), np.array([77.2, 77.8, 77.5]))
    assert g[0] == g[1] != g[2]
