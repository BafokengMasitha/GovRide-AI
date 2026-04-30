#!/bin/bash
# GovRide AI — Networking Restoration Script
# Run this in WSL after every WSL restart to restore OpenStack networking

echo "Restoring OpenStack networking..."

# Enable IP forwarding
sudo sysctl -w net.ipv4.ip_forward=1

# NAT masquerading for OpenStack traffic
sudo iptables -t nat -A POSTROUTING -s 10.20.20.0/24 -o eth0 -j MASQUERADE
sudo iptables -t nat -A POSTROUTING -s 192.168.222.0/24 -o eth0 -j MASQUERADE

# Allow forwarding between OpenStack and WSL
sudo iptables -A FORWARD -i br-ex -o eth0 -j ACCEPT
sudo iptables -A FORWARD -i eth0 -o br-ex -j ACCEPT

# Forward port 8000 to the VM
sudo iptables -t nat -A PREROUTING -p tcp --dport 8000 -j DNAT --to-destination 10.20.20.23:8000
sudo iptables -A FORWARD -p tcp -d 10.20.20.23 --dport 8000 -j ACCEPT

echo "Networking restored."
echo "VM floating IP: 10.20.20.23"
echo "WSL IP: 172.30.28.185"