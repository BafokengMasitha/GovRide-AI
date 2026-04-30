"""
report_service/api/report_api.py
----------------------------------
FastAPI router for the Report Service.

Report sections by role:
  Fleet Manager  — all 6 sections (Trip Summary, Route, Vehicle & Driver,
                   Terrain Analysis, Billing, Lifecycle Timeline)
  Admin Manager  — 4 sections only (Trip Summary, Route, Vehicle & Driver, Billing)
                   Terrain Analysis and Lifecycle Timeline are Fleet Manager tools.

Endpoints:
  POST /reports/generate/{trip_id}  -- generate PDF report
  GET  /reports/download/{trip_id}  -- download PDF file
  GET  /reports/list                -- list all generated reports
  GET  /reports/health              -- health check
"""

import os
from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import FileResponse

from report_service.engines.report_store import (
    generate_and_store,
    get_report_for_trip,
    get_all_reports,
    get_file_path,
    report_exists,
)

router = APIRouter(prefix="/reports", tags=["Report Service"])


@router.post("/generate/{trip_id}", status_code=status.HTTP_200_OK)
def generate_report(
    trip_id: str,
    role: str = Query(default="fleet_manager", description="Requesting user role — controls which sections appear"),
):
    result = generate_and_store(trip_id, role=role)
    if not result["success"]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=result["errors"][0] if result["errors"] else "Report generation failed.",
        )
    return result


@router.get("/download/{trip_id}")
def download_report(
    trip_id: str,
    role: str = Query(default="fleet_manager", description="Requesting user role"),
):
    # Always regenerate with correct role sections
    result = generate_and_store(trip_id, role=role)
    if not result["success"]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=result["errors"][0] if result["errors"] else "Could not generate report.",
        )

    file_path = get_file_path(trip_id)
    if not file_path:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Report file for trip '{trip_id}' not found on disk.",
        )

    record = get_report_for_trip(trip_id)
    fname  = record.file_name if record else f"GovRide-Report-{trip_id}.pdf"
    return FileResponse(
        path       = file_path,
        media_type = "application/pdf",
        filename   = fname,
        headers    = {"Content-Disposition": f"attachment; filename={fname}"},
    )


@router.get("/list", status_code=status.HTTP_200_OK)
def list_reports():
    reports = get_all_reports()
    return {
        "total":   len(reports),
        "reports": [
            {
                "report_id":    r.report_id,
                "trip_id":      r.trip_id,
                "ministry_id":  r.ministry_id,
                "file_name":    r.file_name,
                "size_bytes":   r.size_bytes,
                "generated_at": r.generated_at,
            }
            for r in reports
        ],
    }


@router.get("/health", status_code=status.HTTP_200_OK)
def health():
    return {
        "service":       "GovRide Report Service",
        "status":        "healthy",
        "total_reports": len(get_all_reports()),
        "pdf_library":   "reportlab",
        "storage":       "local filesystem (/reports/)",
        "sections": {
            "fleet_manager": ["Trip Summary", "Route", "Vehicle & Driver", "Terrain Analysis", "Billing", "Lifecycle Timeline"],
            "admin_manager": ["Trip Summary", "Route", "Vehicle & Driver", "Billing"],
        }
    }