from fleet_management.monitoring import authenticate_trip, end_trip
from fleet_management.trip_request import create_trip_request, recommend_vehicle
from fleet_management.allocation import admin_approve_trip, fleet_manager_confirm_trip
from datetime import datetime

def cli_demo():

    # Step 1: Create trip
    trip = create_trip_request(
        user_id="U001",
        pickup="Maseru Central",
        destination="Thaba-Tseka",
        trip_date=datetime(2026, 1, 15, 9, 0),
        purpose="Official Meeting"
    )
    recommend_vehicle(trip)

    # Step 2: Admin approval
    admin_approve_trip(trip.request_id, approve=True)

    # Step 3: Fleet manager allocation
    allocation_info = fleet_manager_confirm_trip(trip.request_id, fleet_manager_id="F001")

    # Step 4: Trip authentication & start
    print("\nAuthenticating and starting trip...")
    employee_pin = allocation_info['security_pin']
    driver_input_pin = allocation_info['security_pin']
    print(authenticate_trip(trip.request_id, employee_pin, driver_input_pin))

    # Step 5: End trip
    print(end_trip(trip.request_id))

if __name__ == "__main__":
    cli_demo()
