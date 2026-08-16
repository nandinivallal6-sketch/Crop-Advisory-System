"""
Smart Crop Decision Simulator — API Blueprint
================================================
New endpoints only. Existing endpoints in app.py (/api/weather, /api/analyze,
/api/feedback, /api/crops) are untouched and this blueprint does not
duplicate them.

    POST /api/predict-crop
    POST /api/predict-yield
    GET  /api/geocode
    GET  /api/weather-live
    GET  /api/market-price
    POST /api/calculate-profit
    POST /api/what-if
    POST /api/crop-comparison
"""
import json
import logging
import os
import sqlite3
from datetime import datetime

from flask import Blueprint, jsonify, request

from services import ml_predictor, weather_service, geocode_service, market_service, profit_risk_service, crop_meta

logger = logging.getLogger("krishimitra.simulator")
simulator_bp = Blueprint("simulator", __name__)

DATA_GOV_IN_API_KEY = os.environ.get("DATA_GOV_IN_API_KEY", "")
DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "database", "advisory.db")

SUPPORTED_CROPS = list(crop_meta.CROP_SUITABILITY_RANGES.keys())


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _bad_request(msg):
    return jsonify({"success": False, "error": msg}), 400


def _server_error(msg, exc=None):
    if exc:
        logger.exception(msg)
    return jsonify({"success": False, "error": msg}), 500


