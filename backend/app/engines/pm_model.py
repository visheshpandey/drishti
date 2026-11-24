"""District PM2.5 model: HistGradientBoosting on log1p(PM2.5) + two quantile models for an 80% interval,
validated with spatial block CV against the "CAMS alone" baseline. Pure scikit-learn, no I/O except joblib helpers.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

from .pm_features import FEATURES, block_groups

PARAMS = dict(max_iter=250, learning_rate=0.06, max_leaf_nodes=24, min_samples_leaf=30, l2_regularization=1.0,
              random_state=0)
LIMITATIONS = [
    "Stations are mostly urban; predictions for rural districts are extrapolations and carry larger errors.",
    "District value = model estimate at the district centroid, not an area average of the district.",
    "CAMS is ~40 km resolution; sharp local sources (kilns, industry) are not resolved.",
    "Boundaries are Census-2011 districts (641); newer districts are merged into their parents.",
    "Spatial CV holds out 1x1 degree blocks; true performance in regions with no stations may still be lower.",
]


def metrics(y: np.ndarray, p: np.ndarray) -> dict[str, float]:
    err = p - y
    ss_res = float(np.sum(err ** 2))
    ss_tot = float(np.sum((y - y.mean()) ** 2)) or 1e-12
    return {"r2": round(1 - ss_res / ss_tot, 3), "rmse": round(float(np.sqrt(np.mean(err ** 2))), 2),
            "mae": round(float(np.mean(np.abs(err))), 2), "bias": round(float(np.mean(err)), 2)}


# smaller, faster settings used by the offline demo pipeline (must finish in < 30 s on a laptop)
FAST_PARAMS = dict(PARAMS, max_iter=60, learning_rate=0.14, max_leaf_nodes=16, min_samples_leaf=40)


def _hgb(params: dict, **kw):
    from sklearn.ensemble import HistGradientBoostingRegressor
    return HistGradientBoostingRegressor(**{**params, **kw})


def _fit_trio(X: np.ndarray, y: np.ndarray, params: dict):
    ly = np.log1p(y)
    return (_hgb(params).fit(X, ly), _hgb(params, loss="quantile", quantile=0.1).fit(X, ly),
            _hgb(params, loss="quantile", quantile=0.9).fit(X, ly))


def predict_trio(trio, X: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    mean, q10, q90 = (np.expm1(m.predict(X)) for m in trio)
    mean = np.clip(mean, 1.0, None)
    lo = np.minimum(np.clip(q10, 0.5, None), mean)
    hi = np.maximum(q90, mean)
    return mean, lo, hi


def spatial_cv(X: np.ndarray, y: np.ndarray, groups: np.ndarray, params: dict, n_splits: int = 5) -> dict[str, Any]:
    """GroupKFold over 1x1 degree blocks: no station (and no neighbour within a block) is in both train and test."""
    from sklearn.model_selection import GroupKFold

    cams = X[:, FEATURES.index("cams_pm25")]
    oof = np.zeros_like(y)
    lo = np.zeros_like(y)
    hi = np.zeros_like(y)
    cams_cal = np.zeros_like(y)
    for tr, te in GroupKFold(n_splits=n_splits).split(X, y, groups):
        trio = _fit_trio(X[tr], y[tr], params)
        oof[te], lo[te], hi[te] = predict_trio(trio, X[te])
        a, b = np.polyfit(cams[tr], y[tr], 1)  # stronger baseline: CAMS linearly recalibrated on the train folds
        cams_cal[te] = np.clip(a * cams[te] + b, 1.0, None)
    return {
        "model": metrics(y, oof),
        "cams_raw": metrics(y, cams),
        "cams_recalibrated": metrics(y, cams_cal),
        "interval_80_coverage": round(float(np.mean((y >= lo) & (y <= hi))), 3),
        "interval_80_mean_width": round(float(np.mean(hi - lo)), 1),
        "n_folds": n_splits,
    }


def train(X: np.ndarray, y: np.ndarray, lat: np.ndarray, lon: np.ndarray, *, data_kind: str, dates: tuple[str, str],
          n_stations: int, sources: list[str], extra_notes: list[str] | None = None,
          params: dict | None = None) -> dict[str, Any]:
    """Run spatial CV, fit the final models on everything, return {'trio', 'card'}."""
    params = params or PARAMS
    groups = block_groups(lat, lon, 1.0)
    cv = spatial_cv(X, y, groups, params)
    trio = _fit_trio(X, y, params)
    m, c = cv["model"], cv["cams_raw"]
    beats = m["rmse"] < c["rmse"] and m["r2"] > c["r2"]
    if data_kind == "demo":
        verdict = ("DEMO / SYNTHETIC: these metrics come from a simulated station network and a simulated, "
                   "deliberately biased CAMS-like field. They show the pipeline works; they say NOTHING about real accuracy.")
    elif beats:
        verdict = f"Model beats raw CAMS in spatial CV (RMSE {m['rmse']} vs {c['rmse']} ug/m3)."
    else:
        verdict = (f"Model does NOT beat raw CAMS in spatial CV (RMSE {m['rmse']} vs {c['rmse']} ug/m3). "
                   "Do not rely on it over CAMS.")
    card = {
        "data_kind": data_kind,  # "demo" (synthetic) or "real"
        "label": "DEMO (synthetic data, not real accuracy)" if data_kind == "demo" else "Real data run",
        "verdict": verdict,
        "beats_cams_baseline": bool(beats),
        "validation": {"design": "GroupKFold(5), groups = 1x1 degree cells of the station", **cv},
        "benchmark": {"name": "Stanford 10 km India PM2.5 dataset, spatial-CV R2", "r2": 0.67,
                      "url": "https://zenodo.org/records/13694585",
                      "note": "Different method, period and validation; shown only for orientation."},
        "features": FEATURES,
        "target": "daily mean PM2.5 (ug/m3), modelled as log1p",
        "algorithm": "HistGradientBoostingRegressor (mean) + 2 quantile regressors (alpha 0.1, 0.9)",
        "hyperparameters": params,
        "training_dates": {"start": dates[0], "end": dates[1]},
        "n_stations": int(n_stations),
        "n_samples": int(len(y)),
        "n_spatial_blocks": int(len(np.unique(groups))),
        "data_sources": sources,
        "limitations": LIMITATIONS + (extra_notes or []),
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    return {"trio": trio, "card": card, "features": FEATURES}


def save(bundle: dict, model_path: Path, card_path: Path) -> None:
    import json

    import joblib

    model_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump({"trio": bundle["trio"], "features": bundle["features"]}, model_path)
    card_path.write_text(json.dumps(bundle["card"], indent=2), encoding="utf-8")


def load(model_path: Path, card_path: Path) -> dict | None:
    import json

    import joblib

    if not (model_path.exists() and card_path.exists()):
        return None
    b = joblib.load(model_path)
    if b.get("features") != FEATURES:
        return None  # stale model from an older feature list
    return {"trio": b["trio"], "features": b["features"], "card": json.loads(card_path.read_text(encoding="utf-8"))}
