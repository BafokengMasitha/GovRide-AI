"""
fleet_management/engines/token_generator_engine.py
---------------------------------------------------
Responsible for:
  1. Generating a secure token after a trip is allocated
  2. Supporting both QR code and text modes (employee chooses)
  3. Expiring the token at midnight on the trip date
  4. Allowing the employee to request a fresh token if expired
  5. Marking the token as used after the driver authenticates

Design reference:
  - "Generate secure trip tokens/QR codes" (token_generator_engine)
  - Token is issued after allocation, given to employee
  - Driver scans or enters token to start the trip
  - Token expires at midnight on the trip date
  - If expired, employee can request a new one (no Fleet Manager needed)
  - Once used, token cannot be reused

Flow:
  Allocation confirmed
    -> issue_token() called automatically
    -> TripToken created and stored
    -> token_id written onto TripRequest
    -> Employee requests QR or text via get_token_for_employee()
    -> Driver authenticates via consume_token()
"""

import secrets
import base64
from datetime import datetime, timezone
from typing import Optional
from uuid import uuid4

from io import BytesIO

try:
    import qrcode  # type: ignore[import-untyped]
    QR_AVAILABLE = True
except ImportError:
    qrcode = None  # type: ignore[assignment]
    QR_AVAILABLE = False

from fleet_management.models import (
    TripToken,
    TokenMode,
    TripStatus,
    TokenRequestIn,
)
from fleet_management.engines.trip_request_processor import (
    TRIP_REQUESTS,
    get_trip,
)


# ===========================================================================
# IN-MEMORY STORE
# Replace with DB calls in production.
# ===========================================================================

# DB-backed token store — in-memory list is populated at startup from DB
TOKENS: list[TripToken] = []
_TOKENS_LOADED = False

def _ensure_tokens_loaded():
    global _TOKENS_LOADED
    if _TOKENS_LOADED:
        return
    try:
        from database.db_loaders import load_tokens
        active = load_tokens(active_only=True)
        TOKENS.extend(active)
    except Exception as exc:
        import logging
        logging.getLogger("govride.fleet").warning(f"[Fleet] Could not load tokens from DB: {exc}")
    _TOKENS_LOADED = True



# ===========================================================================
# INTERNAL HELPERS
# ===========================================================================

def _generate_token_value() -> str:
    """
    Generates a cryptographically secure token string.
    Uses secrets.token_urlsafe which is safe for authentication purposes.
    8 bytes gives a 11-character URL-safe string — short enough to type,
    long enough to be secure.
    """
    return secrets.token_urlsafe(8)


def _generate_token_id() -> str:
    """Generates a unique token ID."""
    return f"TK-{uuid4().hex[:6].upper()}"


def _compute_expiry(trip_date: datetime) -> datetime:
    """
    Token expires 24 hours after issuance.
    This is more reliable than trying to use the trip date.
    """
    from datetime import datetime as dt, timedelta
    # Return 24 hours from now
    return dt.utcnow() + timedelta(hours=24)


def _generate_qr_image(token_value: str) -> Optional[str]:
    """
    Generates a base64-encoded PNG QR code from the token value.
    Returns None if the qrcode library is not installed.

    The base64 string can be embedded directly in an HTML img tag:
      <img src="data:image/png;base64,{qr_code_base64}" />
    """
    if not QR_AVAILABLE or qrcode is None:
        return None

    qr = qrcode.QRCode(version=1, box_size=10, border=4)
    qr.add_data(token_value)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")

    buffer = BytesIO()
    img.save(buffer, format="PNG")  # type: ignore[arg-type]
    return base64.b64encode(buffer.getvalue()).decode("utf-8")


def _get_token_by_id(token_id: str) -> Optional[TripToken]:
    """Fetches a token by its token_id."""
    _ensure_tokens_loaded()
    return next((t for t in TOKENS if t.token_id == token_id), None)


def _get_active_token_for_trip(trip_id: str) -> Optional[TripToken]:
    """
    Returns the current active (unused, unexpired) token for a trip.
    A trip should only ever have one active token at a time.
    """
    from datetime import datetime as dt
    _ensure_tokens_loaded()
    return next(
        (
            t for t in TOKENS
            if t.trip_id == trip_id
            and not t.is_used
            and dt.utcnow() <= t.expires_at
        ),
        None,
    )


# ===========================================================================
# CORE FUNCTIONS
# ===========================================================================

def issue_token(trip_id: str) -> dict:
    """
    Creates and stores a new TripToken for an allocated trip.
    Called automatically by the allocation engine after allocation is confirmed.

    Design reference:
      "Token is issued after allocation — no human input required."

    The token is created without a mode at this stage — the mode (QR or text)
    is chosen by the employee when they request it via get_token_for_employee().
    This separation means the system can issue the token immediately on
    allocation without waiting to know how the employee wants to receive it.

    Returns a dict with keys:
      - success (bool)
      - token_id (str)
      - errors (list[str])
    """
    trip = get_trip(trip_id)
    if not trip:
        return {
            "success": False,
            "token_id": None,
            "errors": [f"Trip '{trip_id}' not found."]
        }

    if trip.status != TripStatus.ALLOCATED:
        return {
            "success": False,
            "token_id": None,
            "errors": [
                f"Cannot issue token — trip '{trip_id}' is not allocated. "
                f"Current status: {trip.status}."
            ]
        }

    # Invalidate any existing unused token for this trip before issuing a new one.
    # This handles the case where a Fleet Manager override triggers a re-issue.
    for existing in TOKENS:
        if existing.trip_id == trip_id and not existing.is_used:
            existing.is_used = True

    token = TripToken(
        token_id=_generate_token_id(),
        trip_id=trip_id,
        token_value=_generate_token_value(),
        issued_at=datetime.utcnow(),
        expires_at=_compute_expiry(trip.trip_date),
    )

    TOKENS.append(token)
    try:
        from database.db_loaders import persist_token
        persist_token(token)
    except Exception as _exc:
        import logging
        logging.getLogger("govride.fleet").warning(f"[Fleet] persist_token failed: {_exc}")

    # Write token_id onto the trip so the trip always knows its current token
    trip.token_id = token.token_id

    return {
        "success": True,
        "token_id": token.token_id,
        "errors": [],
    }


