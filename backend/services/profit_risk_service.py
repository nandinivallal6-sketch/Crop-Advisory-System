"""
Profit & Risk Service
=======================
Profit calculation:
    revenue = predicted_yield * modal_price
    profit  = revenue - estimated_production_cost

Production cost figures below are ILLUSTRATIVE PLACEHOLDER ESTIMATES
(Rs/acre, covering seed+fertilizer+labour+irrigation+misc for one season),
loosely based on commonly-cited Maharashtra agri-extension figures. They
are NOT sourced from a live cost-of-cultivation API/dataset — clearly
label them as assumptions in any report/UI, and replace with local
KVK/Agriculture-Department figures for a production deployment.

Risk scoring is a transparent, explainable weighted heuristic - NOT a
trained model - combining:
  - weather suitability (distance from crop's ideal temp/rainfall range)
  - market price volatility (spread between min and max mandi price)
  - yield prediction uncertainty (from the RandomForest's tree spread)
It returns Low/Medium/High plus the specific reasons, so it can be
explained line-by-line in a viva.
"""

# Rs per acre, one growing season - PLACEHOLDER, label as assumption
PRODUCTION_COST_PER_ACRE = {
    "rice": 18000, "wheat": 15000, "maize": 13000, "cotton": 22000,
    "sugarcane": 35000, "soybean": 12000, "chickpea": 10000, "tomato": 40000,
    "onion": 30000, "potato": 32000, "groundnut": 16000, "bajra": 8000,
    "jowar": 9000, "turmeric": 45000,
}
DEFAULT_COST_PER_ACRE = 15000

QUINTAL_PER_ACRE_FROM_HG_HA = 0.0016187  # 1 hg/ha -> quintal/acre conversion


def hg_ha_to_quintal_acre(hg_ha: float) -> float:
    return round(hg_ha * QUINTAL_PER_ACRE_FROM_HG_HA, 2)


def calculate_profit(predicted_yield_quintal_per_acre: float, modal_price_per_quintal: float,
                      crop: str, land_acres: float = 1.0):
    cost_per_acre = PRODUCTION_COST_PER_ACRE.get(crop.lower(), DEFAULT_COST_PER_ACRE)
    total_cost = round(cost_per_acre * land_acres, 2)
    revenue = round(predicted_yield_quintal_per_acre * land_acres * modal_price_per_quintal, 2)
    profit = round(revenue - total_cost, 2)
    profit_per_acre = round(profit / land_acres, 2) if land_acres else profit

    return {
        "predicted_yield_quintal_per_acre": predicted_yield_quintal_per_acre,
        "modal_price_per_quintal": modal_price_per_quintal,
        "land_acres": land_acres,
        "estimated_cost": total_cost,
        "estimated_cost_per_acre": cost_per_acre,
        "expected_revenue": revenue,
        "expected_profit": profit,
        "profit_per_acre": profit_per_acre,
        "assumptions": [
            f"Production cost of Rs {cost_per_acre}/acre is an illustrative placeholder estimate, not a live figure.",
            "Revenue assumes the entire predicted yield is sold at the current modal mandi price.",
            "Figures are estimates, not guaranteed income.",
        ],
    }


def calculate_risk(temp, rainfall, crop_temp_range, crop_rain_range,
                    min_price, max_price, yield_uncertainty_pct=None):
    """
    Weighted, explainable risk heuristic. Each factor contributes 0-1
    normalized risk points; total risk (0-3 scale roughly) is bucketed
    into Low/Medium/High with human-readable reasons for each contribution.
    """
    reasons = []
    points = 0.0

    # 1. Temperature suitability
    t_lo, t_hi = crop_temp_range
    if t_lo <= temp <= t_hi:
        reasons.append("Temperature is within the preferred range for this crop.")
    else:
        dist = min(abs(temp - t_lo), abs(temp - t_hi))
        if dist <= 3:
            points += 0.5
            reasons.append("Temperature is slightly outside the preferred range.")
        else:
            points += 1.0
            reasons.append("Temperature is well outside the preferred range.")

    # 2. Rainfall suitability
    r_lo, r_hi = crop_rain_range
    if r_lo <= rainfall <= r_hi:
        reasons.append("Rainfall is within the preferred range for this crop.")
    else:
        dist_pct = min(abs(rainfall - r_lo), abs(rainfall - r_hi)) / max(r_hi, 1) * 100
        if dist_pct <= 15:
            points += 0.5
            reasons.append("Rainfall is slightly below/above the preferred range.")
        else:
            points += 1.0
            reasons.append("Rainfall deviates significantly from the preferred range.")

    # 3. Market price volatility (spread as % of modal-ish midpoint)
    if min_price and max_price and max_price > 0:
        spread_pct = (max_price - min_price) / max_price * 100
        if spread_pct < 10:
            reasons.append("Market price has low variation.")
        elif spread_pct < 25:
            points += 0.5
            reasons.append("Market price has moderate variation.")
        else:
            points += 1.0
            reasons.append("Market price has high variation (volatile mandi prices).")

    # 4. Yield prediction uncertainty
    if yield_uncertainty_pct is not None:
        if yield_uncertainty_pct < 10:
            reasons.append("Yield prediction has low uncertainty.")
        elif yield_uncertainty_pct < 25:
            points += 0.5
            reasons.append("Yield prediction has moderate uncertainty.")
        else:
            points += 1.0
            reasons.append("Yield prediction has high uncertainty.")

    if points < 1.0:
        level = "Low"
    elif points < 2.0:
        level = "Medium"
    else:
        level = "High"

    return {"risk_level": level, "risk_score": round(points, 2), "reasons": reasons}
