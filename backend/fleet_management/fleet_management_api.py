from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from datetime import datetime
from fleet_management.trip_request import create_trip_request, recommend_vehicle
from fleet_management.allocation import admin_approve_trip, fleet_manager_confirm_trip, rerecommend_trip
from fleet_management.monitoring import generate_trip_token, driver_authenticate_trip, end_trip

app = FastAPI(title="GovRide AI Fleet Management API")

# ----------------------------
# Request Models
# ----------------------------

class TripRequestIn(BaseModel):
    user_id: str
    pickup_location: str
    destination: str
    trip_date: datetime
    purpose: str

class AdminApprovalIn(BaseModel):
    approve: bool

class FleetAllocationIn(BaseModel):
    fleet_manager_id: str
    vehicle_id: str | None = None
    driver_id: str | None = None

class FleetReRecommendationIn(BaseModel):
    new_vehicle_id: str | None = None
    new_driver_id: str | None = None

class TripAuthIn(BaseModel):
    driver_pin: str


# ----------------------------
# Endpoints
# ----------------------------

@app.post("/trip-request/")
def submit_trip_request(trip_data: TripRequestIn):
    trip = create_trip_request(
        user_id=trip_data.user_id,
        pickup=trip_data.pickup_location,
        destination=trip_data.destination,
        trip_date=trip_data.trip_date,
        purpose=trip_data.purpose,
    )
    recommend_vehicle(trip)
    return {"message": f"Trip {trip.request_id} created successfully", "trip_id": trip.request_id}


@app.patch("/trip-request/{request_id}/approve")
def approve_trip(request_id: str, data: AdminApprovalIn):
    result = admin_approve_trip(request_id, approve=data.approve)
    if "not found" in result:
        raise HTTPException(status_code=404, detail=result)
    return {"message": result}


@app.patch("/trip-request/{request_id}/allocate")
def confirm_trip_allocation(request_id: str, data: FleetAllocationIn):
    result = fleet_manager_confirm_trip(request_id, data.fleet_manager_id, data.vehicle_id, data.driver_id)
    if isinstance(result, str):
        raise HTTPException(status_code=404, detail=result)
    return result


@app.patch("/trip-request/{request_id}/rerecommend")
def rerecommend_allocation(request_id: str, data: FleetReRecommendationIn):
    result = rerecommend_trip(request_id, data.new_vehicle_id, data.new_driver_id)
    return {"message": result}

    
@app.patch("/trip-request/{request_id}/start")
def start_trip(request_id: str, data: TripAuthIn):
    # Change to use driver_authenticate_trip
    result = driver_authenticate_trip(request_id, data.driver_pin)
    if "failed" in result or "cannot" in result or "Invalid" in result or "expired" in result:
        raise HTTPException(status_code=400, detail=result)
    return {"message": result}


@app.patch("/trip-request/{request_id}/complete")
def complete_trip(request_id: str):
    result = end_trip(request_id)
    return {"message": result}