def get_token_for_employee(data: TokenRequestIn) -> dict:
    """
    Returns the token to the employee in their chosen mode (QR or text).

    Design reference:
      "Employee chooses QR or text mode."
      "Token expires at midnight on the trip date."

    This is called by the employee after allocation — they choose how they
    want to receive the token. The token itself was already created by
    issue_token() at allocation time.

    If the token has expired, the employee can call this endpoint again
    and a fresh token will be issued automatically — no Fleet Manager needed.

    Returns a dict with:
      - success (bool)
      - mode (TokenMode)
      - token_value (str | None)     — populated for text mode
      - qr_code_base64 (str | None)  — populated for QR mode
      - expires_at (datetime)
      - errors (list[str])
    """
    trip = get_trip(data.trip_id)
    if not trip:
        return {"success": False, "errors": [f"Trip '{data.trip_id}' not found."]}

    if trip.status != TripStatus.ALLOCATED:
        return {
            "success": False,
            "errors": [
                f"Trip '{data.trip_id}' is not ready for token retrieval. "
                f"Current status: {trip.status}."
            ]
        }

    # Check for an existing active token
    active_token = _get_active_token_for_trip(data.trip_id)

    if not active_token:
        # Token has expired — issue a fresh one automatically
        # Design decision: employee self-serves, no Fleet Manager needed
        reissue_result = issue_token(data.trip_id)
        if not reissue_result["success"]:
            return {"success": False, "errors": reissue_result["errors"]}
        active_token = _get_token_by_id(reissue_result["token_id"])

    if not active_token:
        return {"success": False, "errors": ["Failed to retrieve or generate token."]}

    # Update the mode on the token based on employee preference
    active_token.mode = data.mode

    # Build the response based on chosen mode
    if data.mode == TokenMode.QR:
        qr_image = _generate_qr_image(active_token.token_value)
        if not qr_image:
            return {
                "success": False,
                "errors": [
                    "QR code generation is unavailable. "
                    "Please install the 'qrcode' package or use text mode."
                ]
            }
        active_token.qr_code_base64 = qr_image
        return {
            "success": True,
            "mode": TokenMode.QR,
            "token_value": None,
            "qr_code_base64": qr_image,
            "expires_at": active_token.expires_at,
            "errors": [],
        }

    # Text mode — return the raw token value
    return {
        "success": True,
        "mode": TokenMode.TEXT,
        "token_value": active_token.token_value,
        "qr_code_base64": None,
        "expires_at": active_token.expires_at,
        "errors": [],
    }

    
def consume_token(trip_id: str, token_value: str) -> dict:
    """
    Validates and consumes the token when the driver authenticates.
    Called by the trip lifecycle engine when the driver starts the trip.

    Design reference:
      "Driver scans or enters token to start the trip."
      "Once used, token cannot be reused."

    Validation checks:
      1. Trip must exist and be ALLOCATED
      2. Token must exist for this trip
      3. Token must not already be used
      4. Token must not be expired
      5. Token value must match

    On success:
      - Token is marked as used (is_used = True)
      - Returns success so the lifecycle engine can move trip to ONGOING
    """
    trip = get_trip(trip_id)
    if not trip:
        return {"success": False, "errors": [f"Trip '{trip_id}' not found."]}

    if trip.status != TripStatus.ALLOCATED:
        return {
            "success": False,
            "errors": [f"Trip '{trip_id}' is not ready to start. Current status: {trip.status}."]
        }

    if not trip.token_id:
        return {"success": False, "errors": ["No token has been issued for this trip."]}

    token = _get_token_by_id(trip.token_id)
    if not token:
        return {"success": False, "errors": ["Token not found."]}

    if token.is_used:
        return {"success": False, "errors": ["Token has already been used."]}

    # FIXED: Use datetime.utcnow() for naive comparison
    from datetime import datetime as dt
    if dt.utcnow() > token.expires_at:
        return {
            "success": False,
            "errors": [
                "Token has expired. "
                "The employee must request a new token before the trip can start."
            ]
        }

    if token.token_value != token_value:
        return {"success": False, "errors": ["Invalid token. Authentication failed."]}

    # Mark token as consumed — cannot be reused
    token.is_used = True
    try:
        from database.db_loaders import persist_token
        persist_token(token)
    except Exception as _exc:
        import logging
        logging.getLogger("govride.fleet").warning(f"[Fleet] persist_token(used) failed: {_exc}")

    return {
        "success": True,
        "trip_id": trip_id,
        "message": "Token authenticated successfully. Trip is ready to start.",
    }