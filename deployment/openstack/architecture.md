# GovRide AI — OpenStack Architecture

## Deployment Model

GovRide AI uses an OpenStack All-in-One (AIO) deployment model running on Canonical 
Microstack (Ussuri release). All six OpenStack services run on a single physical host — 
a Windows 11 laptop with WSL2 providing the Linux hypervisor layer.

This pattern is recommended by the OpenStack Foundation for resource-constrained 
environments where a full multi-node cluster is not feasible, such as government 
departments in developing economies.

---

## Host Environment

| Layer | Technology | Version |
|---|---|---|
| Physical Host | Windows 11 | 24H2 |
| Hypervisor Layer | WSL2 (Hyper-V backend) | Ubuntu 24.04 |
| OpenStack Distribution | Canonical Microstack | Ussuri |
| Virtualisation | KVM (Hardware accelerated) | - |

WSL2 was configured with the following resources to support OpenStack:
[wsl2]
memory=12GB
processors=8
swap=4GB

---

## OpenStack Components

### Nova — Compute Service
Nova is the compute engine responsible for creating and managing virtual machines.
In this deployment Nova uses the LibvirtDriver with KVM hardware virtualisation,
confirmed during initialisation:
Hardware virtualization is supported - KVM will be used for Nova instances

The GovRide AI instance uses the m1.large flavour:
- 4 virtual CPUs
- 8GB RAM
- 20GB disk

### Neutron — Networking Service
Neutron provides Software Defined Networking (SDN) for the deployment. It manages:
- The external network (10.20.20.0/24) connected to br-ex
- The internal network (192.168.222.0/24) for VM communication
- The virtual router (test-router) providing NAT between networks
- Floating IP allocation and association
- Security group rule enforcement

### Glance — Image Service
Glance stores and serves VM images. The Ubuntu 22.04 LTS cloud image was uploaded
to Glance and used as the base image for the govride-ai instance.

| Image | ID | Format | Size |
|---|---|---|---|
| Ubuntu-22.04 | 6472b6b2-879c-4b07-a9e8-04448f2428ae | qcow2 | 660MB |
| cirros | default | qcow2 | 12MB |

### Keystone — Identity Service
Keystone provides authentication and authorisation for all OpenStack service calls.
All API requests are authenticated using Fernet tokens issued by Keystone.

| Property | Value |
|---|---|
| Domain | admin_domain |
| Username | admin |
| Auth URL | https://172.30.28.185:5000 |

### Cinder — Block Storage Service
Cinder provides persistent block storage. Configured during initialisation with
LVM as the backend storage driver.

### Horizon — Dashboard
Horizon provides a web-based management interface for all OpenStack resources.
Accessible at:
https://172.30.28.185/auth/login/

---

## Virtual Machine — govride-ai

The GovRide AI application runs inside a Nova compute instance with the following
configuration:

| Property | Value |
|---|---|
| Name | govride-ai |
| Status | ACTIVE |
| Power State | Running |
| Image | Ubuntu 22.04 LTS |
| Flavor | m1.large |
| vCPUs | 4 |
| RAM | 8GB |
| Disk | 20GB |
| Internal IP | 192.168.222.190 |
| Floating IP | 10.20.20.23 |
| Key Pair | govride-key |
| Security Group | govride-sg |
| Config Drive | Enabled |
| Availability Zone | nova |

### Why Config Drive?
The Nova metadata service at 169.254.169.254 is unreachable from instances in
WSL2-based Microstack deployments due to network restrictions. Config drive
provides an alternative mechanism — Nova creates an ISO image containing all
instance metadata including SSH keys and user-data scripts, which cloud-init
reads directly from the attached drive instead of the network.

---

## Software Stack Inside the VM

| Component | Version | Role |
|---|---|---|
| Ubuntu | 22.04 LTS | Operating System |
| Python | 3.10.12 | Runtime |
| FastAPI | Latest | Web Framework |
| Uvicorn | Latest | ASGI Server |
| SQLite | 14 | Database |

---

## Design Justification

The AIO deployment pattern was chosen for the following reasons:

1. **Resource constraints** — Government departments in Lesotho operate with 
   limited hardware budgets. AIO allows a full OpenStack deployment on a single 
   machine without sacrificing architectural integrity.

2. **Academic demonstrability** — The deployment provides all six OpenStack 
   services running simultaneously, visible through the Horizon dashboard, 
   demonstrating a complete private cloud implementation.

3. **KVM hardware acceleration** — Despite running inside WSL2, the deployment 
   uses full KVM hardware virtualisation rather than software emulation, 
   providing near-native VM performance.

4. **Neutron SDN** — The use of Open vSwitch (OVS) through Neutron provides 
   enterprise-grade software defined networking with proper network isolation 
   between the internal and external networks.