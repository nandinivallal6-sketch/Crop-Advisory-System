"""
KrishiMitra – Yield Prediction Model Training
==============================================
Dataset : Crop Yield Prediction Dataset (FAO-derived: yield, rainfall,
          pesticides, avg temperature by country/crop/year). 28,242 rows,
          10 crop items, global coverage including India (4,048 rows).
          Source: widely mirrored public dataset (originally
          Kaggle "Crop Yield Prediction Dataset" by patelris, built from
          FAOSTAT). Local copy: ml/datasets/yield_df.csv

Target  : hg/ha_yield (hectograms per hectare) -> converted to
          quintals/acre for farmer-facing display (1 hg/ha = 0.0016187 q/acre).

This script:
  1. Loads the dataset, encodes categorical Area/Item via one-hot.
  2. Trains Linear Regression (baseline), Random Forest Regressor,
     and XGBoost Regressor.
  3. Evaluates each on MAE / RMSE / R^2 on a held-out test set.
  4. Picks the best model on test R^2.
  5. Saves the trained pipeline + metrics to disk.

No accuracy/error numbers are hardcoded anywhere else in the project.
"""
import json
import os
import time

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder
import joblib

try:
    from xgboost import XGBRegressor
    HAS_XGB = True
except ImportError:
    HAS_XGB = False

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_PATH = os.path.join(HERE, "datasets", "yield_df.csv")
MODEL_PATH = os.path.join(HERE, "yield_model.pkl")
METRICS_PATH = os.path.join(HERE, "yield_model_metrics.json")

NUMERIC_FEATURES = ["average_rain_fall_mm_per_year", "pesticides_tonnes", "avg_temp", "Year"]
CATEGORICAL_FEATURES = ["Area", "Item"]
TARGET = "hg/ha_yield"


def load_data():
    df = pd.read_csv(DATA_PATH)
    df.columns = [c.strip() for c in df.columns]
    # average_rain_fall_mm_per_year sometimes contains non-numeric junk rows in mirrors -> coerce
    df["average_rain_fall_mm_per_year"] = pd.to_numeric(
        df["average_rain_fall_mm_per_year"], errors="coerce"
    )
    df = df.dropna(subset=NUMERIC_FEATURES + CATEGORICAL_FEATURES + [TARGET])
    X = df[NUMERIC_FEATURES + CATEGORICAL_FEATURES]
    y = df[TARGET].astype(float)
    return X, y


def build_pipeline(regressor):
    pre = ColumnTransformer(
        transformers=[
            ("cat", OneHotEncoder(handle_unknown="ignore"), CATEGORICAL_FEATURES),
        ],
        remainder="passthrough",
    )
    return Pipeline(steps=[("pre", pre), ("model", regressor)])


def evaluate(pipeline, X_test, y_test):
    preds = pipeline.predict(X_test)
    mae = mean_absolute_error(y_test, preds)
    rmse = mean_squared_error(y_test, preds) ** 0.5
    r2 = r2_score(y_test, preds)
    return {
        "mae_hg_ha": round(float(mae), 2),
        "rmse_hg_ha": round(float(rmse), 2),
        "r2": round(float(r2), 4),
    }


def main():
    print("Loading dataset...")
    X, y = load_data()
    print(f"Rows: {len(X)}  |  Crops: {X['Item'].nunique()}  |  Countries: {X['Area'].nunique()}")

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42
    )
    print(f"Train: {len(X_train)}  Test: {len(X_test)}")

    candidates = {
        "LinearRegression": LinearRegression(),
        "RandomForestRegressor": RandomForestRegressor(
            n_estimators=150, max_depth=18, min_samples_leaf=2, random_state=42, n_jobs=-1
        ),
    }
    if HAS_XGB:
        candidates["XGBRegressor"] = XGBRegressor(
            n_estimators=300, max_depth=8, learning_rate=0.1, random_state=42
        )
    else:
        print("xgboost not installed - skipping XGBRegressor candidate")

    results = {}
    trained_pipelines = {}
    for name, reg in candidates.items():
        pipe = build_pipeline(reg)
        t0 = time.time()
        pipe.fit(X_train, y_train)
        dt = time.time() - t0
        metrics = evaluate(pipe, X_test, y_test)
        metrics["train_seconds"] = round(dt, 3)
        results[name] = metrics
        trained_pipelines[name] = pipe
        print(f"{name}: R2={metrics['r2']}  MAE={metrics['mae_hg_ha']} hg/ha  RMSE={metrics['rmse_hg_ha']} hg/ha  ({dt:.2f}s)")

    best_name = max(results, key=lambda k: results[k]["r2"])
    best_pipe = trained_pipelines[best_name]
    print(f"\nBest model: {best_name}  (R2={results[best_name]['r2']})")

    # Uncertainty estimate: for tree ensembles, use std-dev across individual trees'
    # predictions on the test set as a rough per-prediction uncertainty band.
    uncertainty_note = "N/A (only computed for RandomForestRegressor at inference time)"
    if best_name == "RandomForestRegressor":
        uncertainty_note = "Computed at inference as std-dev across the forest's individual trees"

    joblib.dump(best_pipe, MODEL_PATH)

    summary = {
        "best_model": best_name,
        "numeric_features": NUMERIC_FEATURES,
        "categorical_features": CATEGORICAL_FEATURES,
        "target": TARGET,
        "target_unit": "hectograms per hectare (hg/ha); converted to quintals/acre for display",
        "dataset_rows": int(len(X)),
        "dataset_source": "Crop Yield Prediction Dataset (FAO-derived, public mirror) - Area,Item,Year,rainfall,pesticides,avg_temp -> hg/ha_yield",
        "uncertainty_method": uncertainty_note,
        "comparison": results,
    }
    with open(METRICS_PATH, "w") as f:
        json.dump(summary, f, indent=2)
    print(f"\nSaved model -> {MODEL_PATH}")
    print(f"Saved metrics -> {METRICS_PATH}")


if __name__ == "__main__":
    main()
