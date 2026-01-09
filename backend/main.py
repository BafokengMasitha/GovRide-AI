#This program tests the CLI demo

from datetime import datetime
from fleet_management.trip_request import create_trip_request, recommend_vehicle

def cli_demo():
    trip = create_trip_request(
        user_id="U001",
        pickup="Maseru Central",
        destination="Thaba-Tseka",
        trip_date=datetime(2026, 1, 15, 9, 0),
        purpose="Official Meeting"
    )
    vehicle = recommend_vehicle(trip)
    print("\n--- Trip Summary ---")
    print(f"Trip ID: {trip.request_id}")
    print(f"Employee ID: {trip.user_id}")
    print(f"Pickup: {trip.pickup_location}")
    print(f"Destination: {trip.destination}")
    print(f"Recommended Vehicle: {vehicle.registration_number if vehicle else 'None'}")

if __name__ == "__main__":
    cli_demo()
