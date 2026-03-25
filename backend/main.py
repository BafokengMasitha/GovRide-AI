"""
main.py
-------
FastAPI application entrypoint for the GovRide Fleet Management Service.

Run with:
  cd backend/services
  uvicorn fleet_management.main:app --reload --port 8000

API docs available at:
  http://localhost:8000/docs      (Swagger UI)
  http://localhost:8000/redoc     (ReDoc)
"""

from fastapi import FastAPI
from fleet_management.api.fleet_management_api import router

app = FastAPI(
    title="GovRide Fleet Management API",
    description=(
        "Autonomous government fleet management system for Lesotho. "
        "Handles trip requests, allocation, lifecycle, disruptions, "
        "maintenance, standby providers and priority scoring."
    ),
    version="1.0.0",
)

app.include_router(router)


@app.get("/", tags=["Health"])
def root():
    return {
        "service": "GovRide Fleet Management API",
        "version": "1.0.0",
        "status": "running",
        "docs": "/docs",
    }


@app.get("/health", tags=["Health"])
def health_check():
    return {"status": "healthy"}