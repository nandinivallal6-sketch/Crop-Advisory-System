"""
╔══════════════════════════════════════════════════════════╗
║   KrishiMitra – Smart Crop Advisory System               ║
║   Backend: Flask + SQLite + Rule-Based Engine            ║
║   Author: KrishiMitra Team | Hackathon 2024              ║
╚══════════════════════════════════════════════════════════╝
"""

from flask import Flask, render_template, request, jsonify, session, redirect, url_for
import sqlite3, os, json, random, logging
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()  # loads DATA_GOV_IN_API_KEY etc. from .env if present

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("krishimitra")

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "krishimitra-hackathon-2024")

# ─────────────────────────────────────────────
#  CORS (browser same-origin policy fix)
# ─────────────────────────────────────────────
# The frontend is a set of plain HTML files opened directly in the browser
# (file:// origin) or served from any dev static server - NOT served by
# this Flask app itself. Without explicit CORS headers, the browser
# silently blocks every fetch() call from those pages to this API (it
# fails as a generic network error, which the frontend reports as
# "server unreachable" even though the backend is running fine). This
# adds permissive CORS headers to every response and answers CORS
# preflight (OPTIONS) requests, without requiring the extra flask-cors
# pip package.
@app.after_request
def add_cors_headers(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
    # Chrome/Edge "Private Network Access": a page loaded from file:// (or
    # any non-local origin) fetching a localhost/loopback server is
    # blocked by the browser UNLESS the server explicitly opts in with
    # this header on top of standard CORS. Without it, you can see
    # correct Access-Control-Allow-Origin headers in curl/Postman and
    # STILL get a silent "Failed to fetch" in Chrome DevTools.
    response.headers["Access-Control-Allow-Private-Network"] = "true"
    return response


@app.route("/api/<path:_unused_path>", methods=["OPTIONS"])
def handle_api_preflight(_unused_path):
    return "", 204

# ─────────────────────────────────────────────
#  DATABASE SETUP
# ─────────────────────────────────────────────
DB = os.path.join(os.path.dirname(__file__), "database", "advisory.db")

def get_db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    conn = get_db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT,
            rating TEXT,
            crop TEXT,
            comment TEXT,
            created_at TEXT
        );
        CREATE TABLE IF NOT EXISTS advisory_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            soil TEXT,
            location TEXT,
            season TEXT,
            crop TEXT,
            weather_temp REAL,
            weather_rain REAL,
            weather_hum REAL,
            created_at TEXT
        );

        -- ── Smart Crop Decision Simulator tables (additive, new feature) ──
        CREATE TABLE IF NOT EXISTS crop_predictions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT,
            n REAL, p REAL, k REAL, ph REAL,
            temperature REAL, humidity REAL, rainfall REAL,
            predicted_crop TEXT,
            confidence REAL,
            top3_json TEXT,
            feature_importance_json TEXT,
            model_used TEXT,
            created_at TEXT
        );
        CREATE TABLE IF NOT EXISTS yield_predictions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT,
            crop TEXT,
            inputs_json TEXT,
            predicted_yield REAL,
            yield_unit TEXT,
            uncertainty REAL,
            model_used TEXT,
            created_at TEXT
        );
        CREATE TABLE IF NOT EXISTS market_prices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            crop TEXT, state TEXT, district TEXT, market TEXT,
            min_price REAL, max_price REAL, modal_price REAL,
            price_date TEXT,
            source TEXT,
            fetched_at TEXT
        );
        CREATE TABLE IF NOT EXISTS simulation_scenarios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT,
            original_params_json TEXT,
            modified_params_json TEXT,
            recommended_crop TEXT,
            predicted_yield REAL,
            market_price REAL,
            estimated_revenue REAL,
            estimated_cost REAL,
            estimated_profit REAL,
            risk_score TEXT,
            risk_reasons_json TEXT,
            created_at TEXT
        );
        CREATE TABLE IF NOT EXISTS profit_analysis (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            scenario_id INTEGER,
            crop TEXT,
            revenue REAL, cost REAL, profit REAL,
            profit_per_acre REAL,
            assumptions_json TEXT,
            created_at TEXT,
            FOREIGN KEY (scenario_id) REFERENCES simulation_scenarios(id)
        );

        -- ── Image validation log (new feature) ──
        CREATE TABLE IF NOT EXISTS image_validations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT,
            filename TEXT,
            valid INTEGER,
            predicted_class TEXT,
            soil_crop_probability REAL,
            decision_stage TEXT,
            stage2_available INTEGER,
            reasons_json TEXT,
            created_at TEXT
        );
    """)
    conn.commit()
    conn.close()

# ─────────────────────────────────────────────
#  KNOWLEDGE BASE – CROPS, SOIL, FERTILIZER
# ─────────────────────────────────────────────

CROP_DB = {
    "rice":      {"season":["kharif"],         "soil":["clay","loam"],           "temp":[20,37], "rain":[150,300], "emoji":"🌾", "days":120, "water":"high"},
    "wheat":     {"season":["rabi"],            "soil":["loam","clay"],           "temp":[10,25], "rain":[30,100],  "emoji":"🌿", "days":120, "water":"medium"},
    "maize":     {"season":["kharif","zaid"],   "soil":["loam","sandy"],          "temp":[18,35], "rain":[50,150],  "emoji":"🌽", "days":90,  "water":"medium"},
    "cotton":    {"season":["kharif"],          "soil":["black","loam"],          "temp":[21,35], "rain":[60,120],  "emoji":"🤍", "days":180, "water":"medium"},
    "sugarcane": {"season":["annual"],          "soil":["loam","clay"],           "temp":[20,35], "rain":[100,200], "emoji":"🎋", "days":365, "water":"high"},
    "soybean":   {"season":["kharif"],          "soil":["loam","black"],          "temp":[20,30], "rain":[60,100],  "emoji":"🫘", "days":100, "water":"medium"},
    "chickpea":  {"season":["rabi"],            "soil":["sandy","loam"],          "temp":[15,25], "rain":[20,60],   "emoji":"🫛", "days":100, "water":"low"},
    "tomato":    {"season":["rabi","zaid"],     "soil":["loam","sandy"],          "temp":[18,27], "rain":[40,100],  "emoji":"🍅", "days":90,  "water":"medium"},
    "onion":     {"season":["rabi"],            "soil":["loam","sandy"],          "temp":[13,24], "rain":[30,80],   "emoji":"🧅", "days":120, "water":"medium"},
    "potato":    {"season":["rabi"],            "soil":["sandy","loam"],          "temp":[15,20], "rain":[40,80],   "emoji":"🥔", "days":90,  "water":"medium"},
    "groundnut": {"season":["kharif"],          "soil":["sandy","loam"],          "temp":[25,35], "rain":[50,120],  "emoji":"🥜", "days":120, "water":"low"},
    "bajra":     {"season":["kharif"],          "soil":["sandy","loam","black"],  "temp":[25,35], "rain":[30,80],   "emoji":"🌾", "days":80,  "water":"low"},
    "jowar":     {"season":["kharif","rabi"],   "soil":["black","loam"],          "temp":[26,34], "rain":[35,90],   "emoji":"🌾", "days":110, "water":"low"},
    "turmeric":  {"season":["kharif"],          "soil":["loam","clay"],           "temp":[20,30], "rain":[120,200], "emoji":"🟡", "days":270, "water":"high"},
}

FERTILIZER_DB = {
    "rice":      {"N":"Urea 120 kg/ha","P":"DAP 60 kg/ha","K":"MOP 40 kg/ha",   "note":"Apply N in 3 splits"},
    "wheat":     {"N":"Urea 100 kg/ha","P":"SSP 80 kg/ha","K":"MOP 40 kg/ha",   "note":"Basal + CRI stage"},
    "maize":     {"N":"Urea 120 kg/ha","P":"DAP 60 kg/ha","K":"MOP 50 kg/ha",   "note":"Apply at knee-high"},
    "cotton":    {"N":"Urea 80 kg/ha", "P":"DAP 40 kg/ha","K":"MOP 60 kg/ha",   "note":"Potassium = fiber quality"},
    "soybean":   {"N":"Urea 20 kg/ha", "P":"SSP 60 kg/ha","K":"MOP 30 kg/ha",   "note":"Rhizobium inoculation"},
    "chickpea":  {"N":"Urea 20 kg/ha", "P":"DAP 40 kg/ha","K":"MOP 20 kg/ha",   "note":"Minimal N; fixes own"},
    "tomato":    {"N":"Urea 100 kg/ha","P":"DAP 50 kg/ha","K":"MOP 60 kg/ha",   "note":"Fertigation preferred"},
    "onion":     {"N":"Urea 80 kg/ha", "P":"SSP 50 kg/ha","K":"MOP 60 kg/ha",   "note":"S-deficiency → Gypsum"},
    "potato":    {"N":"Urea 120 kg/ha","P":"DAP 80 kg/ha","K":"MOP 100 kg/ha",  "note":"High K for tuber quality"},
    "groundnut": {"N":"Urea 20 kg/ha", "P":"SSP 40 kg/ha","K":"MOP 40 kg/ha",   "note":"Gypsum 200 kg at pegging"},
    "bajra":     {"N":"Urea 60 kg/ha", "P":"DAP 30 kg/ha","K":"MOP 20 kg/ha",   "note":"Drought tolerant; low input"},
    "jowar":     {"N":"Urea 60 kg/ha", "P":"DAP 30 kg/ha","K":"MOP 20 kg/ha",   "note":"Residual fertility utilizer"},
    "sugarcane": {"N":"Urea 200 kg/ha","P":"SSP 80 kg/ha","K":"MOP 100 kg/ha",  "note":"Split N over 6 months"},
    "turmeric":  {"N":"Urea 80 kg/ha", "P":"DAP 50 kg/ha","K":"MOP 120 kg/ha",  "note":"FYM 25 tonnes/ha essential"},
}

PEST_DISEASE_DB = {
    "rice":      [{"name":"Brown Planthopper","symptom":"hopper_burn","treatment":"Buprofezin 25 SC @ 1ml/L","emoji":"🐛"},
                  {"name":"Blast Disease","symptom":"diamond_lesions","treatment":"Tricyclazole 75 WP @ 0.6g/L","emoji":"🍄"}],
    "wheat":     [{"name":"Yellow Rust","symptom":"yellow_stripes","treatment":"Propiconazole 25 EC @ 1ml/L","emoji":"🍂"},
                  {"name":"Aphids","symptom":"curled_leaves","treatment":"Dimethoate 30 EC @ 1.5ml/L","emoji":"🐜"}],
    "tomato":    [{"name":"Early Blight","symptom":"brown_spots","treatment":"Mancozeb 75 WP @ 2g/L","emoji":"🍄"},
                  {"name":"Whitefly","symptom":"yellowing","treatment":"Imidacloprid 17.8 SL @ 0.3ml/L","emoji":"🦟"}],
    "cotton":    [{"name":"Bollworm","symptom":"boll_damage","treatment":"Chlorpyrifos 20 EC @ 2ml/L","emoji":"🐛"},
                  {"name":"Leaf Curl Virus","symptom":"leaf_curl","treatment":"Control whitefly; no cure","emoji":"🌿"}],
    "maize":     [{"name":"Stem Borer","symptom":"dead_heart","treatment":"Carbofuran 3G @ 20kg/ha","emoji":"🐛"},
                  {"name":"Fall Armyworm","symptom":"ragged_holes","treatment":"Emamectin 5 SG @ 0.4g/L","emoji":"🐛"}],
}

SOIL_WATER_ADVICE = {
    "sandy":  {"freq":"Every 3-4 days","method":"Drip/Furrow","note":"Sandy soils drain fast – water frequently but lightly"},
    "clay":   {"freq":"Every 8-10 days","method":"Basin/Flood","note":"Clay retains water – avoid waterlogging"},
    "loam":   {"freq":"Every 5-7 days","method":"Drip/Sprinkler","note":"Loam is ideal – balanced watering"},
    "black":  {"freq":"Every 7-9 days","method":"Furrow/Drip","note":"Black soil holds moisture well"},
    "red":    {"freq":"Every 4-5 days","method":"Drip","note":"Red soil drains moderately – monitor closely"},
    "silt":   {"freq":"Every 6-7 days","method":"Sprinkler","note":"Silt is fertile – maintain moderate moisture"},
    "sandy loam": {"freq":"Every 4-6 days","method":"Drip","note":"Good drainage – moderate watering"},
}

GOVT_SCHEMES = [
    {"name":"PM-KISAN","detail":"₹6,000/year direct income support in 3 installments","icon":"💰"},
    {"name":"PMFBY","detail":"Crop insurance at 1.5-5% premium, claim full market loss","icon":"🛡️"},
    {"name":"Kisan Credit Card","detail":"Revolving credit up to ₹3 lakh at 4% interest","icon":"💳"},
    {"name":"SMAM","detail":"Farm machinery subsidy up to 50% for small farmers","icon":"🚜"},
    {"name":"Soil Health Card","detail":"Free soil testing every 3 years at KVK centers","icon":"🧪"},
]

# ─────────────────────────────────────────────
#  SEASON DETECTION
# ─────────────────────────────────────────────
def detect_season():
    month = datetime.now().month
    if month in [6,7,8,9,10]:   return "kharif"
    if month in [11,12,1,2,3]:  return "rabi"
    return "zaid"  # April, May

# ─────────────────────────────────────────────
#  RULE-BASED ENGINE
# ─────────────────────────────────────────────
def apply_weather_rules(temp, rain_mm, humidity):
    """Core weather-based irrigation & farming rules."""
    rules = []
    rain_pct = min(rain_mm / 3.0, 100)  # convert mm/day to rough %

    # Irrigation rules
    if rain_pct > 70:
        rules.append({"type":"warning","icon":"🌧️","msg":"Heavy rainfall expected – Do NOT irrigate today. Ensure field drainage."})
    elif rain_pct > 40:
        rules.append({"type":"info","icon":"🌦️","msg":"Moderate rain – Skip irrigation. Monitor soil moisture."})
    elif temp > 38:
        rules.append({"type":"alert","icon":"🌡️","msg":"Very high temperature – Irrigate in early morning (5-7 AM) or evening (6-8 PM) only."})
    elif temp > 32:
        rules.append({"type":"info","icon":"☀️","msg":"High temperature – Avoid afternoon irrigation. Water in morning or evening."})
    else:
        rules.append({"type":"success","icon":"✅","msg":"Good weather for field operations. Normal irrigation schedule applies."})

    # Humidity rules
    if humidity > 85:
        rules.append({"type":"warning","icon":"💧","msg":"Very high humidity – High risk of fungal diseases. Avoid overhead irrigation. Apply preventive fungicide."})
    elif humidity < 30:
        rules.append({"type":"alert","icon":"🏜️","msg":"Very low humidity – Increase irrigation frequency. Use mulching to retain moisture."})

    # Wind / spray rule
    if random.random() > 0.7:  # simulate wind data
        rules.append({"type":"info","icon":"💨","msg":"Moderate winds observed – Avoid pesticide spraying to prevent drift. Wait for calm weather."})

    return rules

def apply_soil_rules(soil_type):
    """Soil-based irrigation and amendment rules."""
    soil = soil_type.lower()
    rules = []
    water = SOIL_WATER_ADVICE.get(soil, SOIL_WATER_ADVICE["loam"])
    rules.append({"type":"info","icon":"🪨","msg":f"Irrigation frequency: {water['freq']}. Recommended method: {water['method']}."})
    rules.append({"type":"tip","icon":"💡","msg":water["note"]})

    # pH & amendment rules
    ph_rules = {
        "sandy": "pH likely 5.5-6.5 – Apply lime if below 5.5. Low organic matter – add compost 2 t/ha.",
        "clay":  "pH likely 6.5-8.0 – Add gypsum to improve structure. Avoid compaction – minimal tillage.",
        "black": "pH 7.5-8.5 – Excellent nutrient reserve. Watch for Zn & Fe deficiency.",
        "red":   "pH 5.5-6.5 – Apply lime + micronutrients. Low P retention – use SSP.",
        "loam":  "pH 6.0-7.0 – Ideal soil. Maintain with FYM 5 t/ha annually.",
    }
    if soil in ph_rules:
        rules.append({"type":"tip","icon":"🧪","msg":ph_rules[soil]})
    return rules

def recommend_crops(soil_type, season, temp, rain_mm):
    """Match crops to conditions using rule scoring."""
    results = []
    soil = soil_type.lower()
    for crop, data in CROP_DB.items():
        score = 0
        reasons = []
        # Season match
        if season in data["season"] or "annual" in data["season"]:
            score += 3; reasons.append("✅ Season match")
        # Soil match
        if any(s in soil or soil in s for s in data["soil"]):
            score += 3; reasons.append("✅ Soil match")
        # Temperature match
        if data["temp"][0] <= temp <= data["temp"][1]:
            score += 2; reasons.append("✅ Temperature suitable")
        elif abs(temp - data["temp"][0]) < 5 or abs(temp - data["temp"][1]) < 5:
            score += 1; reasons.append("⚠️ Near temperature limit")
        # Rainfall match
        if data["rain"][0] <= rain_mm <= data["rain"][1]:
            score += 2; reasons.append("✅ Rainfall suitable")
        if score >= 5:
            results.append({"crop":crop,"score":score,"emoji":data["emoji"],
                            "days":data["days"],"water":data["water"],"reasons":reasons})
    return sorted(results, key=lambda x: x["score"], reverse=True)[:5]

# ─────────────────────────────────────────────
#  MOCK WEATHER (replace with real API key)
# ─────────────────────────────────────────────
def fetch_mock_weather(city="Pune"):
    """
    Replace this with a real OpenWeatherMap call:
      url = f"https://api.openweathermap.org/data/2.5/weather?q={city}&appid={API_KEY}&units=metric"
    """
    CITY_DATA = {
        "pune":{"temp":29,"rain":3,"humidity":68,"desc":"Partly Cloudy"},
        "nagpur":{"temp":33,"rain":0,"humidity":52,"desc":"Sunny"},
        "nashik":{"temp":27,"rain":8,"humidity":74,"desc":"Light Rain"},
        "aurangabad":{"temp":31,"rain":1,"humidity":58,"desc":"Clear"},
        "kolhapur":{"temp":26,"rain":12,"humidity":82,"desc":"Moderate Rain"},
        "solapur":{"temp":34,"rain":0,"humidity":44,"desc":"Hot & Sunny"},
        "mumbai":{"temp":28,"rain":15,"humidity":88,"desc":"Heavy Clouds"},
        "delhi":{"temp":35,"rain":0,"humidity":38,"desc":"Clear & Hot"},
        "default":{"temp":28,"rain":random.randint(0,20),"humidity":random.randint(40,85),"desc":"Variable"},
    }
    key = city.lower().strip()
    w = CITY_DATA.get(key, CITY_DATA["default"])
    # Add mild randomness for realism
    w = dict(w)
    w["temp"] = round(w["temp"] + random.uniform(-2,2), 1)
    w["humidity"] = min(100, w["humidity"] + random.randint(-5,5))
    w["city"] = city.title()
    w["icon"] = {"Sunny":"☀️","Clear":"🌤️","Partly Cloudy":"⛅","Light Rain":"🌦️",
                  "Moderate Rain":"🌧️","Heavy Clouds":"☁️","Clear & Hot":"🌞","Hot & Sunny":"☀️",
                  "Variable":"🌤️"}.get(w["desc"],"🌤️")
    return w

# ─────────────────────────────────────────────
#  ROUTES
# ─────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/api/weather", methods=["POST"])
def get_weather():
    """Fetch weather for given city (mock or real API)."""
    data = request.get_json() or {}
    city = data.get("city", "Pune")
    weather = fetch_mock_weather(city)
    return jsonify({"success": True, "weather": weather})

@app.route("/api/analyze", methods=["POST"])
def analyze():
    """Core rule-based analysis engine."""
    data = request.get_json() or {}
    soil     = data.get("soil", "loam")
    city     = data.get("city", "Pune")
    crop     = data.get("crop", "")
    lang     = data.get("lang", "en")

    # Step 1: Weather
    weather  = fetch_mock_weather(city)
    season   = detect_season()
    temp     = weather["temp"]
    rain     = weather["rain"]
    humidity = weather["humidity"]

    # Step 2: Rules
    weather_rules = apply_weather_rules(temp, rain, humidity)
    soil_rules    = apply_soil_rules(soil)

    # Step 3: Crop recommendations
    crops = recommend_crops(soil, season, temp, rain)

    # Step 4: Fertilizer for selected/top crop
    target_crop = crop.lower() if crop else (crops[0]["crop"] if crops else "rice")
    fertilizer  = FERTILIZER_DB.get(target_crop, FERTILIZER_DB["rice"])

    # Step 5: Pest/disease alerts
    pests = PEST_DISEASE_DB.get(target_crop, [])

    # Step 6: Irrigation advice
    irrigation = SOIL_WATER_ADVICE.get(soil.lower(), SOIL_WATER_ADVICE["loam"])

    # Log to DB
    try:
        conn = get_db()
        conn.execute("INSERT INTO advisory_log (soil,location,season,crop,weather_temp,weather_rain,weather_hum,created_at) VALUES(?,?,?,?,?,?,?,?)",
                     (soil, city, season, target_crop, temp, rain, humidity, datetime.now().isoformat()))
        conn.commit()
        conn.close()
    except: pass

    return jsonify({
        "success": True,
        "weather": weather,
        "season": season,
        "weather_rules": weather_rules,
        "soil_rules": soil_rules,
        "crops": crops,
        "fertilizer": {"crop": target_crop, **fertilizer},
        "pests": pests,
        "irrigation": irrigation,
        "schemes": GOVT_SCHEMES,
    })

@app.route("/api/feedback", methods=["POST"])
def feedback():
    """Store farmer feedback."""
    data = request.get_json() or {}
    try:
        conn = get_db()
        conn.execute("INSERT INTO feedback (session_id,rating,crop,comment,created_at) VALUES(?,?,?,?,?)",
                     (data.get("session_id","guest"), data.get("rating",""), data.get("crop",""), data.get("comment",""), datetime.now().isoformat()))
        conn.commit()
        conn.close()
        return jsonify({"success": True, "message": "Feedback saved! Dhanyawad 🙏"})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/crops", methods=["GET"])
def list_crops():
    return jsonify({"crops": list(CROP_DB.keys())})

# ─────────────────────────────────────────────
#  SMART CROP DECISION SIMULATOR (new blueprint)
# ─────────────────────────────────────────────
try:
    from routes.simulator import simulator_bp
    app.register_blueprint(simulator_bp)
    logger.info("Smart Crop Decision Simulator blueprint registered.")
except Exception as e:
    # The original 7-step advisory flow must keep working even if the new
    # module's dependencies (scikit-learn/xgboost/models) aren't installed
    # or the model files haven't been trained yet.
    logger.warning(f"Decision Simulator blueprint NOT loaded ({e}). "
                    f"Original advisory endpoints remain fully functional.")

try:
    from routes.image_validation import image_validation_bp
    app.register_blueprint(image_validation_bp)
    logger.info("Image Validation blueprint registered.")
except Exception as e:
    logger.warning(f"Image Validation blueprint NOT loaded ({e}). "
                    f"Original advisory endpoints remain fully functional.")

# ─────────────────────────────────────────────
#  STARTUP
# ─────────────────────────────────────────────
with app.app_context():
    init_db()

if __name__ == "__main__":
    print("🌱 KrishiMitra Smart Advisory System")
    print("   Open: http://localhost:5000")
    app.run(debug=True, port=5000)
