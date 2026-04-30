"""
report_service/models.py
-------------------------
Models for the Report Service.

Design reference:
  "The Report Service is responsible for generating, storing, and serving
   official government trip documentation in PDF format."
"""

from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime


class ReportRecord(BaseModel):
    """
    Index record for a generated report.
    Stored in memory (production: database table or object store index).
    """
    report_id:   str
    trip_id:     str
    ministry_id: Optional[str]  = None
    file_path:   str             # Absolute path to the PDF on disk
    file_name:   str             # e.g. "GovRide-Report-TR-XXXXXX.pdf"
    size_bytes:  int
    generated_at: datetime       = Field(default_factory=datetime.now)
    generated_by: Optional[str]  = None   # User ID who requested it