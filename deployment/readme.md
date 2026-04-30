# GovRide AI — OpenStack Private Cloud Deployment

## Overview

GovRide AI is deployed on a real OpenStack private cloud running on a single-server All-in-One (AIO) configuration using Canonical Microstack. The deployment runs on a Windows 11 host machine using WSL2 (Windows Subsystem for Linux 2) as the hypervisor layer.

This deployment demonstrates a production-grade private cloud architecture suitable for resource-constrained government environments, following the OpenStack Foundation's recommended AIO pattern.

---

## OpenStack Services Used

| Service | Component | Role |
|---|---|---|
| Nova | Compute | Hosts the GovRide AI virtual machine |
| Neutron | Networking | Manages internal/external networks and floating IPs |
| Glance | Image | Stores the Ubuntu 22.04 VM image |
| Keystone | Identity | Authenticates all OpenStack service calls |
| Cinder | Block Storage | Provides persistent storage for the VM |
| Horizon | Dashboard | Web UI for managing the cloud infrastructure |

---

## Deployment Architecture
Windows 11 Host (172.20.10.3)
└── WSL2 Ubuntu 24.04 (172.30.28.185)
└── OpenStack (Microstack)
├── External Network: 10.20.20.0/24
├── Internal Network: 192.168.222.0/24
├── Virtual Router (test-router) with SNAT
└── Nova Instance: govride-ai
├── Internal IP: 192.168.222.190
├── Floating IP: 10.20.20.23
└── GovRide AI (Uvicorn on port 8000)

---

## Instance Details

| Property | Value |
|---|---|
| Instance Name | govride-ai |
| Image | Ubuntu 22.04 LTS |
| Flavor | m1.large (4 vCPU, 8GB RAM) |
| Internal IP | 192.168.222.190 |
| Floating IP | 10.20.20.23 |
| Security Group | govride-sg |
| Key Pair | govride-key |

---

## Access

- **Horizon Dashboard:** https://172.30.28.185/auth/login/
- **GovRide AI API:** http://172.20.10.3:8000
- **API Documentation:** http://172.20.10.3:8000/docs
- **SSH into VM:** `ssh -i ~/.ssh/govride-key ubuntu@10.20.20.23`

---

## Deployment Steps

See the following documents for details:

- [OpenStack Architecture](openstack/architecture.md)
- [Network Topology](openstack/network-topology.md)
- [Security Groups](openstack/security-groups.md)
- [Instance Configuration](openstack/instance-config.md)

## Startup Scripts

See the `scripts/` folder for scripts to restore networking after WSL restart:

- `scripts/networking.sh` — restores iptables and IP forwarding
- `scripts/startup.sh` — starts GovRide AI inside the VM
- `scripts/socat-proxy.sh` — exposes the VM to Windows