# 🌱 KrishiMitra — Smart Crop Advisory System
### Hackathon-Ready | Rule-Based | Mobile-First | Multi-Language

---

## 🗂️ Project Structure

```
crop-advisory-app/
├── index.html               ← Language selection (landing page)
├── css/
│   └── style.css            ← Main stylesheet
├── js/
│   └── translations.js      ← EN / HI / MR translations + crop data
├── pages/
│   ├── farmer-input.html    ← Step 1: Farmer details
│   ├── weather.html         ← Step 2: Weather fetch (→ Flask API)
│   ├── soil-analysis.html   ← Step 3: Soil analysis (→ Flask API)
│   ├── ai-processing.html   ← Step 4: AI/Rule engine (→ Flask API)
│   ├── report.html          ← Step 5: Advisory report
│   ├── farmer-action.html   ← Step 6: Action checklist
│   └── feedback.html        ← Step 7: Feedback (→ Flask API)
└── backend/
    ├── app.py               ← Flask backend (all APIs + rule engine)
    ├── requirements.txt     ← Python dependencies
    └── README.md            ← This file
```

---

## 🚀 Setup & Run

### Step 1 – Install Python dependencies
```bash
cd backend
pip install -r requirements.txt
```

### Step 2 – Run the Flask backend
```bash
python app.py
```
Backend runs at: `http://localhost:5000`

### Step 3 – Open the frontend
Open `index.html` in your browser (or serve via any static server).

> **Important:** The frontend pages call the Flask backend at `http://localhost:5000/api/...`.
> Make sure the Flask server is running before using the app.

---

## 📡 API Endpoints (Flask Backend)

| Endpoint          | Method | Description |
|-------------------|--------|-------------|
| `/api/weather`    | POST   | Fetch weather for city |
| `/api/analyze`    | POST   | Full rule-based analysis (crops, fertilizer, pests, irrigation) |
| `/api/feedback`   | POST   | Store farmer feedback |
| `/api/crops`      | GET    | List all supported crops |

---

## 🌍 Language Support
- English 🇬🇧
- Marathi 🇮🇳 (मराठी)  
- Hindi 🇮🇳 (हिंदी)

---

## 🛠️ Tech Stack
| Layer | Technology |
|-------|------------|
| Backend | Python 3.8+, Flask 3.0 |
| Frontend | HTML5, CSS3, Vanilla JS |
| Database | SQLite (auto-created) |
| Design | Mobile-first, earthy agricultural aesthetic |

---

## 🌾 Supported Crops (14)
rice, wheat, maize, cotton, sugarcane, soybean, chickpea,
tomato, onion, potato, groundnut, bajra, jowar, turmeric

---

*Built for small & marginal farmers of India 🇮🇳*

---

# 🧭 NEW: Smart Crop Decision Simulator

This adds a full ML-based decision-support module on top of the original
rule-based advisory system above. **Nothing above this line was removed or
broken** — `/api/weather`, `/api/analyze`, `/api/feedback`, `/api/crops`
all still work exactly as before.

## What it adds

- Real trained ML models (not rule-based) for crop recommendation and yield prediction
- Real weather via Open-Meteo, real geocoding via Nominatim, real (or locally-cached) mandi prices via data.gov.in
- Profit calculation (revenue − cost) and an explainable risk score
- An interactive **What-If Simulator**: change rainfall/temperature/humidity/price/soil NPK/pH and the *entire* pipeline (crop → yield → price → profit → risk) recomputes — nothing is a cosmetic percentage change
- A crop comparison dashboard (table + bar charts) for the top candidates

## Setup

```bash
cd backend
pip install -r requirements.txt --break-system-packages   # or use a venv
cp .env.example .env
# (optional) put a free data.gov.in API key in .env - see comments in that file.
# Without a key, market prices automatically use the local fallback CSV.
```

The trained models (`crop_model.pkl`, `crop_label_encoder.pkl`, `yield_model.pkl`)
are already included in `backend/ml/`. To retrain them yourself (e.g. after
changing the training script), run from the project root:

```bash
cd ml
python3 train_crop_model.py     # trains + compares DecisionTree/RandomForest/XGBoost
python3 train_yield_model.py    # trains + compares LinearRegression/RandomForest/XGBoost
python3 evaluate_models.py      # prints a readable comparison report
cp *.pkl *.json ../backend/ml/  # copy the new artifacts into the running backend
```

