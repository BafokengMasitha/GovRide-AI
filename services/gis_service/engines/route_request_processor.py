"""
gis_service/engines/route_request_processor.py
-----------------------------------------------
Responsible for:
  1. Validating the destination input (text/place name/district)
  2. Querying the Nominatim geocoder (OpenStreetMap) to convert
     destination text → GPS coordinates
  3. Returning a Coordinates object for use by the Terrain Analysis Engine

Design reference:
  "Route Request Processor:
   - Receives destination (text/place name/district)
   - Validates destination format
   - Queries Google Maps to convert destination → coordinates
   - Sends coordinates to Terrain Analysis Engine"

  We use Nominatim (OpenStreetMap) instead of Google Maps.
  Nominatim is free, requires no API key, and has excellent coverage
  of Lesotho including all district towns and rural areas.

  Nominatim Usage Policy:
    - Maximum 1 request per second
    - Must include a valid User-Agent header
    - No bulk geocoding (batch requests)
    - Reference: https://operations.osmfoundation.org/policies/nominatim/

Known Lesotho Locations (fallback cache):
  When the API is unavailable or returns no result, we fall back to a
  hardcoded cache of known Lesotho locations. This ensures the system
  continues to function during network outages.
"""

import time
import logging
import httpx
from typing import Optional

logger = logging.getLogger(__name__)

from gis_service.models import Coordinates


# ===========================================================================
# CONSTANTS
# ===========================================================================

NOMINATIM_BASE_URL  = "https://nominatim.openstreetmap.org/search"
NOMINATIM_USER_AGENT = "GovRide-AI/1.0 (government fleet management system, Lesotho)"
REQUEST_TIMEOUT     = 10   # seconds
RATE_LIMIT_DELAY    = 1.1  # seconds between requests (Nominatim policy: 1 req/sec)

# Lesotho bounding box — biases results to Lesotho
# Southwest: -30.6°S, 27.0°E  |  Northeast: -28.6°S, 29.5°E
LESOTHO_VIEWBOX     = "27.0,-30.6,29.5,-28.6"


# ===========================================================================
# KNOWN LESOTHO LOCATIONS CACHE
# Fallback when Nominatim is unavailable or returns no result.
# Coordinates sourced from OpenStreetMap.
# ===========================================================================

