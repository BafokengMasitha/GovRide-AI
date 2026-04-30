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



# ══════════════════════════════════════════════════════════════
# FUEL TRACKING ENDPOINTS — add these to main.py
# ══════════════════════════════════════════════════════════════

# ---------- Vehicle fuel profile ----------

@app.get("/api/fuel/profile/{vehicle_id}", tags=["Fuel"])
def get_fuel_profile(vehicle_id: str):
    from fleet_management.engines.fuel_tracking_engine import get_vehicle_fuel_profile
    return get_vehicle_fuel_profile(vehicle_id)

@app.post("/api/fuel/profile/{vehicle_id}", tags=["Fuel"])
def set_fuel_profile(vehicle_id: str, data: dict):
    from fleet_management.engines.fuel_tracking_engine import set_vehicle_fuel_profile
    result = set_vehicle_fuel_profile(
        vehicle_id           = vehicle_id,
        km_per_litre         = float(data.get("km_per_litre", 10)),
        tank_capacity_litres = float(data.get("tank_capacity_litres", 60)),
        set_by               = data.get("set_by", "fleet_manager"),
    )
    if not result["success"]:
        from fastapi import HTTPException
        raise HTTPException(400, result["errors"])
    return result

# ---------- Fuel prices ----------

@app.get("/api/fuel/prices", tags=["Fuel"])
def get_fuel_prices():
    from fleet_management.engines.fuel_tracking_engine import get_fuel_prices
    return get_fuel_prices()

@app.post("/api/fuel/prices", tags=["Fuel"])
def update_fuel_price(data: dict):
    from fleet_management.engines.fuel_tracking_engine import update_fuel_price
    result = update_fuel_price(
        fuel_type       = data.get("fuel_type", "petrol"),
        price_per_litre = float(data.get("price_per_litre", 0)),
        effective_date  = data.get("effective_date", ""),
        set_by          = data.get("set_by", "fleet_manager"),
    )
    if not result["success"]:
        from fastapi import HTTPException
        raise HTTPException(400, result["errors"])
    return result

# ---------- Refills ----------

@app.post("/api/fuel/refills", tags=["Fuel"])
def initiate_refill(data: dict):
    from fleet_management.engines.fuel_tracking_engine import initiate_refill
    result = initiate_refill(
        vehicle_id       = data.get("vehicle_id", ""),
        driver_id        = data.get("driver_id", ""),
        fuel_type        = data.get("fuel_type", "petrol"),
        filling_station  = data.get("filling_station", ""),
        gauge_before     = data.get("gauge_before", "quarter"),
        litres_filled    = float(data.get("litres_filled", 0)),
        odometer_at_fill = float(data.get("odometer_at_fill", 0)),
    )
    if not result["success"]:
        from fastapi import HTTPException
        raise HTTPException(400, result["errors"])
    return result

@app.get("/api/fuel/refills", tags=["Fuel"])
def all_refills():
    from fleet_management.engines.fuel_tracking_engine import get_all_refills
    return get_all_refills()

@app.get("/api/fuel/refills/driver/{driver_id}", tags=["Fuel"])
def driver_refills(driver_id: str):
    from fleet_management.engines.fuel_tracking_engine import get_driver_refill_history
    return get_driver_refill_history(driver_id)

@app.get("/api/fuel/refills/vehicle/{vehicle_id}", tags=["Fuel"])
def vehicle_refills(vehicle_id: str):
    from fleet_management.engines.fuel_tracking_engine import get_vehicle_refill_history
    return get_vehicle_refill_history(vehicle_id)

@app.get("/api/fuel/refills/{refill_id}", tags=["Fuel"])
def get_refill(refill_id: str):
    from fleet_management.engines.fuel_tracking_engine import get_refill
    result = get_refill(refill_id)
    if not result["success"]:
        from fastapi import HTTPException
        raise HTTPException(404, result["errors"])
    return result

# ---------- Receipt upload ----------

@app.post("/api/fuel/refills/{refill_id}/receipt", tags=["Fuel"])
async def upload_receipt(refill_id: str, file: "UploadFile" = "File(...)"):
    """Driver uploads PDF receipt to confirm a refill."""
    import os
    from fastapi import UploadFile, File, HTTPException
    from fleet_management.engines.fuel_tracking_engine import confirm_refill_with_receipt

    # Save uploaded file
    upload_dir = os.path.join(os.path.dirname(__file__), "static", "receipts")
    os.makedirs(upload_dir, exist_ok=True)
    filename = f"{refill_id}_{file.filename}"
    filepath = os.path.join(upload_dir, filename)
    content  = await file.read()
    with open(filepath, "wb") as f:
        f.write(content)

    result = confirm_refill_with_receipt(
        refill_id    = refill_id,
        receipt_path = f"/static/receipts/{filename}",
    )
    if not result["success"]:
        raise HTTPException(400, result["errors"])
    return result

# ---------- Anomalies ----------

@app.get("/api/fuel/anomalies", tags=["Fuel"])
def fuel_anomalies(status: str = None):
    from fleet_management.engines.fuel_tracking_engine import get_fuel_anomalies
    return get_fuel_anomalies(status)

@app.post("/api/fuel/anomalies/{anomaly_id}/review", tags=["Fuel"])
def review_fuel_anomaly(anomaly_id: str, data: dict):
    from fleet_management.engines.fuel_tracking_engine import review_anomaly
    result = review_anomaly(
        anomaly_id  = anomaly_id,
        reviewer_id = data.get("reviewer_id", ""),
        action      = data.get("action", "dismissed"),
        notes       = data.get("notes", ""),
    )
    if not result["success"]:
        from fastapi import HTTPException
        raise HTTPException(400, result["errors"])
    return result