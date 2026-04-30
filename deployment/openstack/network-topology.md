# GovRide AI — Network Topology

## Overview

The deployment uses a three-layer network architecture with two NAT translations
to route traffic from external devices through Windows, WSL2, and into the
OpenStack private cloud.

---

## Network Layers

| Layer | Network | IP Range |
|---|---|---|
| Windows WiFi | Physical Network | 172.20.10.0/28 |
| WSL2 | Virtual Ethernet | 172.30.16.0/20 |
| OpenStack External | br-ex bridge | 10.20.20.0/24 |
| OpenStack Internal | Neutron network | 192.168.222.0/24 |

---

## Network Diagram
External Device (172.20.10.2)
↓
Windows WiFi (172.20.10.3) ← portproxy listens here
↓  Windows netsh portproxy
WSL2 eth0 (172.30.28.185) ← socat listens here
↓  NAT 2 — iptables MASQUERADE
br-ex bridge (10.20.20.1) ← OpenStack external network boundary
↓  NAT 1 — Neutron floating IP translation
test-router (virtual router with SNAT)
↓
govride-ai VM (192.168.222.190) ← internal IP
↓
GovRide AI Uvicorn (port 8000)

---

## NAT Chain Explanation

### NAT 1 — OpenStack Neutron (Floating IP)
Managed by Neutron. Translates between the floating IP and the internal VM IP.
Floating IP:  10.20.20.23   ↔   Internal IP: 192.168.222.190

This NAT is automatic — Neutron handles it when a floating IP is assigned to
an instance. The virtual router (test-router) performs the translation using
SNAT (Source NAT) with the enable_snat flag set to true.

### NAT 2 — WSL2 iptables MASQUERADE
Managed manually via iptables. Translates OpenStack traffic to the WSL2 IP
so it can reach the internet and be reached from Windows.
OpenStack IP: 10.20.20.x / 192.168.222.x  ↔  WSL2 IP: 172.30.28.185

Commands applied after every WSL restart:

```bash
sudo sysctl -w net.ipv4.ip_forward=1
sudo iptables -t nat -A POSTROUTING -s 10.20.20.0/24 -o eth0 -j MASQUERADE
sudo iptables -t nat -A POSTROUTING -s 192.168.222.0/24 -o eth0 -j MASQUERADE
sudo iptables -A FORWARD -i br-ex -o eth0 -j ACCEPT
sudo iptables -A FORWARD -i eth0 -o br-ex -j ACCEPT
sudo iptables -t nat -A PREROUTING -p tcp --dport 8000 -j DNAT --to-destination 10.20.20.23:8000
sudo iptables -A FORWARD -p tcp -d 10.20.20.23 --dport 8000 -j ACCEPT
```

---

## OpenStack Networks

### External Network
| Property | Value |
|---|---|
| Name | external |
| Network ID | c493d163-5040-45be-b0eb-6278d6eb9dfe |
| Subnet | 10.20.20.0/24 |
| Bridge | br-ex |
| Purpose | Floating IPs, external access |

### Internal Network
| Property | Value |
|---|---|
| Name | test |
| Subnet | 192.168.222.0/24 |
| Gateway | 192.168.222.1 |
| Purpose | VM internal communication |

### Virtual Router
| Property | Value |
|---|---|
| Name | test-router |
| Status | ACTIVE |
| SNAT | Enabled |
| External Gateway | 10.20.20.104 |
| Internal Interface | 192.168.222.1 |

---

## br-ex Bridge

br-ex (bridge external) is a virtual Open vSwitch (OVS) network switch created
by OpenStack Neutron. It serves as the boundary between the OpenStack networks
and the outside world.
INTERNET / WSL2
↕
eth0 (WSL2 real network card)
↕
br-ex (10.20.20.1) ← OpenStack external boundary
↕
OpenStack virtual router
↕
Internal network (192.168.222.0/24)
↕
govride-ai VM

---

## Floating IP

| Property | Value |
|---|---|
| Floating IP | 10.20.20.23 |
| Associated Instance | govride-ai |
| Internal IP | 192.168.222.190 |
| Network | external |