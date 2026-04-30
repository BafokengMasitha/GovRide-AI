"""
report_service/engines/report_store.py
----------------------------------------
Responsible for:
  1. Indexing generated reports by trip ID
  2. Serving PDF files for download
  3. Providing report listing for the dashboard

Design reference:
  "Report Store:
   - Saves generated PDFs to the file system
   - Indexes reports by trip ID for fast retrieval
   - Serves PDF files via GET /reports/download/{trip_id}
   - Provides a report listing endpoint for dashboard display
   - Triggers a notification via the Notification Service when
     a billing-linked report is ready"

Storage:
  Development: local /reports/ directory + in-memory index
  Production: object storage (S3/MinIO) + database index
"""

import logging
import os
from datetime import datetime
from uuid import uuid4
from typing import Optional

from report_service.models import ReportRecord
from report_service.engines.report_request_processor import fetch_report_data
from report_service.engines.pdf_generation_engine import generate_pdf

logger = logging.getLogger(__name__)


# ===========================================================================
# IN-MEMORY INDEX
# Production: replace with database table
# ===========================================================================

# trip_id -> ReportRecord (most recent report per trip)
REPORT_INDEX: dict[str, ReportRecord] = {}


# ===========================================================================
# MAIN FUNCTION — generate + store + notify
# ===========================================================================

def generate_and_store(trip_id: str, requested_by: Optional[str] = None, role: str = "fleet_manager") -> dict:
    """
    Full pipeline: fetch data → compile → generate PDF → store + notify.

    Design reference:
      "PDF Generation Engine renders → Report Store saves →
       Notification Service triggered when billing-linked report is ready"
    """
    # Step 1 — Fetch all report data
    fetch_result = fetch_report_data(trip_id)
    if not fetch_result["success"]:
        return {
            "success": False,
            "errors":  fetch_result["errors"],
        }

    # Step 2 — Generate PDF
    # Admin Managers see: Trip Summary, Route, Vehicle & Driver, Billing
    # Fleet Managers see: all 6 sections including Terrain Analysis and Lifecycle Timeline
    is_fleet_manager = (role == "fleet_manager")
    pdf_result = generate_pdf(
        fetch_result["data"],
        include_terrain  = is_fleet_manager,
        include_timeline = is_fleet_manager,
    )
    if not pdf_result["success"]:
        return {
            "success": False,
            "errors":  pdf_result["errors"],
        }

    # Step 3 — Store index record
    trip_data   = fetch_result["data"]["trip"]
    ministry_id = trip_data.get("ministry_id")

    record = ReportRecord(
        report_id    = pdf_result["report_id"],
        trip_id      = trip_id,
        ministry_id  = ministry_id,
        file_path    = pdf_result["file_path"],
        file_name    = pdf_result["file_name"],
        size_bytes   = pdf_result["size_bytes"],
        generated_by = requested_by,
    )
    REPORT_INDEX[trip_id] = record

    logger.info(
        f"[ReportStore] Stored {record.report_id} for trip {trip_id} "
        f"({pdf_result['size_bytes']} bytes)"
    )

    # Step 4 — Notify if billing record is linked
    billing = fetch_result["data"].get("billing")
    if billing and trip_data.get("approved_by") and \
       not str(trip_data.get("approved_by", "")).startswith("AUTO:"):
        try:
            from fleet_management.engines.notification_helper import notify
            notify(
                recipient_id = trip_data["approved_by"],
                message_type = "general",
                message      = (
                    f"Trip report {record.report_id} for trip {trip_id} "
                    f"to {trip_data.get('destination','—')} is ready. "
                    f"Download from Trip Reports."
                ),
                trip_id = trip_id,
            )
        except Exception as e:
            logger.warning(f"[ReportStore] Notification failed: {e}")

    return {
        "success":    True,
        "report_id":  record.report_id,
        "trip_id":    trip_id,
        "file_name":  record.file_name,
        "size_bytes": record.size_bytes,
        "message":    f"Report generated successfully ({record.size_bytes} bytes).",
    }


# ===========================================================================
# RETRIEVAL
# ===========================================================================

def get_report_for_trip(trip_id: str) -> Optional[ReportRecord]:
    """Returns the most recent report for a trip, or None."""
    return REPORT_INDEX.get(trip_id)


def get_all_reports() -> list[ReportRecord]:
    """Returns all reports, most recent first."""
    return sorted(
        REPORT_INDEX.values(),
        key=lambda r: r.generated_at,
        reverse=True
    )


def get_reports_for_ministry(ministry_id: str) -> list[ReportRecord]:
    """Returns all reports for a specific ministry."""
    return [r for r in get_all_reports() if r.ministry_id == ministry_id]


def report_exists(trip_id: str) -> bool:
    """Returns True if a report has already been generated for this trip."""
    record = REPORT_INDEX.get(trip_id)
    if not record:
        return False
    return os.path.exists(record.file_path)


def get_file_path(trip_id: str) -> Optional[str]:
    """Returns the file path for a trip's report, or None if not found."""
    record = REPORT_INDEX.get(trip_id)
    if not record:
        return None
    if not os.path.exists(record.file_path):
        return None
    return record.file_path