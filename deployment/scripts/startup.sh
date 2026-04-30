#!/bin/bash
# GovRide AI — Application Startup Script
# Run this inside the VM to start GovRide AI

echo "Starting GovRide AI..."

# Fix DNS
echo "nameserver 8.8.8.8" | sudo tee /etc/resolv.conf

# Start the application
cd /home/ubuntu/backend_new
source venv/bin/activate
uvicorn main:app --host 0.0.0.0 --port 8000