# ─────────────────────────────────────────────
#  POST /api/predict-crop
# ─────────────────────────────────────────────
@simulator_bp.route("/api/predict-crop", methods=["POST"])
def predict_crop():
    data = request.get_json(silent=True) or {}
    required = ["N", "P", "K", "ph", "temperature", "humidity", "rainfall"]
    missing = [f for f in required if f not in data]
    if missing:
        return _bad_request(f"Missing required fields: {', '.join(missing)}")

    try:
        n, p, k = float(data["N"]), float(data["P"]), float(data["K"])
        ph = float(data["ph"])
        temp = float(data["temperature"])
        humidity = float(data["humidity"])
        rainfall = float(data["rainfall"])
    except (TypeError, ValueError):
        return _bad_request("N, P, K, ph, temperature, humidity, rainfall must be numeric")

    if not (0 <= ph <= 14):
        return _bad_request("ph must be between 0 and 14")
    if not (0 <= humidity <= 100):
        return _bad_request("humidity must be between 0 and 100")

    try:
        result = ml_predictor.predict_crop(n, p, k, temp, humidity, ph, rainfall)
    except RuntimeError as e:
        return _server_error(str(e))
    except Exception as e:
        return _server_error("Crop prediction failed", exc=e)

    # Build a real, feature-importance-grounded explanation (not fabricated)
    explanation = _build_crop_explanation(result)

    try:
        conn = get_db()
        conn.execute(
            """INSERT INTO crop_predictions
               (session_id, n, p, k, ph, temperature, humidity, rainfall,
                predicted_crop, confidence, top3_json, feature_importance_json,
                model_used, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (data.get("session_id", "guest"), n, p, k, ph, temp, humidity, rainfall,
             result["recommended_crop"], result["confidence"],
             json.dumps(result["top3"]), json.dumps(result["feature_importance"]),
             result["model_used"], datetime.now().isoformat())
        )
        conn.commit()
        conn.close()
    except Exception:
        logger.warning("Failed to log crop_predictions row", exc_info=True)

    return jsonify({"success": True, **result, "explanation": explanation})


def _build_crop_explanation(result):
    """Explanation grounded in the model's actual feature_importances_."""
    fi = result.get("feature_importance") or {}
    if not fi:
        return {"summary": f"Recommended based on the trained model's learned patterns.", "top_factors": []}
    ranked = sorted(fi.items(), key=lambda x: -x[1])
    top_factors = [f for f, _ in ranked[:4]]
    return {
        "summary": f"{result['recommended_crop'].title()} was recommended by the "
                   f"{result['model_used']} based on the input N/P/K, pH, temperature, "
                   f"humidity and rainfall values you provided.",
        "top_factors": top_factors,
        "feature_importance": fi,
    }


# ─────────────────────────────────────────────
#  POST /api/predict-yield
# ─────────────────────────────────────────────
@simulator_bp.route("/api/predict-yield", methods=["POST"])
def predict_yield_route():
    data = request.get_json(silent=True) or {}
    crop = (data.get("crop") or "").strip().lower()
    if not crop:
        return _bad_request("crop is required")
    if crop not in SUPPORTED_CROPS:
        return _bad_request(f"Unsupported crop '{crop}'. Supported: {', '.join(SUPPORTED_CROPS)}")

    try:
        rainfall = float(data.get("rainfall", 0))
        temp = float(data.get("temperature", 25))
        pesticides = float(data.get("pesticides_tonnes", 1.0))
        year = int(data.get("year", datetime.now().year))
        land_acres = float(data.get("land_acres", 1.0))
    except (TypeError, ValueError):
        return _bad_request("rainfall, temperature, pesticides_tonnes, year, land_acres must be numeric")

    yield_item = crop_meta.get_yield_item(crop)

    if yield_item:
        try:
            result = ml_predictor.predict_yield(
                area_country="India", crop_item=yield_item, year=year,
                rainfall_mm=rainfall, pesticides_tonnes=pesticides, avg_temp=temp
            )
            quintal_per_acre = profit_risk_service.hg_ha_to_quintal_acre(result["predicted_yield_hg_ha"])
            payload = {
                "success": True,
                "crop": crop,
                "predicted_yield_quintal_per_acre": quintal_per_acre,
                "predicted_yield_hg_ha": result["predicted_yield_hg_ha"],
                "yield_unit": "quintal/acre",
                "uncertainty_pct": result["uncertainty_pct"],
                "model_used": result["model_used"],
                "estimation_type": "ml_model",
            }
        except RuntimeError as e:
            return _server_error(str(e))
        except Exception as e:
            return _server_error("Yield prediction failed", exc=e)
    else:
        fallback = crop_meta.get_fallback_yield(crop)
        if fallback is None:
            return _server_error(f"No yield model or fallback data available for '{crop}'")
        payload = {
            "success": True,
            "crop": crop,
            "predicted_yield_quintal_per_acre": fallback,
            "yield_unit": "quintal/acre",
            "uncertainty_pct": None,
            "model_used": "typical_regional_estimate",
            "estimation_type": "fallback_typical_value",
            "note": f"'{crop}' is not present in the yield training dataset; showing a "
                    f"typical regional estimate instead of a model prediction. See project "
                    f"limitations.",
        }

    try:
        conn = get_db()
        conn.execute(
            """INSERT INTO yield_predictions
               (session_id, crop, inputs_json, predicted_yield, yield_unit,
                uncertainty, model_used, created_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (data.get("session_id", "guest"), crop, json.dumps(data),
             payload["predicted_yield_quintal_per_acre"], payload["yield_unit"],
             payload.get("uncertainty_pct"), payload["model_used"], datetime.now().isoformat())
        )
        conn.commit()
        conn.close()
    except Exception:
        logger.warning("Failed to log yield_predictions row", exc_info=True)

    return jsonify(payload)


# ─────────────────────────────────────────────
#  GET /api/geocode
# ─────────────────────────────────────────────
@simulator_bp.route("/api/geocode", methods=["GET"])
def geocode_route():
    place = request.args.get("place", "").strip()
    if not place:
        return _bad_request("place query parameter is required")
    try:
        result = geocode_service.geocode(place)
    except Exception as e:
        return _server_error("Geocoding failed", exc=e)
    if not result:
        return jsonify({"success": False, "error": "Location not found", "fallback": "manual_input_required"}), 404
    return jsonify({"success": True, **result})


# ─────────────────────────────────────────────
#  GET /api/weather-live
# ─────────────────────────────────────────────
@simulator_bp.route("/api/weather-live", methods=["GET"])
def weather_live_route():
    lat = request.args.get("lat")
    lon = request.args.get("lon")
    if not lat or not lon:
        return _bad_request("lat and lon query parameters are required")
    try:
        lat_f, lon_f = float(lat), float(lon)
    except ValueError:
        return _bad_request("lat and lon must be numeric")

    try:
        weather = weather_service.get_live_weather(lat_f, lon_f)
        weather["description"] = weather_service.describe_weather_code(weather.get("weather_code"))
        return jsonify({"success": True, "weather": weather})
    except Exception as e:
        logger.warning("Open-Meteo request failed, caller should fall back", exc_info=True)
        return jsonify({
            "success": False,
            "error": "Live weather unavailable",
            "fallback": "use_mock_or_manual_input"
        }), 503


# ─────────────────────────────────────────────
#  GET /api/market-price
# ─────────────────────────────────────────────
@simulator_bp.route("/api/market-price", methods=["GET"])
def market_price_route():
    crop = request.args.get("crop", "").strip()
    state = request.args.get("state")
    district = request.args.get("district")
    if not crop:
        return _bad_request("crop query parameter is required")

    try:
        result = market_service.get_market_price(crop, state, district, api_key=DATA_GOV_IN_API_KEY or None)
    except Exception as e:
        return _server_error("Market price lookup failed", exc=e)

    if not result:
        return jsonify({"success": False, "error": f"No price data found for '{crop}'"}), 404

    try:
        conn = get_db()
        conn.execute(
            """INSERT INTO market_prices
               (crop, state, district, market, min_price, max_price, modal_price,
                price_date, source, fetched_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (result["crop"], result.get("state"), result.get("district"), result.get("market"),
             result["min_price"], result["max_price"], result["modal_price"],
             result.get("price_date"), result["source"], datetime.now().isoformat())
        )
        conn.commit()
        conn.close()
    except Exception:
        logger.warning("Failed to log market_prices row", exc_info=True)

    return jsonify({"success": True, **result})


# ─────────────────────────────────────────────
#  POST /api/calculate-profit
# ─────────────────────────────────────────────
@simulator_bp.route("/api/calculate-profit", methods=["POST"])
def calculate_profit_route():
    data = request.get_json(silent=True) or {}
    required = ["crop", "predicted_yield_quintal_per_acre", "modal_price_per_quintal"]
    missing = [f for f in required if f not in data]
    if missing:
        return _bad_request(f"Missing required fields: {', '.join(missing)}")

    try:
        yield_qa = float(data["predicted_yield_quintal_per_acre"])
        price = float(data["modal_price_per_quintal"])
        land_acres = float(data.get("land_acres", 1.0))
    except (TypeError, ValueError):
        return _bad_request("predicted_yield_quintal_per_acre, modal_price_per_quintal, land_acres must be numeric")

    result = profit_risk_service.calculate_profit(yield_qa, price, data["crop"], land_acres)

    try:
        conn = get_db()
        cur = conn.execute(
            """INSERT INTO profit_analysis
               (scenario_id, crop, revenue, cost, profit, profit_per_acre,
                assumptions_json, created_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (data.get("scenario_id"), data["crop"], result["expected_revenue"],
             result["estimated_cost"], result["expected_profit"], result["profit_per_acre"],
             json.dumps(result["assumptions"]), datetime.now().isoformat())
        )
        conn.commit()
        conn.close()
    except Exception:
        logger.warning("Failed to log profit_analysis row", exc_info=True)

    return jsonify({"success": True, **result})


# ─────────────────────────────────────────────
#  POST /api/what-if
# ─────────────────────────────────────────────
@simulator_bp.route("/api/what-if", methods=["POST"])
def what_if_route():
    """
    Re-runs the FULL pipeline (crop prediction -> yield -> market price ->
    profit -> risk) for a base scenario and an optionally-modified scenario,
    and returns both plus a plain-language explanation of what changed and
    why the recommendation did or didn't change.
    """
    data = request.get_json(silent=True) or {}
    base = data.get("base")
    deltas = data.get("deltas", {})
    if not base:
        return _bad_request("base scenario object is required")

    required = ["N", "P", "K", "ph", "temperature", "humidity", "rainfall", "state"]
    missing = [f for f in required if f not in base]
    if missing:
        return _bad_request(f"base is missing required fields: {', '.join(missing)}")

    try:
        base_result = _run_full_pipeline(base, land_acres=data.get("land_acres", 1.0))
    except ValueError as e:
        return _bad_request(str(e))
    except Exception as e:
        return _server_error("What-if base scenario failed", exc=e)

    modified = dict(base)
    modified["rainfall"] = float(base["rainfall"]) * (1 + float(deltas.get("rainfall_pct", 0)) / 100)
    modified["temperature"] = float(base["temperature"]) + float(deltas.get("temperature_delta", 0))
    modified["humidity"] = min(100, max(0, float(base["humidity"]) + float(deltas.get("humidity_pct", 0))))
    modified["N"] = max(0, float(base["N"]) + float(deltas.get("n_delta", 0)))
    modified["P"] = max(0, float(base["P"]) + float(deltas.get("p_delta", 0)))
    modified["K"] = max(0, float(base["K"]) + float(deltas.get("k_delta", 0)))
    modified["ph"] = min(14, max(0, float(base["ph"]) + float(deltas.get("ph_delta", 0))))
    modified["price_delta_pct"] = float(deltas.get("price_pct", 0))

    try:
        modified_result = _run_full_pipeline(modified, land_acres=data.get("land_acres", 1.0),
                                              price_delta_pct=modified["price_delta_pct"])
    except ValueError as e:
        return _bad_request(str(e))
    except Exception as e:
        return _server_error("What-if modified scenario failed", exc=e)

    changed = base_result["crop_prediction"]["recommended_crop"] != modified_result["crop_prediction"]["recommended_crop"]
    explanation = _explain_whatif(base_result, modified_result, deltas, changed)

    try:
        conn = get_db()
        conn.execute(
            """INSERT INTO simulation_scenarios
               (session_id, original_params_json, modified_params_json,
                recommended_crop, predicted_yield, market_price,
                estimated_revenue, estimated_cost, estimated_profit,
                risk_score, risk_reasons_json, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (data.get("session_id", "guest"), json.dumps(base), json.dumps(modified),
             modified_result["crop_prediction"]["recommended_crop"],
             modified_result["yield"]["predicted_yield_quintal_per_acre"],
             modified_result["market"]["modal_price"],
             modified_result["profit"]["expected_revenue"],
             modified_result["profit"]["estimated_cost"],
             modified_result["profit"]["expected_profit"],
             modified_result["risk"]["risk_level"],
             json.dumps(modified_result["risk"]["reasons"]),
             datetime.now().isoformat())
        )
        conn.commit()
        conn.close()
    except Exception:
        logger.warning("Failed to log simulation_scenarios row", exc_info=True)

    return jsonify({
        "success": True,
        "current_scenario": base_result,
        "what_if_scenario": modified_result,
        "recommendation_changed": changed,
        "explanation": explanation,
    })


def _run_full_pipeline(params, land_acres=1.0, price_delta_pct=0.0):
    n, p, k = float(params["N"]), float(params["P"]), float(params["K"])
    ph = float(params["ph"])
    temp = float(params["temperature"])
    humidity = float(params["humidity"])
    rainfall = float(params["rainfall"])
    state = params.get("state", "Maharashtra")

    if rainfall < 0:
        raise ValueError("rainfall cannot be negative")
    if not (0 <= humidity <= 100):
        raise ValueError("humidity must be between 0 and 100")

    crop_pred = ml_predictor.predict_crop(n, p, k, temp, humidity, ph, rainfall)
    crop = crop_pred["recommended_crop"]

    # Map the ML crop label onto CROP_DB's suitability ranges if it exists there,
    # otherwise use a generic range (documented in crop_meta.py).
    suitability = crop_meta.get_suitability_range(crop)

    yield_item = crop_meta.get_yield_item(crop)
    if yield_item:
        y = ml_predictor.predict_yield("India", yield_item, datetime.now().year, rainfall, 1.0, temp)
        yield_qa = profit_risk_service.hg_ha_to_quintal_acre(y["predicted_yield_hg_ha"])
        uncertainty = y["uncertainty_pct"]
        yield_model_used = y["model_used"]
    else:
        fallback = crop_meta.get_fallback_yield(crop)
        yield_qa = fallback if fallback is not None else 10.0
        uncertainty = None
        yield_model_used = "typical_regional_estimate"

    market = market_service.get_market_price(crop, state=state, api_key=DATA_GOV_IN_API_KEY or None)
    if not market:
        market = {"crop": crop, "min_price": 1500, "max_price": 2000, "modal_price": 1750,
                   "unit": "Rs/Quintal", "source": "default_estimate", "price_date": None}
    if price_delta_pct:
        factor = 1 + price_delta_pct / 100
        market = dict(market)
        market["modal_price"] = round(market["modal_price"] * factor, 2)
        market["min_price"] = round(market["min_price"] * factor, 2)
        market["max_price"] = round(market["max_price"] * factor, 2)

    profit = profit_risk_service.calculate_profit(yield_qa, market["modal_price"], crop, land_acres)
    risk = profit_risk_service.calculate_risk(
        temp, rainfall, suitability["temp"], suitability["rain"],
        market["min_price"], market["max_price"], uncertainty
    )

    return {
        "crop_prediction": crop_pred,
        "yield": {
            "predicted_yield_quintal_per_acre": yield_qa,
            "uncertainty_pct": uncertainty,
            "model_used": yield_model_used,
        },
        "market": market,
        "profit": profit,
        "risk": risk,
        "input_params": {"N": n, "P": p, "K": k, "ph": ph, "temperature": temp,
                          "humidity": humidity, "rainfall": rainfall, "state": state},
    }


def _explain_whatif(base_result, modified_result, deltas, changed):
    base_crop = base_result["crop_prediction"]["recommended_crop"]
    new_crop = modified_result["crop_prediction"]["recommended_crop"]
    delta_desc = []
    if deltas.get("rainfall_pct"):
        delta_desc.append(f"rainfall changed by {deltas['rainfall_pct']}%")
    if deltas.get("temperature_delta"):
        delta_desc.append(f"temperature changed by {deltas['temperature_delta']}°C")
    if deltas.get("humidity_pct"):
        delta_desc.append(f"humidity changed by {deltas['humidity_pct']}%")
    if deltas.get("price_pct"):
        delta_desc.append(f"market price changed by {deltas['price_pct']}%")
    if deltas.get("n_delta") or deltas.get("p_delta") or deltas.get("k_delta"):
        delta_desc.append("soil N/P/K levels were adjusted")
    if deltas.get("ph_delta"):
        delta_desc.append(f"soil pH changed by {deltas['ph_delta']}")

    change_summary = ", ".join(delta_desc) if delta_desc else "no parameters were changed"

    if not changed:
        return {
            "summary": f"Even though {change_summary}, {base_crop.title()} remains the top "
                       f"recommendation under the new conditions.",
            "recommendation_changed": False,
        }
    return {
        "summary": f"Because {change_summary}, the recommendation changed from "
                   f"{base_crop.title()} to {new_crop.title()}. "
                   f"{new_crop.title()} has higher predicted suitability under the new conditions.",
        "recommendation_changed": True,
        "from_crop": base_crop,
        "to_crop": new_crop,
    }


# ─────────────────────────────────────────────
#  POST /api/crop-comparison
# ─────────────────────────────────────────────
@simulator_bp.route("/api/crop-comparison", methods=["POST"])
def crop_comparison_route():
    """
    Runs predict-crop to get top-N candidate crops, then computes
    yield/price/profit/risk for EACH of them so the frontend can render
    a full comparison table, not just the single top pick.
    """
    data = request.get_json(silent=True) or {}
    required = ["N", "P", "K", "ph", "temperature", "humidity", "rainfall"]
    missing = [f for f in required if f not in data]
    if missing:
        return _bad_request(f"Missing required fields: {', '.join(missing)}")

    try:
        n, p, k = float(data["N"]), float(data["P"]), float(data["K"])
        ph = float(data["ph"])
        temp = float(data["temperature"])
        humidity = float(data["humidity"])
        rainfall = float(data["rainfall"])
    except (TypeError, ValueError):
        return _bad_request("N, P, K, ph, temperature, humidity, rainfall must be numeric")

    state = data.get("state", "Maharashtra")
    land_acres = float(data.get("land_acres", 1.0))
    top_n = min(int(data.get("top_n", 5)), 5)

    try:
        crop_pred = ml_predictor.predict_crop(n, p, k, temp, humidity, ph, rainfall)
    except RuntimeError as e:
        return _server_error(str(e))

    candidates = crop_pred["top3"][:top_n] if crop_pred["top3"] else [{"crop": crop_pred["recommended_crop"], "probability": crop_pred["confidence"]}]

    comparison = []
    for c in candidates:
        crop = c["crop"]
        suitability = crop_meta.get_suitability_range(crop)
        yield_item = crop_meta.get_yield_item(crop)
        if yield_item:
            y = ml_predictor.predict_yield("India", yield_item, datetime.now().year, rainfall, 1.0, temp)
            yield_qa = profit_risk_service.hg_ha_to_quintal_acre(y["predicted_yield_hg_ha"])
            uncertainty = y["uncertainty_pct"]
        else:
            yield_qa = crop_meta.get_fallback_yield(crop) or 10.0
            uncertainty = None

        market = market_service.get_market_price(crop, state=state, api_key=DATA_GOV_IN_API_KEY or None)
        if not market:
            market = {"modal_price": 1750, "min_price": 1500, "max_price": 2000, "source": "default_estimate"}

        profit = profit_risk_service.calculate_profit(yield_qa, market["modal_price"], crop, land_acres)
        risk = profit_risk_service.calculate_risk(
            temp, rainfall, suitability["temp"], suitability["rain"],
            market["min_price"], market["max_price"], uncertainty
        )

        comparison.append({
            "crop": crop,
            "suitability_pct": round((c.get("probability") or 0) * 100, 1),
            "predicted_yield_quintal_per_acre": yield_qa,
            "market_price": market["modal_price"],
            "expected_revenue": profit["expected_revenue"],
            "estimated_cost": profit["estimated_cost"],
            "expected_profit": profit["expected_profit"],
            "risk_level": risk["risk_level"],
        })

    return jsonify({"success": True, "comparison": comparison, "model_used": crop_pred["model_used"]})
