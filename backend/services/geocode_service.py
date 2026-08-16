"""
Geocoding Service — OpenStreetMap Nominatim
=============================================
API: Nominatim Search API
Docs: https://nominatim.org/release-docs/latest/api/Search/
Auth: none required
Policy: https://operations.osmfoundation.org/policies/nominatim/
  - Max 1 request/second
  - Must set a descriptive, unique User-Agent identifying the application
  - No heavy/bulk usage; results should be cached, not re-fetched repeatedly

This module enforces the 1 req/sec limit with a simple in-process throttle
and caches results in-memory (village/city name -> lat/lon) for the life of
the process, so the same place is never looked up twice in one run.
"""
import time
import threading
import requests

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
REQUEST_TIMEOUT = 6
USER_AGENT = "KrishiMitra-CropAdvisory/1.0 (final-year-project; contact: krishimitra.project@example.com)"

_last_request_time = 0.0
_lock = threading.Lock()
_cache = {}


def _throttle():
    global _last_request_time
    with _lock:
        elapsed = time.time() - _last_request_time
        if elapsed < 1.0:
            time.sleep(1.0 - elapsed)
        _last_request_time = time.time()


def geocode(place: str, country_bias: str = "India"):
    """
    Resolve a free-text place name (village/city/district) to lat/lon.
    Returns None if not found or on request failure - caller should fall
    back to manual lat/lon entry or a default location.
    """
    key = place.strip().lower()
    if key in _cache:
        return _cache[key]

    query = f"{place}, {country_bias}" if country_bias else place
    params = {"q": query, "format": "json", "limit": 1, "addressdetails": 0}
    headers = {"User-Agent": USER_AGENT}

    _throttle()
    try:
        resp = requests.get(NOMINATIM_URL, params=params, headers=headers, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        results = resp.json()
    except (requests.RequestException, ValueError):
        return None

    if not results:
        return None

    result = {
        "lat": float(results[0]["lat"]),
        "lon": float(results[0]["lon"]),
        "display_name": results[0].get("display_name", place),
    }
    _cache[key] = result
    return result
