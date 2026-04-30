"""
notification_service/main.py
-----------------------------
Entry point for the Notification Service as a standalone FastAPI app.
Can also be mounted as a router inside the root main.py.
"""

from fastapi import FastAPI
from notification_service.api.notification_api import router

app = FastAPI(
    title="GovRide Notification Service",
    description=(
        "Lightweight microservice responsible for sending essential system messages "
        "to employees, drivers, fleet managers, and private providers. "
        "Acts as a simple delivery layer on behalf of other microservices."
    ),
    version="1.0.0",
)

app.include_router(router)