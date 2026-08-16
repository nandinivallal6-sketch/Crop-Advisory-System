"""
Weather Service — Open-Meteo integration
=========================================
API: Open-Meteo Forecast API
Docs: https://open-meteo.com/en/docs
Auth: none required (free, non-commercial use, verified working with no API key)
Rate limits: ~10,000 calls/day on the free tier (no key, no card)
Fallback: if the request fails/times out, caller should fall back to the
          existing mock weather (fetch_mock_weather in app.py) or manual input.
"""
import requests

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
REQUEST_TIMEOUT = 6  # seconds


def get_live_weather(lat: float, lon: float):
    """
    Fetch current + short forecast weather for a lat/lon from Open-Meteo.
    Returns a dict shaped like the existing mock weather object so the
    frontend/rule-engine can consume it without changes, OR raises on failure
    so the caller can decide the fallback.
    """
    params = {
        "latitude": lat,
        "longitude": lon,
        "current": "temperature_2m,relative_humidity_2m,precipitation,wind_speed_10m,weather_code",
        "daily": "precipitation_sum,temperature_2m_max,temperature_2m_min",
        "timezone": "auto",
        "forecast_days": 7,
    }
    resp = requests.get(OPEN_METEO_URL, params=params, timeout=REQUEST_TIMEOUT)
    resp.raise_for_status()
    data = resp.json()

    current = data.get("current", {})
    daily = data.get("daily", {})

    # Open-Meteo gives precipitation in mm for the current hour; for a
    # daily-scale "rainfall" figure (comparable to the old mock's mm/day
    # value) we use today's precipitation_sum from the daily block.
    rain_today = (daily.get("precipitation_sum") or [current.get("precipitation", 0)])[0]

    return {
        "temp": round(current.get("temperature_2m", 0), 1),
        "humidity": round(current.get("relative_humidity_2m", 0)),
        "rain": round(rain_today or 0, 1),
        "wind_speed": round(current.get("wind_speed_10m", 0), 1),
        "weather_code": current.get("weather_code"),
        "forecast_7day": {
            "dates": daily.get("time", []),
            "rain_mm": daily.get("precipitation_sum", []),
            "temp_max": daily.get("temperature_2m_max", []),
            "temp_min": daily.get("temperature_2m_min", []),
        },
        "source": "open-meteo",
    }


def describe_weather_code(code):
    """Minimal WMO weather code -> description mapping for display."""
    mapping = {
        0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
        45: "Fog", 48: "Depositing rime fog",
        51: "Light drizzle", 53: "Moderate drizzle", 55: "Dense drizzle",
        61: "Slight rain", 63: "Moderate rain", 65: "Heavy rain",
        71: "Slight snow", 73: "Moderate snow", 75: "Heavy snow",
        80: "Rain showers", 81: "Moderate rain showers", 82: "Violent rain showers",
        95: "Thunderstorm", 96: "Thunderstorm with hail", 99: "Severe thunderstorm with hail",
    }
    return mapping.get(code, "Variable")
