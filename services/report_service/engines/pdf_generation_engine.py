"""
report_service/engines/pdf_generation_engine.py
-------------------------------------------------
Responsible for:
  1. Rendering the compiled report data into a formatted PDF
  2. Applying official government document styling
  3. Saving the PDF to the reports directory
  4. Returning file metadata to the Report Store

Design reference:
  "PDF Generation Engine:
   - Renders the compiled report object into a formatted PDF document
   - Applies official styling: Kingdom of Lesotho header, section dividers,
     formatted tables
   - Calculates file size and generates a unique report ID
   - Returns the PDF binary to the Report Store"

  Report sections (6):
    1. Trip Summary       — ID, date, employee, ministry, purpose
    2. Route              — pickup and destination districts
    3. Vehicle & Driver   — registration, type, driver name and licence
    4. Terrain Analysis   — TDS score, road type, vehicle hint
    5. Billing            — distance, method, rate, total cost, bill ID
    6. Lifecycle Timeline — timestamps for each stage

Uses ReportLab for PDF generation. ReportLab is available in the
Python environment (reportlab 4.x).
"""

import logging
import os
from datetime import datetime
from typing import Optional
from uuid import uuid4

logger = logging.getLogger(__name__)

# Reports output directory — relative to backend root
REPORTS_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))),
    "reports"
)
os.makedirs(REPORTS_DIR, exist_ok=True)

# Lesotho government colour palette
COL_NAVY    = (0.02, 0.08, 0.17)     # Dark navy — headers
COL_BLUE    = (0.10, 0.34, 1.00)     # GovRide blue — accents
COL_GREEN   = (0.00, 0.45, 0.35)     # Lesotho green — section bars
COL_DARK    = (0.06, 0.09, 0.17)     # Near black — body text
COL_GREY    = (0.39, 0.45, 0.52)     # Muted grey — labels
COL_LGREY   = (0.95, 0.96, 0.98)     # Light grey — table rows
COL_WHITE   = (1.00, 1.00, 1.00)
COL_OK      = (0.06, 0.72, 0.51)     # Green — completed status


def _fmt_dt(dt) -> str:
    """Formats a datetime for the report."""
    if not dt:
        return "—"
    try:
        if isinstance(dt, str):
            dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
        return dt.strftime("%d %b %Y, %H:%M")
    except Exception:
        return str(dt)


def _fmt_date(dt) -> str:
    """Formats a date only."""
    if not dt:
        return "—"
    try:
        if isinstance(dt, str):
            dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
        return dt.strftime("%d %B %Y")
    except Exception:
        return str(dt)


def _tds_label(tds: float) -> str:
    if tds <= 0.15:  return "Urban / flat"
    if tds <= 0.35:  return "Lowland paved"
    if tds <= 0.55:  return "Mountainous"
    if tds <= 0.75:  return "High-altitude mountain"
    return "Extreme — specialist required"


