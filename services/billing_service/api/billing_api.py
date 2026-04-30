"""
billing_service/api/billing_api.py
------------------------------------
FastAPI router for the Billing Service.

Design reference:
  "The Billing Service is responsible for calculating ministry trip charges
   and payments owed to Basotho private vehicle providers using a standardized
   Cost-Per-Kilometer (CPK) model."

  Full flow:
    POST /billing/process
      -> Trip Billing Processor (validate + compute distance)
      -> Cost Calculation Engine (apply CPK formula)
      -> Billing Record Manager (store record)
      -> Return BillingProcessResponse

Endpoints:
  POST /billing/process          -- process a completed trip (auto or manual)
  GET  /billing/all              -- all billing records + summary
  GET  /billing/ministry/{id}    -- ministry-specific records + budget tracking
  GET  /billing/record/{id}      -- single billing record
  GET  /billing/trip/{trip_id}   -- billing record for a trip
  GET  /billing/rates            -- CPK rate table
  POST /billing/budget/{mid}     -- set ministry budget
  GET  /billing/budget/{mid}     -- get ministry budget + utilisation
  GET  /billing/health           -- health check
"""

from fastapi import APIRouter, HTTPException, status

from billing_service.models import (
    BillingProcessRequest,
    BillingProcessResponse,
    BudgetSetRequest,
)
from billing_service.engines.trip_billing_processor import process_trip_billing
from billing_service.engines.cost_calculation_engine import calculate_trip_cost, get_rate_table
from billing_service.engines.billing_record_manager import (
    create_billing_record,
    get_all_records,
    get_record_by_id,
    get_records_by_trip,
    get_billing_summary,
    get_ministry_summary,
    set_ministry_budget,
    get_ministry_budget,
    check_budget_warning,
)


router = APIRouter(prefix="/billing", tags=["Billing Service"])


# ===========================================================================
# MAIN BILLING ENDPOINT
# ===========================================================================

@router.post(
    "/process",
    response_model=BillingProcessResponse,
    status_code=status.HTTP_200_OK,
    summary="Process billing for a completed trip",
)
def process_billing(request: BillingProcessRequest):
    # Step 1 - Trip Billing Processor
    processor_result = process_trip_billing(request)
    if not processor_result["valid"]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error": "Invalid mileage data.", "errors": processor_result["errors"]},
        )

    distance_km     = processor_result["distance_km"]
    distance_method = processor_result["distance_method"]
    vehicle_type    = processor_result["vehicle_type"]

    # Step 2 - Cost Calculation Engine
    cost_result = calculate_trip_cost(
        vehicle_type        = vehicle_type,
        distance_km         = distance_km,
        is_private_provider = request.is_private_provider,
    )
    if cost_result["errors"]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error": cost_result["errors"][0]},
        )

    # Step 3 - Billing Record Manager
    record = create_billing_record(
        request             = request,
        distance_km         = distance_km,
        distance_method     = distance_method,
        rate_per_km         = cost_result["rate_per_km"],
        trip_cost_lsl       = cost_result["trip_cost_lsl"],
        category            = cost_result["category"],
        provider_payout_lsl = cost_result["provider_payout_lsl"],
    )

    fallback_note = (
        " (district estimate — odometer not provided)"
        if processor_result["fallback_used"] else ""
    )

    return BillingProcessResponse(
        success             = True,
        billing_id          = record.billing_id,
        trip_id             = request.trip_id,
        distance_km         = distance_km,
        distance_method     = distance_method,
        rate_per_km         = cost_result["rate_per_km"],
        trip_cost_lsl       = cost_result["trip_cost_lsl"],
        provider_payout_lsl = cost_result["provider_payout_lsl"],
        category            = cost_result["category"],
        message             = (
            f"Billing processed. {distance_km} km x M{cost_result['rate_per_km']}/km "
            f"= M{cost_result['trip_cost_lsl']:.2f}{fallback_note}."
        ),
    )


# ===========================================================================
# RECORD RETRIEVAL
# ===========================================================================

@router.get("/all", status_code=status.HTTP_200_OK, summary="All billing records and summary")
def list_all_billing():
    return get_billing_summary()


@router.get("/ministry/{ministry_id}", status_code=status.HTTP_200_OK)
def ministry_billing(ministry_id: str):
    return get_ministry_summary(ministry_id)


@router.get("/record/{billing_id}", status_code=status.HTTP_200_OK)
def get_billing_record(billing_id: str):
    record = get_record_by_id(billing_id)
    if not record:
        raise HTTPException(status_code=404, detail=f"Billing record '{billing_id}' not found.")
    return record.model_dump()


@router.get("/trip/{trip_id}", status_code=status.HTTP_200_OK)
def trip_billing(trip_id: str):
    records = get_records_by_trip(trip_id)
    return {"trip_id": trip_id, "total": len(records), "records": [r.model_dump() for r in records]}


@router.get("/rates", status_code=status.HTTP_200_OK, summary="CPK rate table")
def billing_rates():
    return get_rate_table()


# ===========================================================================
# BUDGET MANAGEMENT
# ===========================================================================

@router.post("/budget/{ministry_id}", status_code=status.HTTP_200_OK, summary="Set ministry budget")
def set_budget(ministry_id: str, request: BudgetSetRequest):
    budget = set_ministry_budget(ministry_id, request)
    return {
        "success":     True,
        "ministry_id": ministry_id,
        "fiscal_year": budget.fiscal_year,
        "budget_lsl":  budget.total_budget_lsl,
        "message":     f"Budget of M{budget.total_budget_lsl:,.2f} set for {ministry_id} FY{budget.fiscal_year}.",
    }


@router.get("/budget/{ministry_id}", status_code=status.HTTP_200_OK, summary="Get ministry budget")
def get_budget(ministry_id: str):
    summary = get_ministry_summary(ministry_id)
    warning = check_budget_warning(ministry_id)
    return {**summary, **warning}


@router.get("/health", status_code=status.HTTP_200_OK)
def health():
    return {
        "service":          "GovRide Billing Service",
        "status":           "healthy",
        "total_records":    len(get_all_records()),
        "distance_methods": ["odometer", "district_estimate"],
    }