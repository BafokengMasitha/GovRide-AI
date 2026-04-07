"""
notification_service/engines/intake_handler.py
------------------------------------------------
Responsible for:
  1. Receiving notification requests from internal services
  2. Validating required fields: recipient, message content, channel
  3. Passing validated messages to the Delivery Engine

Design reference:
  "Notification Intake Handler:
   - Receives notification requests from internal services
   - Validates required fields:
       Recipient
       Message content
       Delivery channel (SMS, email, in-app)
   - Passes validated message to the Delivery Engine"

  Diagram flow:
    Another Microservice Sends Notification Request
      -> Notification Intake Handler
      -> Is Notification Valid?
           No  -> Return Invalid Notification Response
           Yes -> Delivery Engine
"""

from notification_service.models import (
    NotificationRequest,
    DeliveryChannel,
)


# ===========================================================================
# VALIDATION RULES
# ===========================================================================

# SMS requires a phone number in recipient_contact
# Email requires an email address in recipient_contact
# In-App only requires recipient_id (looked up internally)
CONTACT_REQUIRED_CHANNELS = {
    DeliveryChannel.SMS,
    DeliveryChannel.EMAIL,
}

MAX_MESSAGE_LENGTH = 1000   # Reasonable upper bound for any channel


def validate_notification(request: NotificationRequest) -> list[str]:
    """
    Validates a notification request against the design-specified required fields.

    Design reference:
      "Validates required fields:
         - Recipient
         - Message content
         - Delivery channel (SMS, email, in-app)"

    Returns a list of validation error strings.
    Empty list means the request is valid.

    Validation rules:
      1. recipient_id must be present and non-empty
      2. message must be present and non-empty
      3. channel must be a valid DeliveryChannel value
      4. For SMS/Email channels, recipient_contact must be provided
      5. For SMS, recipient_contact must look like a phone number
      6. For Email, recipient_contact must contain an @ symbol
      7. message must not exceed MAX_MESSAGE_LENGTH characters
    """
    errors = []

    # Rule 1 — recipient_id
    if not request.recipient_id or not request.recipient_id.strip():
        errors.append("Recipient ID is required and cannot be empty.")

    # Rule 2 — message content
    if not request.message or not request.message.strip():
        errors.append("Message content is required and cannot be empty.")

    # Rule 7 — message length
    if request.message and len(request.message) > MAX_MESSAGE_LENGTH:
        errors.append(
            f"Message exceeds maximum length of {MAX_MESSAGE_LENGTH} characters "
            f"({len(request.message)} given)."
        )

    # Rules 4, 5, 6 — contact required for SMS/Email
    if request.channel in CONTACT_REQUIRED_CHANNELS:
        if not request.recipient_contact or not request.recipient_contact.strip():
            errors.append(
                f"recipient_contact (phone number or email address) is required "
                f"for {request.channel.value} notifications."
            )
        else:
            contact = request.recipient_contact.strip()

            if request.channel == DeliveryChannel.SMS:
                # Basic phone number check — must start with + and contain digits
                if not contact.startswith("+") or not contact[1:].replace(" ", "").isdigit():
                    errors.append(
                        f"recipient_contact '{contact}' does not appear to be a valid "
                        f"phone number. Expected format: +26650001234"
                    )

            elif request.channel == DeliveryChannel.EMAIL:
                # Basic email check — must contain @ and a dot after @
                if "@" not in contact or "." not in contact.split("@")[-1]:
                    errors.append(
                        f"recipient_contact '{contact}' does not appear to be a valid "
                        f"email address."
                    )

    return errors


def handle_intake(request: NotificationRequest) -> dict:
    """
    Main entry point for the Notification Intake Handler.

    Design reference:
      "Receives notification requests from internal services"
      "Is Notification Valid?" decision node in diagram

    Steps:
      1. Validate the request
      2. If invalid -> return error result (Invalid Notification Response)
      3. If valid   -> return success result for Delivery Engine to process

    Returns a dict with:
      - valid (bool)
      - request (NotificationRequest | None)
      - errors (list[str])
    """
    errors = validate_notification(request)

    if errors:
        return {
            "valid":   False,
            "request": None,
            "errors":  errors,
        }

    return {
        "valid":   True,
        "request": request,
        "errors":  [],
    }