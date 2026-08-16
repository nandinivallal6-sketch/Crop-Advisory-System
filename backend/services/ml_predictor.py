"""
ML Predictor Service
======================
Loads the trained crop-recommendation classifier and yield-prediction
regressor (produced by ml/train_crop_model.py and ml/train_yield_model.py)
and exposes simple predict functions for the Flask routes.

Handles missing/corrupt model files gracefully (logs and raises a clear
RuntimeError) instead of crashing the whole app at import time.
"""
import json
import logging
import os

import numpy as np
import joblib

logger = logging.getLogger("krishimitra.ml")

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ML_DIR = os.path.join(HERE, "ml")

CROP_MODEL_PATH = os.path.join(ML_DIR, "crop_model.pkl")
CROP_ENCODER_PATH = os.path.join(ML_DIR, "crop_label_encoder.pkl")
CROP_METRICS_PATH = os.path.join(ML_DIR, "crop_model_metrics.json")
YIELD_MODEL_PATH = os.path.join(ML_DIR, "yield_model.pkl")
YIELD_METRICS_PATH = os.path.join(ML_DIR, "yield_model_metrics.json")

CROP_FEATURES = ["N", "P", "K", "temperature", "humidity", "ph", "rainfall"]

_crop_model = None
_crop_encoder = None
_crop_metrics = None
_yield_model = None
_yield_metrics = None


def _load_json(path):
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        return json.load(f)


def _ensure_crop_model_loaded():
    global _crop_model, _crop_encoder, _crop_metrics
    if _crop_model is not None:
        return
    if not (os.path.exists(CROP_MODEL_PATH) and os.path.exists(CROP_ENCODER_PATH)):
        raise RuntimeError(
            "Crop model not found. Run `python ml/train_crop_model.py` and copy the "
            "resulting .pkl files into backend/ml/ before starting the server."
        )
    try:
        _crop_model = joblib.load(CROP_MODEL_PATH)
        _crop_encoder = joblib.load(CROP_ENCODER_PATH)
        _crop_metrics = _load_json(CROP_METRICS_PATH)
    except Exception as e:
        logger.exception("Failed to load crop model")
        raise RuntimeError(f"Crop model failed to load: {e}")


def _ensure_yield_model_loaded():
    global _yield_model, _yield_metrics
    if _yield_model is not None:
        return
    if not os.path.exists(YIELD_MODEL_PATH):
        raise RuntimeError(
            "Yield model not found. Run `python ml/train_yield_model.py` and copy the "
            "resulting .pkl file into backend/ml/ before starting the server."
        )
    try:
        _yield_model = joblib.load(YIELD_MODEL_PATH)
        _yield_metrics = _load_json(YIELD_METRICS_PATH)
    except Exception as e:
        logger.exception("Failed to load yield model")
        raise RuntimeError(f"Yield model failed to load: {e}")


def predict_crop(n, p, k, temperature, humidity, ph, rainfall):
    """
    Returns: {
      recommended_crop, confidence, top3: [{crop, probability}, ...],
      feature_importance: {...}, model_used
    }
    """
    _ensure_crop_model_loaded()
    X = np.array([[n, p, k, temperature, humidity, ph, rainfall]])

    if hasattr(_crop_model, "predict_proba"):
        proba = _crop_model.predict_proba(X)[0]
        top_idx = np.argsort(proba)[::-1][:3]
        top3 = [
            {"crop": _crop_encoder.inverse_transform([i])[0], "probability": round(float(proba[i]), 4)}
            for i in top_idx
        ]
        best = top3[0]
        confidence = best["probability"]
        recommended = best["crop"]
    else:
        pred = _crop_model.predict(X)[0]
        recommended = _crop_encoder.inverse_transform([pred])[0]
        confidence = None
        top3 = [{"crop": recommended, "probability": None}]

    feature_importance = _crop_metrics.get("feature_importance", {}) if _crop_metrics else {}

    return {
        "recommended_crop": recommended,
        "confidence": confidence,
        "top3": top3,
        "feature_importance": feature_importance,
        "model_used": _crop_metrics.get("best_model") if _crop_metrics else type(_crop_model).__name__,
        "input_features": dict(zip(CROP_FEATURES, [n, p, k, temperature, humidity, ph, rainfall])),
    }


def predict_yield(area_country, crop_item, year, rainfall_mm, pesticides_tonnes, avg_temp):
    """
    Returns: {predicted_yield_hg_ha, uncertainty_pct, model_used}
    Uncertainty is computed as the coefficient of variation across the
    individual trees of the RandomForest (if that's the selected model),
    giving a real per-prediction spread rather than a fabricated number.
    """
    _ensure_yield_model_loaded()
    import pandas as pd
    X = pd.DataFrame([{
        "average_rain_fall_mm_per_year": rainfall_mm,
        "pesticides_tonnes": pesticides_tonnes,
        "avg_temp": avg_temp,
        "Year": year,
        "Area": area_country,
        "Item": crop_item,
    }])

    pred = float(_yield_model.predict(X)[0])
    pred = max(pred, 0.0)

    uncertainty_pct = None
    try:
        model_step = _yield_model.named_steps.get("model")
        pre_step = _yield_model.named_steps.get("pre")
        if hasattr(model_step, "estimators_"):
            X_trans = pre_step.transform(X)
            tree_preds = np.array([est.predict(X_trans)[0] for est in model_step.estimators_])
            std = float(np.std(tree_preds))
            uncertainty_pct = round((std / pred * 100), 1) if pred > 0 else None
    except Exception:
        logger.warning("Could not compute tree-spread uncertainty", exc_info=True)

    return {
        "predicted_yield_hg_ha": round(pred, 2),
        "uncertainty_pct": uncertainty_pct,
        "model_used": _yield_metrics.get("best_model") if _yield_metrics else type(_yield_model).__name__,
    }


def get_crop_metrics():
    _ensure_crop_model_loaded()
    return _crop_metrics


def get_yield_metrics():
    _ensure_yield_model_loaded()
    return _yield_metrics
