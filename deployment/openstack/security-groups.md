# GovRide AI — Security Groups

## Overview

A dedicated security group (govride-sg) was created for the GovRide AI instance
following the principle of least privilege. Only the ports required for the
application to function are open. Database and cache ports are deliberately
kept internal.

---

## Security Group: govride-sg

| Rule | Protocol | Port | Source | Purpose |
|---|---|---|---|---|
| Inbound | TCP | 22 | 0.0.0.0/0 | SSH admin access |
| Inbound | TCP | 8000 | 0.0.0.0/0 | GovRide AI web application |
| Inbound | ICMP | - | 0.0.0.0/0 | Ping for diagnostics |
| Outbound | All | All | 0.0.0.0/0 | All outbound traffic |

---

## Deliberately Excluded Ports

| Port | Service | Reason |
|---|---|---|
| 5432 | PostgreSQL | Internal only — database must not be exposed externally |
| 6379 | Redis | Internal only — cache must not be exposed externally |

PostgreSQL and Redis are accessible only from within the VM itself (localhost).
No external access is permitted to these services, reducing the attack surface
of the deployment.

---

## Design Justification

The security group configuration follows NIST SP 800-41 guidelines for network
security policy — only explicitly required ports are opened, all other traffic
is denied by default. This is particularly important for a government fleet
management system handling sensitive vehicle and personnel data.

---

## Commands Used to Create Security Group

```bash
sudo microstack.openstack security group create govride-sg \
  --description "GovRide-AI-security-group"

sudo microstack.openstack security group rule create govride-sg \
  --protocol tcp --dst-port 22 --remote-ip 0.0.0.0/0

sudo microstack.openstack security group rule create govride-sg \
  --protocol tcp --dst-port 8000 --remote-ip 0.0.0.0/0

sudo microstack.openstack security group rule create govride-sg \
  --protocol icmp --remote-ip 0.0.0.0/0
```