Then run the backend as before:

```bash
python app.py
```

Open `pages/farmer-input.html` and walk through the flow — Step 5 is now
the new **Decision Simulator** (`pages/decision-simulator.html`), between
AI Processing and the Report.

## New API endpoints

| Endpoint | Method | Purpose |
|---|---|---|
| `/api/predict-crop` | POST | ML crop recommendation from N,P,K,ph,temperature,humidity,rainfall |
| `/api/predict-yield` | POST | ML/fallback yield prediction for a given crop + conditions |
| `/api/geocode` | GET | village/city → lat/lon via Nominatim |
| `/api/weather-live` | GET | live current+forecast weather via Open-Meteo |
| `/api/market-price` | GET | mandi price via data.gov.in or local fallback |
| `/api/calculate-profit` | POST | revenue/cost/profit from yield + price |
| `/api/what-if` | POST | re-runs the full pipeline for base + modified scenario, returns both + explanation |
| `/api/crop-comparison` | POST | top-N crops with yield/price/profit/risk for the comparison dashboard |

## Model performance (actual numbers from training - see `ml/*_metrics.json`)

**Crop recommendation** (Crop Recommendation Dataset, 2200 rows, 22 classes):

| Model | Accuracy | Precision | Recall | F1 |
|---|---|---|---|---|
| Decision Tree | 0.9795 | 0.9810 | 0.9795 | 0.9794 |
| **Random Forest (selected)** | **0.9955** | **0.9957** | **0.9955** | **0.9955** |
| XGBoost | 0.9864 | 0.9874 | 0.9864 | 0.9862 |

Feature importance (Random Forest): rainfall (0.220) > humidity (0.217) > K (0.181) > P (0.151) > N (0.103) > temperature (0.076) > ph (0.052)

**Yield prediction** (FAO-derived yield dataset, 28,242 rows):

| Model | R² | MAE (hg/ha) | RMSE (hg/ha) |
|---|---|---|---|
| Linear Regression | 0.6448 | 31,791.64 | 50,757.60 |
| Random Forest (depth-capped) | 0.9832 | 4,987.41 | 11,029.79 |
| **XGBoost (selected)** | **0.9839** | **5,875.07** | **10,821.65** |

Note: an uncapped Random Forest scored marginally higher (R²=0.9876) in an
earlier run, but its serialized model was 242 MB — impractical to ship or
version-control. XGBoost was selected here because it matches Random
Forest's accuracy at ~2 MB. Per-prediction uncertainty (tree-spread) is
only computed when a Random Forest is the selected model; with XGBoost
selected, `uncertainty_pct` is returned as `null` — documented as a
limitation below.

## Known limitations (important for viva)

1. **Crop vocabulary mismatch**: the public 22-class ML crop-recommendation
   dataset does not perfectly overlap with the original app's 14-crop
   knowledge base (e.g. "soybean" and "wheat" aren't classes in that
   dataset; conversely it includes crops like "coffee"/"jute"/"mothbeans"
   the original app never covered). `/api/predict-crop` is not constrained
   to the original 14 — it returns whichever of the 22 trained classes
   best fits the input. This is documented in `backend/services/crop_meta.py`.
2. **Yield model coverage**: the yield regression model was trained on 10
   crop types (via FAO data); for the original app's crops that aren't in
   that list (cotton, sugarcane, chickpea, tomato, onion, groundnut,
   turmeric), `/api/predict-yield` returns a clearly-labeled typical
   regional estimate instead of a model prediction (`estimation_type:
   "fallback_typical_value"`).
3. **Production cost figures** used in profit calculations
   (`backend/services/profit_risk_service.py`) are illustrative
   placeholders, not sourced from a live cost-of-cultivation dataset —
   every profit response includes this as an explicit "assumption".
4. **Market price fallback data** (`backend/database/market_fallback.csv`)
   is a small set of representative Maharashtra prices for offline/demo
   use, not live mandi data, and is labeled `source: "local_fallback"`
   whenever used.
5. **Risk scoring** is a transparent weighted heuristic, not a trained
   model — chosen deliberately so every risk level can be explained
   line-by-line in a viva, at the cost of not being empirically validated
   against historical outcomes.
