"""
Market Price Service — data.gov.in (Agmarknet mandi prices)
==============================================================
API: "Variety-wise Daily Market Prices Data of Commodity"
Resource ID: 9ef84268-d588-465a-a308-a864a43d0070
Portal page: https://www.data.gov.in/resource/variety-wise-daily-market-prices-data-commodity
Endpoint: https://api.data.gov.in/resource/{resource_id}
Auth: requires a free api-key (self-signup at https://data.gov.in -> My Account -> API Key)
Params: state, district, market, commodity (all optional filters), format=json, limit, offset

Because this key is personal/free-tier and rate-limited, and because a
final-year demo must work without internet access in a viva room, this
service ALWAYS has a local fallback: backend/database/market_fallback.csv,
seeded with representative Maharashtra mandi prices for the 14 crops this
project already supports. Every response is labeled with its `source` field
("data.gov.in" or "local_fallback") so the frontend/report never presents
fallback numbers as if they were live.
"""
import csv
import os
import requests

DATA_GOV_IN_RESOURCE_ID = "9ef84268-d588-465a-a308-a864a43d0070"
DATA_GOV_IN_BASE_URL = f"https://api.data.gov.in/resource/{DATA_GOV_IN_RESOURCE_ID}"
REQUEST_TIMEOUT = 6

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FALLBACK_CSV = os.path.join(HERE, "database", "market_fallback.csv")

_fallback_cache = None


def _load_fallback():
    global _fallback_cache
    if _fallback_cache is not None:
        return _fallback_cache
    rows = []
    if os.path.exists(FALLBACK_CSV):
        with open(FALLBACK_CSV, newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                rows.append(row)
    _fallback_cache = rows
    return rows


def get_market_price(crop: str, state: str = None, district: str = None, api_key: str = None):
    """
    Look up mandi price info for a crop. Tries the live data.gov.in API
    first (only if an API key is configured); falls back to the local CSV
    on any failure, missing key, or empty result.
    Returns dict with min_price, max_price, modal_price, unit, source, date.
    """
    crop_l = crop.strip().lower()

    if api_key:
        try:
            params = {
                "api-key": api_key,
                "format": "json",
                "limit": 5,
                "filters[commodity]": crop.title(),
            }
            if state:
                params["filters[state]"] = state
            if district:
                params["filters[district]"] = district

            resp = requests.get(DATA_GOV_IN_BASE_URL, params=params, timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()
            data = resp.json()
            records = data.get("records", [])
            if records:
                r = records[0]
                return {
                    "crop": crop_l,
                    "state": r.get("state"),
                    "district": r.get("district"),
                    "market": r.get("market"),
                    "min_price": _to_float(r.get("min_price")),
                    "max_price": _to_float(r.get("max_price")),
                    "modal_price": _to_float(r.get("modal_price")),
                    "unit": "Rs/Quintal",
                    "price_date": r.get("arrival_date") or r.get("price_date"),
                    "source": "data.gov.in",
                }
        except (requests.RequestException, ValueError, KeyError):
            pass  # fall through to local fallback

    # Local fallback
    for row in _load_fallback():
        if row["crop"].strip().lower() == crop_l:
            if state and row["state"].strip().lower() != state.strip().lower():
                continue
            return {
                "crop": crop_l,
                "state": row["state"],
                "district": row["district"],
                "market": row["market"],
                "min_price": float(row["min_price"]),
                "max_price": float(row["max_price"]),
                "modal_price": float(row["modal_price"]),
                "unit": row["unit"],
                "price_date": row["price_date"],
                "source": "local_fallback",
            }

    return None


def _to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None
