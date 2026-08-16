"""
KrishiMitra – Model Evaluation Report
======================================
Reads the metrics JSON files produced by train_crop_model.py and
train_yield_model.py and prints a human-readable comparison report.
Run this any time to regenerate the numbers for your project report/viva
- it never invents numbers, it only reads what training actually produced.
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def print_crop_report():
    path = os.path.join(HERE, "crop_model_metrics.json")
    if not os.path.exists(path):
        print("crop_model_metrics.json not found - run train_crop_model.py first")
        return
    with open(path) as f:
        m = json.load(f)

    print("=" * 70)
    print("CROP RECOMMENDATION MODEL COMPARISON")
    print("=" * 70)
    print(f"Dataset: {m['dataset_source']}")
    print(f"Rows: {m['dataset_rows']}  Classes: {len(m['classes'])}")
    print(f"Features: {', '.join(m['features'])}\n")
    print(f"{'Model':<26}{'Accuracy':<12}{'Precision':<12}{'Recall':<12}{'F1':<10}")
    for name, r in m["comparison"].items():
        marker = "  <-- BEST" if name == m["best_model"] else ""
        print(f"{name:<26}{r['accuracy']:<12}{r['precision_macro']:<12}{r['recall_macro']:<12}{r['f1_macro']:<10}{marker}")

    print(f"\nSelected model: {m['best_model']}")
    if m.get("feature_importance"):
        print("\nFeature importance (selected model):")
        for feat, val in sorted(m["feature_importance"].items(), key=lambda x: -x[1]):
            bar = "#" * int(val * 50)
            print(f"  {feat:<14}{val:<8}{bar}")


def print_yield_report():
    path = os.path.join(HERE, "yield_model_metrics.json")
    if not os.path.exists(path):
        print("\nyield_model_metrics.json not found - run train_yield_model.py first")
        return
    with open(path) as f:
        m = json.load(f)

    print("\n" + "=" * 70)
    print("YIELD PREDICTION MODEL COMPARISON")
    print("=" * 70)
    print(f"Dataset: {m['dataset_source']}")
    print(f"Rows: {m['dataset_rows']}")
    print(f"Numeric features: {', '.join(m['numeric_features'])}")
    print(f"Categorical features: {', '.join(m['categorical_features'])}")
    print(f"Target: {m['target']} ({m['target_unit']})\n")
    print(f"{'Model':<26}{'R2':<10}{'MAE (hg/ha)':<16}{'RMSE (hg/ha)':<16}")
    for name, r in m["comparison"].items():
        marker = "  <-- BEST" if name == m["best_model"] else ""
        print(f"{name:<26}{r['r2']:<10}{r['mae_hg_ha']:<16}{r['rmse_hg_ha']:<16}{marker}")
    print(f"\nSelected model: {m['best_model']}")
    print(f"Uncertainty method: {m['uncertainty_method']}")


if __name__ == "__main__":
    print_crop_report()
    print_yield_report()
