"""Show-up probability model: synthetic training data, training and inference.

The "true" behaviour used to synthesise history (``ground_truth_logit``) is a
plausible hand-written model of donor behaviour with non-linear effects
(night-time drop-off, fatigue, steep distance decay beyond ~15 km). A
GradientBoostingClassifier is trained on samples drawn from it, and the same
function is used as a fallback if no trained model file exists yet.
"""
from __future__ import annotations

import json
import logging
import math
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
from django.conf import settings

from .features import FEATURES, to_row

log = logging.getLogger("bloodbridge")

MODEL_FILE = "show_up_model.joblib"
METRICS_FILE = "metrics.json"


def _artifact_dir() -> Path:
    path = Path(settings.ML_ARTIFACT_DIR)
    path.mkdir(parents=True, exist_ok=True)
    return path


def ground_truth_logit(f: dict[str, float]) -> float:
    """Hand-built model of real-world donor behaviour used to generate synthetic history."""
    z = -0.6
    z += 3.4 * (f["past_response_rate"] - 0.5)
    z -= 0.085 * f["distance_km"]
    z -= 0.06 * max(f["distance_km"] - 15.0, 0.0)          # steep decay beyond 15 km
    z -= 0.012 * max(f["eta_minutes"] - 25.0, 0.0)
    z += 0.85 * f["is_within_availability_window"]
    z -= 0.035 * f["avg_response_minutes"]
    z += {0.0: -0.25, 1.0: 0.2, 2.0: 0.75}[f["urgency"]]
    h = f["hour_of_day"]
    if h < 6 or h >= 23:
        z -= 1.0                                              # asleep
    elif 9 <= h <= 17:
        z -= 0.25                                             # at work
    d = f["days_since_last_paged"]
    if d < 2:
        z -= 0.9                                              # alert fatigue
    elif d < 7:
        z -= 0.35
    return z


def heuristic_probability(f: dict[str, float]) -> float:
    return 1.0 / (1.0 + math.exp(-ground_truth_logit(f)))


def generate_training_data(n: int = 30000, seed: int = 42) -> tuple[np.ndarray, np.ndarray]:
    """Synthesise ``n`` historical page→response records."""
    rng = np.random.default_rng(seed)
    dist = np.clip(rng.gamma(2.2, 3.2, n), 0.3, 45.0)
    hour = rng.integers(0, 24, n)
    speed = np.where((hour >= 8) & (hour <= 10) | (hour >= 17) & (hour <= 19), 13.0, np.where((hour < 6) | (hour >= 22), 30.0, 20.0))
    eta = dist * 1.4 / speed * 60 * rng.normal(1.0, 0.12, n)
    in_win = (rng.random(n) < 0.55).astype(float)
    rate = np.clip(rng.beta(2.2, 2.0, n), 0.02, 0.98)
    avg_min = np.clip(rng.normal(22 - 12 * rate, 5), 2, 60)
    days_since = np.where(rng.random(n) < 0.35, 90.0, rng.exponential(12, n).clip(0.05, 90))
    urgency = rng.choice([0.0, 1.0, 2.0], n, p=[0.3, 0.45, 0.25])

    X = np.column_stack([dist, eta, hour.astype(float), in_win, rate, avg_min, days_since, urgency])
    probs = np.array([heuristic_probability(dict(zip(FEATURES, row))) for row in X])
    y = (rng.random(n) < probs).astype(int)
    return X, y


def train(seed: int = 42, n: int = 30000, extra: tuple[np.ndarray, np.ndarray] | None = None) -> dict[str, Any]:
    """Train, evaluate and persist the model. Returns the metrics dict."""
    import joblib
    from sklearn.ensemble import GradientBoostingClassifier
    from sklearn.metrics import brier_score_loss, roc_auc_score
    from sklearn.model_selection import train_test_split

    X, y = generate_training_data(n, seed)
    n_real = 0
    if extra is not None and len(extra[0]):
        X, y = np.vstack([X, extra[0]]), np.concatenate([y, extra[1]])
        n_real = len(extra[0])
    X_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=0.25, random_state=seed, stratify=y)
    clf = GradientBoostingClassifier(n_estimators=220, max_depth=3, learning_rate=0.06, subsample=0.85, random_state=seed)
    clf.fit(X_tr, y_tr)
    p = clf.predict_proba(X_te)[:, 1]

    # Response rate by distance band, from the synthetic history (for the analytics page).
    bands = [(0, 3), (3, 6), (6, 10), (10, 15), (15, 25), (25, 50)]
    by_band = []
    for lo, hi in bands:
        mask = (X[:, 0] >= lo) & (X[:, 0] < hi)
        by_band.append({"band": f"{lo}–{hi} km", "rate": round(float(y[mask].mean()) if mask.any() else 0.0, 3), "n": int(mask.sum())})

    # Calibration: predicted vs observed in deciles.
    order = np.argsort(p)
    calib = []
    for chunk in np.array_split(order, 10):
        calib.append({"predicted": round(float(p[chunk].mean()), 3), "observed": round(float(y_te[chunk].mean()), 3)})

    metrics = {
        "roc_auc": round(float(roc_auc_score(y_te, p)), 4),
        "brier": round(float(brier_score_loss(y_te, p)), 4),
        "n_train": int(len(X_tr)),
        "n_test": int(len(X_te)),
        "n_real_outcomes": n_real,
        "base_rate": round(float(y.mean()), 4),
        "feature_importances": sorted(
            ({"feature": f, "importance": round(float(v), 4)} for f, v in zip(FEATURES, clf.feature_importances_)),
            key=lambda d: -d["importance"],
        ),
        "response_by_distance": by_band,
        "calibration": calib,
        "model": "GradientBoostingClassifier(n_estimators=220, max_depth=3, learning_rate=0.06)",
        "seed": seed,
    }
    out = _artifact_dir()
    joblib.dump(clf, out / MODEL_FILE)
    (out / METRICS_FILE).write_text(json.dumps(metrics, indent=2))
    load_model.cache_clear()
    return metrics


@lru_cache(maxsize=1)
def load_model():
    """Load the persisted classifier, or None if it has not been trained yet."""
    path = _artifact_dir() / MODEL_FILE
    if not path.exists():
        log.warning("Show-up model not found at %s; using heuristic fallback. Run `manage.py train_model`.", path)
        return None
    import joblib

    return joblib.load(path)


def load_metrics() -> dict[str, Any] | None:
    path = _artifact_dir() / METRICS_FILE
    return json.loads(path.read_text()) if path.exists() else None


def predict_many(feature_dicts: list[dict[str, float]]) -> list[float]:
    """Batch show-up probability prediction."""
    if not feature_dicts:
        return []
    clf = load_model()
    if clf is None:
        return [round(heuristic_probability(f), 4) for f in feature_dicts]
    X = np.array([to_row(f) for f in feature_dicts], dtype=float)
    return [round(float(v), 4) for v in clf.predict_proba(X)[:, 1]]
