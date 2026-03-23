# Implements trip execution and authentication functionality for starting and ending trips.
import secrets
import base64
import qrcode
from io import BytesIO
from datetime import datetime, timedelta
from .models import TripRequest
from .engines.trip_request_processor import TRIP_REQUESTS

def generate_trip_token(trip_id: str, mode="qr") -> dict | str:
    """
    Generates a secure 6-character token for the employee.
    Default mode is QR, but the employee can choose text.
    The token expires after 4 hours and is stored in the trip itself.
    """
    trip = next((t for t in TRIP_REQUESTS if t.request_id == trip_id), None)
    if not trip or trip.status != "allocated":
        return f"Trip {trip_id} is not ready for authentication."

    # Generate token
    token = secrets.token_urlsafe(6)
    expiry = datetime.now() + timedelta(hours=4)

    # Store token and expiry directly in trip object
    trip.token = token
    trip.token_expiry = expiry
    trip.token_mode = mode

    # Generate QR if requested
    if mode == "qr":
        qr_image = generate_qr_image(token)
        return {
            "trip_id": trip_id,
            "mode": "qr",
            "qr_code_base64": qr_image,
            "token_validity_hours": 4
        }
    else:
        return {
            "trip_id": trip_id,
            "mode": "text",
            "token": token,
            "token_validity_hours": 4
        }

def generate_qr_image(token: str) -> str:
    """Generates a base64-encoded QR code for frontend display."""
    qr = qrcode.QRCode(version=1, box_size=10, border=4)
    qr.add_data(token)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")

    buffered = BytesIO()
    img.save(buffered, format="PNG")
    return base64.b64encode(buffered.getvalue()).decode("utf-8")

def driver_authenticate_trip(trip_id: str, token: str) -> str:
    """
    The driver enters or scans the token to start the trip.
    """
    trip = next((t for t in TRIP_REQUESTS if t.request_id == trip_id), None)

    if not trip or trip.status != "allocated":
        return f"Trip {trip_id} cannot be started."

    if not getattr(trip, "token", None) or not getattr(trip, "token_expiry", None):
        return "No token has been issued yet."

    if datetime.now() > trip.token_expiry:
        trip.token = None
        trip.token_expiry = None
        trip.token_mode = None
        return "Token expired. Please request a new one."

    if token != trip.token:
        return "Invalid token."

    # Start the trip
    trip.status = "ongoing"
    trip.start_time = datetime.now()

    # Clear token after successful authentication
    trip.token = None
    trip.token_expiry = None
    trip.token_mode = None

    return f"Trip {trip_id} has started at {trip.start_time}."

def end_trip(trip_id: str) -> str:
    """
    Mark a trip as completed and record its end time.
    """
    trip = next((t for t in TRIP_REQUESTS if t.request_id == trip_id), None)
    if not trip or trip.status != "ongoing":
        return f"Trip {trip_id} is not ongoing."

    trip.status = "completed"
    trip.end_time = datetime.now()
    return f"Trip {trip_id} completed at {trip.end_time}."
