# GovRide AI — Instance Configuration

## Instance Details

| Property | Value |
|---|---|
| Name | govride-ai |
| Instance ID | 94513d64-2b7f-4236-acd4-6f00daf236a9 |
| Status | ACTIVE |
| Power State | Running |
| Image | Ubuntu-22.04 (6472b6b2-879c-4b07-a9e8-04448f2428ae) |
| Flavor | m1.large |
| vCPUs | 4 |
| RAM | 8192 MB |
| Disk | 20 GB |
| Key Pair | govride-key |
| Security Group | govride-sg |
| Config Drive | True |
| Availability Zone | nova |
| Internal IP | 192.168.222.190 |
| Floating IP | 10.20.20.23 |

---

## Flavor Details — m1.large

| Property | Value |
|---|---|
| vCPUs | 4 |
| RAM | 8192 MB |
| Disk | 20 GB |
| Flavor ID | 4 |

The m1.large flavor was selected to provide sufficient resources for running
FastAPI, PostgreSQL, and Redis simultaneously inside a single VM.

---

## Image Details

| Property | Value |
|---|---|
| Name | Ubuntu-22.04 |
| ID | 6472b6b2-879c-4b07-a9e8-04448f2428ae |
| Format | qcow2 |
| Size | 692407808 bytes (660MB) |
| Status | active |
| Visibility | public |

Ubuntu 22.04 LTS was chosen for its long-term support until 2027, compatibility
with OpenStack Ussuri, and its proven stability for production Python workloads.

---

## SSH Access

```bash
ssh -i ~/.ssh/govride-key ubuntu@10.20.20.23
```

The keypair (govride-key) was generated locally and registered with OpenStack
using the public key injection method via config drive.

---

## Application Deployment Inside VM

### Directory Structure
/home/ubuntu/
└── backend_new/
├── main.py
├── requirements.txt
├── .env
├── venv/
├── database/
├── services/
└── ...

### Starting the Application
```bash
cd /home/ubuntu/backend_new
source venv/bin/activate
uvicorn main:app --host 0.0.0.0 --port 8000
```

### DNS Fix Required After VM Boot
```bash
echo "nameserver 8.8.8.8" | sudo tee /etc/resolv.conf
```