LESOTHO_LOCATIONS: dict[str, Coordinates] = {
    # Capital
    "maseru":             Coordinates(latitude=-29.3167, longitude=27.4833, place_name="Maseru"),

    # District headquarters
    "thaba-tseka":        Coordinates(latitude=-29.5229, longitude=28.6054, place_name="Thaba-Tseka"),
    "thaba tseka":        Coordinates(latitude=-29.5229, longitude=28.6054, place_name="Thaba-Tseka"),
    "mokhotlong":         Coordinates(latitude=-29.2833, longitude=29.0667, place_name="Mokhotlong"),
    "qacha's nek":        Coordinates(latitude=-30.1167, longitude=28.6833, place_name="Qacha's Nek"),
    "qachas nek":         Coordinates(latitude=-30.1167, longitude=28.6833, place_name="Qacha's Nek"),
    "butha-buthe":        Coordinates(latitude=-28.7667, longitude=28.2500, place_name="Butha-Buthe"),
    "butha buthe":        Coordinates(latitude=-28.7667, longitude=28.2500, place_name="Butha-Buthe"),
    "leribe":             Coordinates(latitude=-28.8667, longitude=28.0500, place_name="Leribe"),
    "mafeteng":           Coordinates(latitude=-29.8167, longitude=27.2333, place_name="Mafeteng"),
    "mohale's hoek":      Coordinates(latitude=-30.1500, longitude=27.4667, place_name="Mohale's Hoek"),
    "mohales hoek":       Coordinates(latitude=-30.1500, longitude=27.4667, place_name="Mohale's Hoek"),
    "quthing":            Coordinates(latitude=-30.4000, longitude=27.7000, place_name="Quthing"),
    "berea":              Coordinates(latitude=-29.1333, longitude=27.8167, place_name="Berea"),

    # Notable places
    "roma":               Coordinates(latitude=-29.4500, longitude=27.7833, place_name="Roma"),
    "semonkong":          Coordinates(latitude=-29.8500, longitude=28.0500, place_name="Semonkong"),
    "katse":              Coordinates(latitude=-29.3333, longitude=28.4833, place_name="Katse"),
    "katse dam":          Coordinates(latitude=-29.3333, longitude=28.4833, place_name="Katse Dam"),
    "teyateyaneng":       Coordinates(latitude=-29.1500, longitude=27.7500, place_name="Teyateyaneng"),
    "maputsoe":           Coordinates(latitude=-28.8667, longitude=27.9000, place_name="Maputsoe"),
    "hlotse":             Coordinates(latitude=-28.8667, longitude=28.0500, place_name="Hlotse"),
    "mapoteng":           Coordinates(latitude=-29.0333, longitude=27.9167, place_name="Mapoteng"),
    "morija":             Coordinates(latitude=-29.5333, longitude=27.5167, place_name="Morija"),
    "mazenod":            Coordinates(latitude=-29.4000, longitude=27.5667, place_name="Mazenod"),
    "seshote":            Coordinates(latitude=-29.2167, longitude=28.1000, place_name="Seshote"),

    # Hospitals / health facilities
    "maseru central hospital":         Coordinates(latitude=-29.3100, longitude=27.4800, place_name="Maseru Central Hospital"),
    "thaba-tseka district hospital":   Coordinates(latitude=-29.5229, longitude=28.6054, place_name="Thaba-Tseka District Hospital"),
    "mokhotlong hospital":             Coordinates(latitude=-29.2833, longitude=29.0667, place_name="Mokhotlong Hospital"),
    "leribe district hospital":        Coordinates(latitude=-28.8667, longitude=28.0500, place_name="Leribe District Hospital"),
    "filter clinic":                   Coordinates(latitude=-29.3167, longitude=27.4833, place_name="Filter Clinic, Maseru"),
}


# ===========================================================================
# VALIDATION
# ===========================================================================

def _validate_destination(destination: str) -> list[str]:
    """
    Validates the destination string before geocoding.
    Returns a list of error messages. Empty list means valid.
    """
    errors = []

    if not destination or not destination.strip():
        errors.append("Destination cannot be empty.")
        return errors

    if len(destination.strip()) < 3:
        errors.append("Destination is too short. Please provide a place name or address.")

    if len(destination.strip()) > 200:
        errors.append("Destination is too long. Maximum 200 characters.")

    return errors


# ===========================================================================
# NOMINATIM GEOCODER
# ===========================================================================

