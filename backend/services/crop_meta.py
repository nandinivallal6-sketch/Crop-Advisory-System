"""
Crop Metadata
==============
Bridges three different crop-naming worlds so the simulator can work
end-to-end for the same 14 crops the existing rule engine already supports:

  1. CROP_DB (in app.py) — soil/season/temp/rain ranges, already exists.
  2. Crop Recommendation Dataset labels (used by crop_model.pkl) — 22
     classes, a different vocabulary (e.g. "mothbeans", "kidneybeans" are
     not in CROP_DB at all; conversely "cotton", "bajra", "sugarcane"
     etc. from CROP_DB ARE in the ML dataset's 22 classes).
  3. Yield dataset "Item" values — only 10 crops (Maize, Wheat, Rice
     paddy, Soybeans, Potatoes, Sorghum, Cassava, Sweet potatoes,
     Plantains, Yams). Several of the app's 14 crops (cotton, sugarcane,
     chickpea, tomato, onion, groundnut, turmeric) have NO match in the
     yield dataset.

For crops with no yield-dataset match, this project is transparent about
the limitation: the yield predictor falls back to a documented, clearly
labeled "typical regional yield" constant rather than pretending a model
prediction exists for a crop it was never trained on. This is exactly the
kind of thing to state directly in the "Limitations" section of the report.
"""

# CROP_DB soil-category crop -> Crop Recommendation Dataset label
# (both use lowercase crop names; most already match 1:1)
CROP_DB_TO_ML_LABEL = {
    "rice": "rice", "wheat": None,  # "wheat" is NOT one of the 22 ML classes
    "maize": "maize", "cotton": "cotton", "sugarcane": None,  # not in the 22 classes
    "soybean": None,  # dataset uses no direct "soybean" class either (has none)
    "chickpea": "chickpea", "tomato": None, "onion": None, "potato": None,
    "groundnut": None, "bajra": None, "jowar": None, "turmeric": None,
}
# NOTE: the 22-class ML dataset is oriented around a different (largely
# horticultural/pulses) crop set than CROP_DB's cereal/cash-crop set.
# Practically: the /api/predict-crop endpoint runs on RAW NPK/weather
# input and returns whichever of the 22 ML classes fits best - it is not
# constrained to CROP_DB's 14 crops. The existing rule engine and the new
# ML recommender are complementary, not required to agree, and the UI
# labels each recommendation with which engine produced it.

# CROP_DB crop -> yield-dataset "Item" (None where no match exists)
CROP_TO_YIELD_ITEM = {
    "rice": "Rice, paddy",
    "wheat": "Wheat",
    "maize": "Maize",
    "soybean": "Soybeans",
    "potato": "Potatoes",
    "jowar": "Sorghum",
    "bajra": "Sorghum",       # closest available proxy; documented assumption
    "cotton": None,
    "sugarcane": None,
    "chickpea": None,
    "tomato": None,
    "onion": None,
    "groundnut": None,
    "turmeric": None,
}

# Typical yield fallback (quintal/acre) for crops the yield model can't
# predict for. PLACEHOLDER / illustrative figures, clearly labeled as such
# wherever surfaced to the user - not model output.
TYPICAL_YIELD_QUINTAL_PER_ACRE_FALLBACK = {
    "cotton": 6, "sugarcane": 350, "chickpea": 5, "tomato": 80,
    "onion": 70, "groundnut": 8, "turmeric": 25,
}

# Temp (C) / Rainfall (mm, seasonal total) suitability ranges, reused from
# CROP_DB in app.py for the risk scorer - kept here too so services don't
# need to import from app.py (avoids circular imports).
CROP_SUITABILITY_RANGES = {
    "rice":      {"temp": [20, 37], "rain": [150, 300]},
    "wheat":     {"temp": [10, 25], "rain": [30, 100]},
    "maize":     {"temp": [18, 35], "rain": [50, 150]},
    "cotton":    {"temp": [21, 35], "rain": [60, 120]},
    "sugarcane": {"temp": [20, 35], "rain": [100, 200]},
    "soybean":   {"temp": [20, 30], "rain": [60, 100]},
    "chickpea":  {"temp": [15, 25], "rain": [20, 60]},
    "tomato":    {"temp": [18, 27], "rain": [40, 100]},
    "onion":     {"temp": [13, 24], "rain": [30, 80]},
    "potato":    {"temp": [15, 20], "rain": [40, 80]},
    "groundnut": {"temp": [25, 35], "rain": [50, 120]},
    "bajra":     {"temp": [25, 35], "rain": [30, 80]},
    "jowar":     {"temp": [26, 34], "rain": [35, 90]},
    "turmeric":  {"temp": [20, 30], "rain": [120, 200]},
}


def get_suitability_range(crop: str):
    return CROP_SUITABILITY_RANGES.get(crop.lower(), {"temp": [15, 35], "rain": [40, 150]})


def get_yield_item(crop: str):
    return CROP_TO_YIELD_ITEM.get(crop.lower())


def get_fallback_yield(crop: str):
    return TYPICAL_YIELD_QUINTAL_PER_ACRE_FALLBACK.get(crop.lower())