6. **Yield uncertainty**: the model-spread uncertainty estimate
   (`uncertainty_pct`) only works when a Random Forest is the selected
   yield model, because it relies on averaging predictions across the
   forest's individual trees. Since XGBoost was selected instead (near-identical
   accuracy, ~100x smaller file), `/api/predict-yield` currently returns
   `uncertainty_pct: null` for ML-backed predictions. Swapping in
   `RandomForestRegressor` (uncomment/adjust in `ml/train_yield_model.py`)
   restores the uncertainty figure at the cost of a much larger model file.

---

# 🖼️ NEW: Soil/Crop Image Validation (2-stage)

Prevents the classic failure mode where any `.jpg` — including a laptop
screenshot — gets treated as a genuine soil/crop photo just because the
file extension looks right. File extension is **not** checked at all;
both stages inspect actual pixel content.

```
User uploads image
      ↓
Stage 1: heuristic pre-filter (flat-color regions, screen aspect ratio,
         low saturation, near-white/black fraction, straight-edge
         density, earthy-hue fraction) → screenshot_score
      ↓
   screenshot_score >= 0.75? ── YES ──→ reject immediately (fast path)
      ↓ NO
Stage 2: CLIP zero-shot classifier (openai/clip-vit-base-patch32)
         compares the image against text prompts for "soil_crop" vs
         "not_soil_crop", returns real softmax probabilities
      ↓
   soil_crop probability >= 0.70? ── NO ──→ reject
      ↓ YES
   Accept → photo becomes eligible for soil/crop analysis downstream
```

**Endpoint**: `POST /api/validate-image` (multipart, field name `image`)
returns `{valid, predicted_class, soil_crop_probability, stage1, stage2_available, decision_stage, message}`.

Wired into `pages/farmer-input.html`: every uploaded photo is validated
immediately on upload (not deferred to the soil-analysis step). Accepted
photos get a green "✅ Accepted (NN%)" badge; rejected ones get a red
"❌ Invalid image" badge, are grayed out, and are **not** added to
`cropPhotos` in localStorage — so `soil-analysis.html`'s crop-image
analysis card only ever runs on photos that already passed validation.

## Honest status of the two stages

- **Stage 1 (heuristic pre-filter)**: fully implemented and verified.
  Tested against a synthetic 1366×768 "screenshot" (flat window chrome +
  title bar + text lines) which scored `screenshot_score = 0.80` and was
  correctly rejected, and a synthetic noisy brown/tan "soil" texture
  which scored `0.15` and was correctly accepted. See
  `backend/services/image_validation_service.py` for the exact feature
  list and reasoning per image.
- **Stage 2 (CLIP zero-shot classifier)**: implemented correctly, but
  **could not be executed end-to-end in this project's build sandbox**,
  because that sandbox can reach `pypi.org` (so `pip install torch
  transformers` works) but not `huggingface.co` (where the actual CLIP
  model weights are hosted). The code downloads and caches the weights
  automatically on first run on a machine with normal internet access.
  **Before your demo/viva**: run the backend once on a machine with
  internet access and confirm the startup log shows `"CLIP model loaded
  for image validation (Stage 2 active)"` rather than the fallback
  warning. Every `/api/validate-image` response includes
  `stage2_available: true/false` so you can always tell which mode
  actually ran.
- If Stage 2 fails to load (missing packages, no internet, etc.), the
  system does **not** crash — it falls back to Stage-1-only heuristics at
  a stricter threshold (`screenshot_score < 0.45` to accept), and labels
  the response `decision_stage: "stage1_only_fallback"` so this is never
  silently mistaken for the full semantic check.

## Why this design (for your viva)

- Two independent, complementary signals (statistical/heuristic +
  semantic/learned) catch different failure modes: Stage 1 is fast and
  explainable (concrete numeric reasons, no model weights needed) but
  can be fooled by an unusual real photo; Stage 2 understands actual
  image *content* semantically but needs a large pretrained model and
  internet access on first run. Combining them is more robust than
  either alone, and the system degrades gracefully instead of failing
  closed or open.
- The 0.70 threshold, the prompt sets for each class, and the specific
  Stage-1 signals are all in one file
  (`backend/services/image_validation_service.py`) so you can justify
  every number and adjust them live if asked in your viva.
- This validator is deliberately a separate module from any future
  crop-disease-detection feature — don't mix them. The validator only
  answers "is this a soil/crop photo at all?"; a disease classifier
  would be a second, independent model that only ever runs *after* this
  gate passes.
