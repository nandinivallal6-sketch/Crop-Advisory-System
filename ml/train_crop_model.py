"""
KrishiMitra – Crop Recommendation Model Training
=================================================
Dataset : Crop Recommendation Dataset (N, P, K, temperature, humidity, ph,
          rainfall -> label). 2200 rows, 22 balanced crop classes.
          Source: widely-used public Kaggle dataset (Atharva Ingle,
          "Crop Recommendation Dataset"), mirrored at:
          https://github.com/Gladiator07/Harvestify (Data-processed/crop_recommendation.csv)

This script:
  1. Loads and splits the dataset (80/20, stratified).
  2. Trains Decision Tree, Random Forest, and XGBoost classifiers.
  3. Evaluates each on accuracy / macro precision / macro recall / macro F1.
  4. Picks the best model on test accuracy.
  5. Saves the trained model + label encoder + metrics to disk.

No accuracy numbers are hardcoded anywhere else in the project — every
number shown in the UI/report comes from `model_metrics.json` produced here.
"""
import json
import os
import time

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import (
    accuracy_score, precision_recall_fscore_support, confusion_matrix, classification_report
)
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import LabelEncoder
from sklearn.tree import DecisionTreeClassifier
import joblib

try:
    from xgboost import XGBClassifier
    HAS_XGB = True
except ImportError:
    HAS_XGB = False

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_PATH = os.path.join(HERE, "datasets", "crop_recommendation.csv")
MODEL_PATH = os.path.join(HERE, "crop_model.pkl")
ENCODER_PATH = os.path.join(HERE, "crop_label_encoder.pkl")
METRICS_PATH = os.path.join(HERE, "crop_model_metrics.json")

FEATURES = ["N", "P", "K", "temperature", "humidity", "ph", "rainfall"]


def load_data():
    df = pd.read_csv(DATA_PATH)
    df.columns = [c.strip() for c in df.columns]
    X = df[FEATURES].copy()
    y = df["label"].str.lower().str.strip()
    return X, y


def evaluate(model, X_test, y_test, classes):
    preds = model.predict(X_test)
    acc = accuracy_score(y_test, preds)
    prec, rec, f1, _ = precision_recall_fscore_support(
        y_test, preds, average="macro", zero_division=0
    )
    cm = confusion_matrix(y_test, preds).tolist()
    report = classification_report(y_test, preds, target_names=classes,
                                    zero_division=0, output_dict=True)
    return {
        "accuracy": round(float(acc), 4),
        "precision_macro": round(float(prec), 4),
        "recall_macro": round(float(rec), 4),
        "f1_macro": round(float(f1), 4),
        "confusion_matrix": cm,
        "per_class_report": report,
    }


def main():
    print("Loading dataset...")
    X, y = load_data()
    print(f"Rows: {len(X)}  |  Classes: {y.nunique()}  |  Features: {FEATURES}")

    le = LabelEncoder()
    y_enc = le.fit_transform(y)
    classes = list(le.classes_)

    X_train, X_test, y_train, y_test = train_test_split(
        X, y_enc, test_size=0.2, random_state=42, stratify=y_enc
    )
    print(f"Train: {len(X_train)}  Test: {len(X_test)}")

    candidates = {
        "DecisionTreeClassifier": DecisionTreeClassifier(random_state=42, max_depth=12),
        "RandomForestClassifier": RandomForestClassifier(
            n_estimators=200, random_state=42, max_depth=None
        ),
    }
    if HAS_XGB:
        candidates["XGBClassifier"] = XGBClassifier(
            n_estimators=300, max_depth=6, learning_rate=0.1,
            random_state=42, eval_metric="mlogloss"
        )
    else:
        print("xgboost not installed - skipping XGBClassifier candidate")

    results = {}
    trained_models = {}
    for name, model in candidates.items():
        t0 = time.time()
        model.fit(X_train, y_train)
        dt = time.time() - t0
        metrics = evaluate(model, X_test, y_test, classes)
        metrics["train_seconds"] = round(dt, 3)
        results[name] = metrics
        trained_models[name] = model
        print(f"{name}: accuracy={metrics['accuracy']}  f1_macro={metrics['f1_macro']}  ({dt:.2f}s)")

    best_name = max(results, key=lambda k: results[k]["accuracy"])
    best_model = trained_models[best_name]
    print(f"\nBest model: {best_name}  (accuracy={results[best_name]['accuracy']})")

    # Feature importance (tree-based models expose this natively)
    if hasattr(best_model, "feature_importances_"):
        importances = dict(zip(FEATURES, [round(float(v), 4) for v in best_model.feature_importances_]))
    else:
        importances = {}

    joblib.dump(best_model, MODEL_PATH)
    joblib.dump(le, ENCODER_PATH)

    summary = {
        "best_model": best_name,
        "features": FEATURES,
        "classes": classes,
        "feature_importance": importances,
        "dataset_rows": int(len(X)),
        "dataset_source": "Crop Recommendation Dataset (Kaggle, Atharva Ingle) - N,P,K,temperature,humidity,ph,rainfall -> label",
        "comparison": results,
    }
    with open(METRICS_PATH, "w") as f:
        json.dump(summary, f, indent=2)
    print(f"\nSaved model -> {MODEL_PATH}")
    print(f"Saved label encoder -> {ENCODER_PATH}")
    print(f"Saved metrics -> {METRICS_PATH}")


if __name__ == "__main__":
    main()
