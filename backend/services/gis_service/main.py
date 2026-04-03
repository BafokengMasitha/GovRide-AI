"""
gis_service/main.py
-------------------
Mounts the GIS service router onto the main backend FastAPI app.

Design reference:
  "Mounted as a router inside the main backend app"

Usage in backend/main.py:
  from gis_service.main import gis_router
  app.include_router(gis_router)
"""

from gis_service.api.gis_api import router as gis_router

__all__ = ["gis_router"]