#!/bin/bash
# GovRide AI — Socat Proxy Script
# Run this in WSL to expose the VM to Windows and external devices

echo "Starting socat proxy..."

# Kill any existing socat on port 8000
sudo fuser -k 8000/tcp 2>/dev/null

# Start socat proxy
sudo socat TCP-LISTEN:8000,fork TCP:10.20.20.23:8000 &

echo "Proxy started. GovRide AI accessible at:"
echo "  Local:    http://localhost:8000"
echo "  Windows:  http://172.30.28.185:8000"
echo "  External: http://172.20.10.3:8000"