def _query_nominatim(destination: str) -> Optional[Coordinates]:
    """
    Queries the Nominatim OpenStreetMap geocoder to convert a
    destination string into GPS coordinates.

    Design reference:
      "Queries Google Maps to convert destination → coordinates"
      We use Nominatim instead — free, no API key, excellent Lesotho coverage.

    Nominatim Usage Policy:
      - Maximum 1 request per second
      - Must include User-Agent header
      - Bias results to Lesotho using viewbox parameter

    Returns None if geocoding fails or returns no results.
    """
    params = {
        "q":              f"{destination}, Lesotho",
        "format":         "json",
        "limit":          1,
        "viewbox":        LESOTHO_VIEWBOX,
        "bounded":        0,      # Don't strictly bound — allow results outside box
        "addressdetails": 1,
    }

    headers = {
        "User-Agent": NOMINATIM_USER_AGENT,
        "Accept-Language": "en",
    }

    try:
        # Respect Nominatim rate limit
        time.sleep(RATE_LIMIT_DELAY)

        response = httpx.get(
            NOMINATIM_BASE_URL,
            params=params,
            headers=headers,
            timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        results = response.json()

        if not results:
            logger.info(f"[Nominatim] No results found for: '{destination}'")
            return None

        result = results[0]
        lat  = float(result["lat"])
        lon  = float(result["lon"])
        name = result.get("name") or result.get("display_name", "").split(",")[0]
        display = result.get("display_name", "")

        logger.info(
            f"[Nominatim] '{destination}' → "
            f"lat={lat:.4f}, lon={lon:.4f}, "
            f"name='{name}', "
            f"display='{display}'"
        )

        return Coordinates(
            latitude=lat,
            longitude=lon,
            place_name=name,
            display_name=display,
        )

    except (httpx.HTTPError, httpx.TimeoutException, KeyError, ValueError) as e:
        logger.warning(f"[Nominatim] Request failed for '{destination}': {e}")
        return None


def _lookup_known_location(destination: str) -> Optional[Coordinates]:
    """
    Looks up the destination in the hardcoded Lesotho locations cache.
    Case-insensitive partial match — "Thaba-Tseka District Hospital"
    will match "thaba-tseka".

    Used as fallback when Nominatim is unavailable or returns no result.
    """
    destination_lower = destination.strip().lower()

    # Try exact match first
    if destination_lower in LESOTHO_LOCATIONS:
        return LESOTHO_LOCATIONS[destination_lower]

    # Try partial match — destination must START with the key or key must be
    # a standalone word boundary match (prevents "maseru" matching
    # "Queen Mamohato Memorial Hospital Maseru" when the full name is more specific)
    import re
    for key, coords in LESOTHO_LOCATIONS.items():
        # Only match if destination starts with key, or key is the entire destination,
        # or key appears as a whole word at the start (not buried in a longer name)
        if destination_lower == key:
            return coords
        if destination_lower.startswith(key + " ") or destination_lower.startswith(key + ","):
            return coords
        # Allow "thaba-tseka district hospital" to match "thaba-tseka"
        if re.match(rf"^{re.escape(key)}\b", destination_lower):
            return coords

    return None


# ===========================================================================
# MAIN FUNCTION
# ===========================================================================

def resolve_coordinates(destination: str) -> dict:
    """
    Validates the destination and resolves it to GPS coordinates.

    Steps:
      1. Validate input
      2. Check known Lesotho locations cache (fast path)
      3. Query Nominatim API
      4. Fall back to cache if API fails

    Design reference:
      "Validates destination format"
      "Queries [geocoder] to convert destination → coordinates"
      "Sends coordinates to Terrain Analysis Engine"

    Returns a dict with:
      - success (bool)
      - coordinates (Coordinates | None)
      - source: "cache" | "nominatim" | None
      - errors (list[str])
    """
    # Step 1 — Validate
    errors = _validate_destination(destination)
    if errors:
        return {
            "success":     False,
            "coordinates": None,
            "source":      None,
            "errors":      errors,
        }

    # Step 2 — Check known Lesotho locations cache first.
    # Nominatim testing confirmed that rural Lesotho health facilities
    # (e.g. "Mokhotlong district hospital") return NO RESULTS from Nominatim
    # because they are not mapped in OpenStreetMap. Our verified cache is
    # the only reliable source for these destinations.
    # Nominatim is used as fallback for destinations not in our cache.
    cached = _lookup_known_location(destination)
    if cached:
        logger.info(
            f"[GIS Cache] '{destination}' → "
            f"lat={cached.latitude:.4f}, lon={cached.longitude:.4f}, "
            f"place='{cached.place_name}'"
        )
        return {
            "success":     True,
            "coordinates": cached,
            "source":      "cache",
            "errors":      [],
        }

    # Step 3 — Query Nominatim for destinations not in our cache
    # This handles any destination we haven't hardcoded — new buildings,
    # addresses, or places that Nominatim has but we don't.
    coords = _query_nominatim(destination)
    if coords:
        return {
            "success":     True,
            "coordinates": coords,
            "source":      "nominatim",
            "errors":      [],
        }

    # Step 4 — Both failed
    logger.warning(f"[GIS] Could not resolve coordinates for: '{destination}'"
    )
    return {
        "success":     False,
        "coordinates": None,
        "source":      None,
        "errors":      [
            f"Could not resolve coordinates for '{destination}'. "
            "Please check the destination name and try again."
        ],
    }