def generate_pdf(report_data: dict, include_terrain: bool = True, include_timeline: bool = True) -> dict:
    """
    Renders the report data into a formatted PDF document.

    Returns a dict with:
      - success (bool)
      - file_path (str)
      - file_name (str)
      - report_id (str)
      - size_bytes (int)
      - errors (list)
    """
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.units import mm
        from reportlab.lib import colors
        from reportlab.platypus import (
            SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
            HRFlowable, PageBreak
        )
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.enums import TA_LEFT, TA_CENTER, TA_RIGHT

        trip    = report_data.get("trip", {})
        billing = report_data.get("billing")
        terrain = report_data.get("terrain")

        report_id = f"RPT-{uuid4().hex[:8].upper()}"
        trip_id   = trip.get("trip_id", "UNKNOWN")
        file_name = f"GovRide-Report-{trip_id}.pdf"
        file_path = os.path.join(REPORTS_DIR, file_name)

        # ── Document setup ────────────────────────────────────────────────
        doc = SimpleDocTemplate(
            file_path,
            pagesize=A4,
            leftMargin=20*mm, rightMargin=20*mm,
            topMargin=18*mm, bottomMargin=18*mm,
            title=f"GovRide Trip Report — {trip_id}",
            author="GovRide AI Fleet Management System",
        )

        styles  = getSampleStyleSheet()
        W       = A4[0] - 40*mm   # Content width

        # ── Custom styles ─────────────────────────────────────────────────
        def S(name, **kw):
            return ParagraphStyle(name, parent=styles["Normal"], **kw)

        sTitle   = S("sTitle",   fontSize=18, fontName="Helvetica-Bold",
                     textColor=colors.Color(*COL_NAVY), spaceAfter=2)
        sSub     = S("sSub",     fontSize=9,  fontName="Helvetica",
                     textColor=colors.Color(*COL_GREY), spaceAfter=6)
        sSecHead = S("sSecHead", fontSize=10, fontName="Helvetica-Bold",
                     textColor=colors.Color(*COL_WHITE))
        sLabel   = S("sLabel",   fontSize=8,  fontName="Helvetica",
                     textColor=colors.Color(*COL_GREY), spaceAfter=1)
        sValue   = S("sValue",   fontSize=10, fontName="Helvetica",
                     textColor=colors.Color(*COL_DARK), spaceAfter=6)
        sSmall   = S("sSmall",   fontSize=8,  fontName="Helvetica",
                     textColor=colors.Color(*COL_GREY))
        sFooter  = S("sFooter",  fontSize=7.5, fontName="Helvetica",
                     textColor=colors.Color(*COL_GREY), alignment=TA_CENTER)

        # ── Helpers ───────────────────────────────────────────────────────
        def section_header(title: str):
            """Green section header bar."""
            tbl = Table(
                [[Paragraph(f"  {title}", sSecHead)]],
                colWidths=[W],
            )
            tbl.setStyle(TableStyle([
                ("BACKGROUND", (0,0), (-1,-1), colors.Color(*COL_GREEN)),
                ("TOPPADDING",    (0,0), (-1,-1), 5),
                ("BOTTOMPADDING", (0,0), (-1,-1), 5),
                ("LEFTPADDING",   (0,0), (-1,-1), 8),
                ("ROWBACKGROUNDS",(0,0), (-1,-1), [colors.Color(*COL_GREEN)]),
            ]))
            return tbl

        def two_col(rows: list):
            """Two-column label/value table."""
            col1, col2 = W * 0.36, W * 0.64
            data = []
            for label, value in rows:
                data.append([
                    Paragraph(label, sLabel),
                    Paragraph(str(value) if value else "—", sValue),
                ])
            tbl = Table(data, colWidths=[col1, col2])
            tbl.setStyle(TableStyle([
                ("VALIGN",        (0,0), (-1,-1), "TOP"),
                ("TOPPADDING",    (0,0), (-1,-1), 3),
                ("BOTTOMPADDING", (0,0), (-1,-1), 3),
                ("LEFTPADDING",   (0,0), (-1,-1), 4),
                ("RIGHTPADDING",  (0,0), (-1,-1), 4),
                ("ROWBACKGROUNDS",(0,0), (-1,-1),
                 [colors.Color(*COL_WHITE), colors.Color(*COL_LGREY)]),
            ]))
            return tbl

        def timeline_table(events: list):
            """Timeline table for lifecycle section."""
            data = [
                [
                    Paragraph("Stage", sLabel),
                    Paragraph("Timestamp", sLabel),
                ],
            ]
            for stage, ts in events:
                data.append([
                    Paragraph(stage, sValue),
                    Paragraph(_fmt_dt(ts) if ts else "—", sValue),
                ])
            tbl = Table(data, colWidths=[W*0.4, W*0.6])
            tbl.setStyle(TableStyle([
                ("BACKGROUND",    (0,0), (-1,0),  colors.Color(*COL_NAVY)),
                ("TEXTCOLOR",     (0,0), (-1,0),  colors.Color(*COL_WHITE)),
                ("FONTNAME",      (0,0), (-1,0),  "Helvetica-Bold"),
                ("FONTSIZE",      (0,0), (-1,0),  8),
                ("TOPPADDING",    (0,0), (-1,-1), 4),
                ("BOTTOMPADDING", (0,0), (-1,-1), 4),
                ("LEFTPADDING",   (0,0), (-1,-1), 6),
                ("ROWBACKGROUNDS",(0,1), (-1,-1),
                 [colors.Color(*COL_WHITE), colors.Color(*COL_LGREY)]),
                ("GRID",          (0,0), (-1,-1), 0.3,
                 colors.Color(0.85, 0.87, 0.90)),
            ]))
            return tbl

        # ── Build content ─────────────────────────────────────────────────
        story = []

        # ── Government header ─────────────────────────────────────────────
        header_data = [[
            Paragraph(
                "<b>Kingdom of Lesotho</b><br/>"
                "<font size=8 color='#94A3B8'>Government Fleet Management System</font>",
                S("h1", fontSize=13, fontName="Helvetica-Bold",
                  textColor=colors.Color(*COL_NAVY), leading=16)
            ),
            Paragraph(
                f"<font size=8 color='#64748B'>Report ID</font><br/>"
                f"<b>{report_id}</b><br/>"
                f"<font size=8 color='#64748B'>Generated</font><br/>"
                f"<font size=9>{_fmt_dt(datetime.now())}</font>",
                S("h2", fontSize=10, fontName="Helvetica",
                  textColor=colors.Color(*COL_DARK), alignment=TA_RIGHT, leading=13)
            ),
        ]]
        header_tbl = Table(header_data, colWidths=[W*0.6, W*0.4])
        header_tbl.setStyle(TableStyle([
            ("VALIGN",        (0,0), (-1,-1), "MIDDLE"),
            ("TOPPADDING",    (0,0), (-1,-1), 0),
            ("BOTTOMPADDING", (0,0), (-1,-1), 0),
        ]))
        story.append(header_tbl)
        story.append(HRFlowable(width=W, thickness=2,
                                color=colors.Color(*COL_GREEN), spaceAfter=8))

        # ── Title ─────────────────────────────────────────────────────────
        story.append(Paragraph("Official Trip Report", sTitle))
        story.append(Spacer(1, 3))
        story.append(Paragraph(
            f"<b>Ministry:</b> {trip.get('ministry_name','—')}",
            sSub
        ))
        story.append(Paragraph(
            f"<b>Fiscal Year:</b> {billing.get('fiscal_year','—') if billing else '—'} &nbsp;&nbsp; "
            f"<b>Status:</b> {trip.get('status','—').upper()}",
            sSub
        ))
        story.append(Spacer(1, 6))

        # ── Section 1: Trip Summary ───────────────────────────────────────
        story.append(section_header("1. Trip Summary"))
        story.append(two_col([
            ("Trip ID",       trip.get("trip_id")),
            ("Status",        trip.get("status", "").upper()),
            ("Trip Date",     _fmt_date(trip.get("trip_date"))),
            ("Employee",      trip.get("employee_name")),
            ("Employee ID",   trip.get("employee_id")),
            ("Ministry",      trip.get("ministry_name")),
            ("Ministry ID",   trip.get("ministry_id")),
            ("Purpose",       trip.get("purpose")),
            ("Passengers",    trip.get("passengers")),
            ("Routine Trip",  trip.get("routine_trip_id") or "No — standard request"),
        ]))
        story.append(Spacer(1, 8))

        # ── Section 2: Route ─────────────────────────────────────────────
        story.append(section_header("2. Route"))
        story.append(two_col([
            ("Pickup Location",    trip.get("pickup_location")),
            ("Pickup District",    trip.get("pickup_district")),
            ("Destination",        trip.get("destination")),
            ("Destination District", trip.get("destination_district")),
        ]))
        story.append(Spacer(1, 8))

        # ── Section 3: Vehicle & Driver ───────────────────────────────────
        story.append(section_header("3. Vehicle & Driver"))
        story.append(two_col([
            ("Vehicle ID",          trip.get("vehicle_id")),
            ("Registration",        trip.get("vehicle_reg")),
            ("Vehicle Type",        trip.get("vehicle_type", "").upper()),
            ("Fuel Type",           trip.get("vehicle_fuel", "").upper()),
            ("Driver Name",         trip.get("driver_name")),
            ("Driver Licence",      trip.get("driver_licence")),
            ("Odometer at Start",   f"{trip.get('start_km', '—')} km" if trip.get('start_km') else "—"),
            ("Odometer at Arrival", f"{trip.get('end_km', '—')} km" if trip.get('end_km') else "—"),
        ]))
        story.append(Spacer(1, 8))

        # ── Section 4: Terrain Analysis (Fleet Manager only) ───────────────
        if include_terrain:
            story.append(section_header("4. Terrain Analysis"))
            if terrain:
                tds = terrain.get("tds_score", 0)
                story.append(two_col([
                    ("Destination",         terrain.get("destination")),
                    ("District",            terrain.get("district")),
                    ("TDS Score",           f"{tds:.3f}"),
                    ("Terrain Type",        _tds_label(tds)),
                    ("Vehicle Hint",        terrain.get("vehicle_hint","—").replace("_", " ").title()),
                ]))
            else:
                story.append(Paragraph(
                    "Terrain analysis data not available for this trip.",
                    sValue
                ))
            story.append(Spacer(1, 8))

        # ── Section 5 (or 4 for Admin): Billing ──────────────────────────
        billing_section_num = 5 if include_terrain else 4
        story.append(section_header(f"{billing_section_num}. Billing"))
        if billing:
            story.append(two_col([
                ("Bill ID",             billing.get("billing_id")),
                ("Distance",            f"{billing.get('distance_km','—')} km"),
                ("Distance Method",     billing.get("distance_method","—").replace("_"," ").title()),
                ("Rate per km",         f"M {billing.get('rate_per_km','—')}"),
                ("Total Cost",          f"M {billing.get('trip_cost_lsl',0):.2f}"),
                ("Category",            billing.get("category","—").replace("_"," ").title()),
                ("Provider Payout",     f"M {billing.get('provider_payout_lsl',0):.2f}" if billing.get("provider_payout_lsl") else "N/A"),
                ("District Route",      billing.get("district_route","—")),
                ("Billed At",           _fmt_dt(billing.get("billed_at"))),
                ("Fiscal Year",         billing.get("fiscal_year","—")),
            ]))
        else:
            story.append(Paragraph(
                "Billing record not yet generated for this trip.",
                sValue
            ))
        story.append(Spacer(1, 8))

        # ── Section 6 (Fleet Manager only): Lifecycle Timeline ───────────
        if include_timeline:
            timeline_num = 6 if include_terrain else 5
            story.append(section_header(f"{timeline_num}. Lifecycle Timeline"))
            events = [
                ("Submitted",   trip.get("created_at")),
                ("Approved",    trip.get("approved_at")),
                ("Allocated",   trip.get("allocated_at")),
                ("Started",     trip.get("started_at")),
                ("Arrived",     trip.get("arrived_at")),
                ("Completed",   trip.get("completed_at")),
            ]
            story.append(timeline_table(events))
            story.append(Spacer(1, 8))

        # ── Footer ────────────────────────────────────────────────────────
        story.append(HRFlowable(width=W, thickness=0.5,
                                color=colors.Color(0.85,0.87,0.90), spaceBefore=8))
        story.append(Paragraph(
            "This is an official government document generated by the GovRide AI Fleet Management System. "
            "For queries, contact the Ministry Fleet Management Office, Maseru, Kingdom of Lesotho.",
            sFooter
        ))

        # ── Build PDF ─────────────────────────────────────────────────────
        doc.build(story)

        size_bytes = os.path.getsize(file_path)
        logger.info(
            f"[PDFEngine] Generated {file_name} — "
            f"{size_bytes} bytes | report_id={report_id}"
        )

        return {
            "success":    True,
            "report_id":  report_id,
            "file_path":  file_path,
            "file_name":  file_name,
            "size_bytes": size_bytes,
            "errors":     [],
        }

    except Exception as e:
        logger.error(f"[PDFEngine] Failed to generate PDF for trip: {e}")
        import traceback
        traceback.print_exc()
        return {
            "success":    False,
            "report_id":  None,
            "file_path":  None,
            "file_name":  None,
            "size_bytes": 0,
            "errors":     [str(e)],
        }