# 🚗 GovRide AI — Government Fleet Management Platform

A comprehensive, intelligent fleet management system for the Government of Lesotho. Built with FastAPI, SQLAlchemy, and AI-driven analytics for autonomous vehicle allocation, real-time monitoring, and data-driven decision making.

**Version**: 2.2.0  
**Status**: ✅ Production Ready  
**Database**: SQLite (dev) / PostgreSQL (production)

---

## 📁 Project Structure

```
backend_new/
├── 📄 main.py                          # FastAPI app entry point & router registration
├── 📄 init_db.py                       # Database initialization script (RUN THIS FIRST)
├── 📄 requirements.txt                 # Python dependencies
├── 📄 .env                             # Environment configuration (SQLite by default)
├── 📄 .env.example                     # Environment template
├── 📄 pytest.ini                       # Test configuration
├── 📄 pyrightconfig.json               # Type checking configuration
├── 📄 docker-compose.yml               # Docker orchestration
├── 📄 alembic.ini                      # Database migration config
├── 📄 README.md                        # Original documentation
├── 📄 LOGIN_GUIDE.md                   # Login credentials & troubleshooting
└── 📄 DATABASE_SETUP.md                # Database design documentation
│
├── 📂 alembic/                         # Database migrations
│   ├── env.py
│   ├── script.py.mako
│   └── versions/
│       └── d5f3e6738497_initial_schema.py
│
├── 📂 auth/                            # Authentication & JWT tokens
│   ├── auth_service.py                 # Login logic, password hashing, JWT creation
│   ├── auth_api.py                     # Login & token verification endpoints
│   └── __init__.py
│
├── 📂 database/                        # Core database layer
│   ├── schema.py                       # SQLAlchemy ORM models (11 tables)
│   ├── seed_csv_data.py                # CSV data loader (10K+ records)
│   ├── crud.py                         # Database utility functions
│   ├── db_loaders.py                   # Data loaders for bulk operations
│   ├── __init__.py
│   └── 📂 api/
│       ├── db_api.py                   # Database utility endpoints
│       └── __init__.py
│
├── 📂 services/                        # 7 core microservices
│   ├── main.py
│   │
│   ├── 📂 fleet_management/            # [PRIMARY SERVICE] Trip allocation & logistics
│   │   ├── models.py
│   │   ├── README.md
│   │   ├── 📂 api/
│   │   │   ├── fleet_management_api.py # 50+ endpoints
│   │   │   └── __init__.py
│   │   └── 📂 engines/
│   │       ├── trip_request_processor.py        # Trip lifecycle management
│   │       ├── trip_lifecycle_engine.py         # Status transitions & workflows
│   │       ├── heuristic_allocation_engine.py   # Smart vehicle assignment
│   │       ├── dynamic_reallocation_engine.py   # Real-time rebalancing
│   │       ├── optimization_engine.py           # Route optimization
│   │       ├── vehicle_suitability_module.py    # Terrain & capacity matching
│   │       ├── standby_market_engine.py         # Provider fallback system
│   │       ├── priority_policy_engine.py        # Ministry priority rules
│   │       ├── token_generator_engine.py        # Trip token creation
│   │       ├── driver_vehicle_state_manager.py  # State tracking
│   │       ├── routine_trips_engine.py          # Scheduled trips
│   │       ├── maintenance_wellbeing_engine.py  # Vehicle health checks
│   │       ├── allocation_utils.py              # Utility functions
│   │       ├── hr_engine.py                     # HR integration
│   │       ├── notification_helper.py           # Alert system
│   │       └── __init__.py
│   │
│   ├── 📂 gis_service/                 # Geospatial & terrain analysis
│   │   ├── models.py
│   │   ├── README.md
│   │   ├── gis_service.py
│   │   ├── main.py
│   │   ├── 📂 api/
│   │   │   └── gis_api.py              # Route & terrain endpoints
│   │   └── 📂 engines/
│   │       ├── route_request_processor.py
│   │       ├── terrain_analysis_engine.py
│   │       └── vehicle_suitability_mapping_module.py
│   │
│   ├── 📂 notification_service/        # Real-time alerting
│   │   ├── models.py
│   │   ├── README.md
│   │   ├── main.py
│   │   ├── 📂 api/
│   │   │   └── notification_api.py     # 10+ notification endpoints
│   │   └── 📂 engines/
│   │       ├── intake_handler.py       # Message intake & routing
│   │       ├── delivery_engine.py      # Multi-channel delivery
│   │       └── notification_log_manager.py
│   │
│   ├── 📂 billing_service/             # Cost tracking & invoicing
│   │   ├── models.py
│   │   ├── README.md
│   │   ├── 📂 api/
│   │   │   └── billing_api.py
│   │   └── 📂 engines/
│   │       ├── cost_calculation_engine.py
│   │       ├── trip_billing_processor.py
│   │       └── billing_record_manager.py
│   │
│   ├── 📂 ai_demand_forecasting/       # ML-driven forecasting
│   │   ├── models.py
│   │   ├── README.md
│   │   ├── 📂 api/
│   │   │   └── ai_api.py
│   │   ├── 📂 engines/
│   │   │   ├── demand_forecasting_engine.py
│   │   │   ├── fuel_anomaly_engine.py
│   │   │   ├── feature_engineering.py
│   │   │   └── training_pipeline.py
│   │   └── 📂 model_registry/
│   │       ├── demand_meta.json
│   │       └── anomaly_meta.json
│   │
│   ├── 📂 maintenance_service/         # Vehicle servicing
│   │   ├── models.py
│   │   ├── README.md
│   │   ├── 📂 api/
│   │   │   └── maintenance_api.py
│   │   └── 📂 engines/
│   │       ├── maintenance_task_manager.py
│   │       └── mileage_monitoring_engine.py
│   │
│   ├── 📂 report_service/              # Analytics & reporting
│   │   ├── models.py
│   │   ├── 📂 api/
│   │   │   └── report_api.py
│   │   └── 📂 engines/
│   │       ├── report_request_processor.py
│   │       ├── report_store.py
│   │       └── pdf_generation_engine.py
│   │
│   └── 📂 hr_service/                  # Human resources
│       ├── 📂 api/
│       │   └── hr_api.py
│       ├── hr_engine.py
│       └── __init__.py
│
├── 📂 seed_data/                       # 15 CSV files with 10,000+ test records
│   ├── ministries.csv                  # 19 ministries
│   ├── ministry_budgets.csv            # Budget allocations
│   ├── users.csv                       # 10,000 employees (roles, emails, passwords)
│   ├── drivers.csv                     # 10,000 drivers
│   ├── vehicles.csv                    # 10,000 government vehicles
│   ├── trip_requests.csv               # 10,000 sample trips
│   ├── trip_tokens.csv                 # Trip access tokens
│   ├── billing_records.csv             # Billing history
│   ├── maintenance_tasks.csv           # Scheduled maintenance
│   ├── maintenance_records.csv         # Service records
│   ├── notification_logs.csv           # Alert history
│   ├── report_records.csv              # Generated reports
│   ├── terrain_responses.csv           # Terrain analysis data
│   ├── lesotho_event_calendar.csv      # Holiday calendar
│   └── dataset_manifest.csv            # Data manifest
│
├── 📂 static/                          # Web UI (served at /app)
│   ├── login.html                      # Login page
│   └── index.html                      # Dashboard interface
│
└── 📂 tests/                           # Automated test suite
    ├── test_fleet_management.py        # 185 tests
    ├── test_gis_service.py             # 93 tests
    ├── test_notification_service.py    # 47 tests
    └── __init__.py
```

---

## 🎯 Quick Start (5 minutes)

### 1. Prerequisites
```bash
# Verify Python 3.10+ is installed
python3 --version

# Create virtual environment
python3 -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
```

### 2. Install Dependencies
```bash
cd backend_new
pip install -r requirements.txt
```

### 3. Initialize Database
```bash
# This creates tables and loads 10,000+ test records
python3 init_db.py
```

### 4. Start the Application
```bash
uvicorn main:app --reload --port 8000
```

### 5. Access the System
- **Dashboard**: http://localhost:8000/app
- **API Docs**: http://localhost:8000/docs
- **Health Check**: http://localhost:8000/health

---

## 🔐 Default Login Credentials

| Role | Email | Password |
|------|-------|----------|
| **Employee** | `thabo@gov.ls` | `employee123` |
| **Admin Manager** | `mpho@gov.ls` | `admin123` |
| **Fleet Manager** | `masechaba@gov.ls` | `fleet123` |
| **Driver** | `masechaba.s@gov.ls` | `driver123` |

---

## ⚙️ Configuration

### Environment Variables (`.env`)

```bash
# Database connection
DATABASE_URL=sqlite:///./govride_dev.db
# For PostgreSQL: postgresql://user:password@localhost:5432/govride_db

# Security
SECRET_KEY=govride-ai-lesotho-fleet-secret-2025

# Token expiry
ACCESS_TOKEN_EXPIRE_MINUTES=60
```

### Database Setup Options

**Development (SQLite - recommended for first deployment):**
```bash
DATABASE_URL=sqlite:///./govride_dev.db
python3 init_db.py
```

**Production (PostgreSQL):**
```bash
DATABASE_URL=postgresql://govride_user:govride_pass@localhost:5432/govride_db
python3 init_db.py
```

---

## 📊 Database Schema (11 Tables)

| Table | Purpose | Records |
|-------|---------|---------|
| `ministries` | Government departments | 19 |
| `ministry_budgets` | Budget allocations per period | 38 |
| `users` | System users (employees, managers, drivers) | 10,000 |
| `drivers` | Professional drivers | 10,000 |
| `vehicles` | Government vehicle fleet | 10,000 |
| `trips` | Trip requests & lifecycle | 10,000 |
| `trip_tokens` | Trip access control | Auto-generated |
| `billing_records` | Trip costs & billing | 10,000 |
| `maintenance_tasks` | Scheduled servicing | 10,000 |
| `maintenance_records` | Service history | 10,000 |
| `notification_logs` | System alerts | 10,000 |

---

## 🏗️ Architecture Overview

### Core Services (7 Microservices)

```
┌─────────────────────────────────────────────────────────┐
│          REST API Endpoints (70+ routes)                │
│  /auth  /fleet  /gis  /notifications  /billing  /etc   │
└────────────────┬────────────────────────────────────────┘
                 │
┌─────────────────────────────────────────────────────────┐
│  Fleet Management (Primary) - Trip Allocation Logic    │
│  • Trip request intake → Vehicle suitability → Driver   │
│  • Dynamic reallocation & route optimization           │
│  • Standby provider fallback system                    │
└────────────────┬────────────────────────────────────────┘
                 │
        ┌────────┴────────┬─────────────┬──────────────┐
        │                 │             │              │
   ┌─────────┐      ┌──────────┐  ┌──────────┐  ┌──────────┐
   │   GIS   │      │   Billing│  │Notification│ AI Forecasting
   │ Service │      │ Service  │  │   Service  │ │ Service
   └─────────┘      └──────────┘  └──────────┘  └──────────┘
        │                 │             │              │
        └────────────────┬─────────────┬──────────────┘
                         │
                ┌────────▼────────┐
                │  SQLite/PostgreSQL│
                │    Database      │
                └──────────────────┘
```

### Authentication Flow

```
Login Request
    ↓
Hash Password (SHA256)
    ↓
Query User from DB
    ↓
Compare Password Hash
    ↓
Generate JWT Token (24h expiry)
    ↓
Return Access Token
    ↓
Client stores token in localStorage
    ↓
All requests use: Authorization: Bearer {token}
```

---

## 🚀 Deployment Guide

### Local Development

```bash
# 1. Setup
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 2. Initialize
python3 init_db.py

# 3. Run with auto-reload
uvicorn main:app --reload --port 8000
```

### Docker Deployment

```bash
# Build image
docker build -t govride-api:2.2.0 .

# Run container
docker run -p 8000:8000 \
  -e DATABASE_URL=sqlite:///./govride_dev.db \
  -v $(pwd)/govride_dev.db:/app/govride_dev.db \
  govride-api:2.2.0
```

### Production (Ubuntu/Linux)

```bash
# 1. Install system dependencies
sudo apt-get update
sudo apt-get install python3.10 python3.10-venv postgresql postgresql-contrib

# 2. Clone and setup
git clone <repo>
cd backend_new
python3.10 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 3. Configure PostgreSQL
sudo -u postgres createdb govride_db
sudo -u postgres createuser govride_user -P

# 4. Update .env with PostgreSQL credentials
DATABASE_URL=postgresql://govride_user:your_password@localhost:5432/govride_db

# 5. Initialize database
python3 init_db.py

# 6. Install gunicorn
pip install gunicorn

# 7. Run with gunicorn
gunicorn -w 4 -b 0.0.0.0:8000 main:app
```

---

## 📡 Key API Endpoints

### Authentication
```
POST   /auth/login                     # Login with email & password
POST   /auth/verify                    # Verify JWT token
GET    /auth/me                        # Get current user info
GET    /auth/demo-credentials          # Get test credentials
```

### Fleet Management
```
POST   /fleet/trips/request            # Submit trip request
GET    /fleet/trips/status/{trip_id}   # Check trip status
POST   /fleet/allocate                 # Allocate vehicle & driver
GET    /fleet/vehicles/available       # List available vehicles
GET    /fleet/drivers/available        # List available drivers
```

### Notifications
```
GET    /notifications/logs             # View notification history
POST   /notifications/send             # Send alert to users
GET    /notifications/pending          # Get unread messages
```

### GIS & Routes
```
POST   /gis/analyze-route              # Analyze terrain & optimize route
GET    /gis/vehicle-suitability        # Check vehicle-route compatibility
```

### Billing
```
GET    /billing/records                # View trip costs
GET    /billing/ministry/{id}          # Ministry spending report
POST   /billing/calculate              # Calculate trip cost
```

### Reports
```
GET    /reports/usage                  # Fleet usage statistics
GET    /reports/fleet-health           # Vehicle condition report
POST   /reports/export                 # Export as PDF
```

---

## 🧪 Testing

```bash
# Run all tests
pytest

# Run specific test suite
pytest tests/test_fleet_management.py -v

# Run with coverage
pytest --cov=. tests/
```

**Test Coverage:**
- Fleet Management: 185 tests ✅
- GIS Service: 93 tests ✅
- Notification Service: 47 tests ✅

---

## 🔧 Troubleshooting

### Database Not Initializing
```bash
# Delete old database
rm -f govride_dev.db

# Reinitialize
python3 init_db.py
```

### Login Fails with "Invalid Credentials"
1. Verify database was initialized: `python3 init_db.py`
2. Check user exists: Check `seed_data/users.csv`
3. Verify password format: Ensure password hash matches
4. Check `.env` DATABASE_URL is correct

### Port 8000 Already in Use
```bash
# Use different port
uvicorn main:app --port 8001

# Or kill existing process
lsof -i :8000 | grep LISTEN | awk '{print $2}' | xargs kill -9
```

### PostgreSQL Connection Error
```bash
# Verify PostgreSQL is running
sudo service postgresql status

# Check credentials in .env
# Ensure database and user exist:
sudo -u postgres psql
CREATE DATABASE govride_db;
CREATE USER govride_user WITH PASSWORD 'your_password';
GRANT ALL PRIVILEGES ON DATABASE govride_db TO govride_user;
```

---

## 📚 Service Documentation

Each service has detailed README files:

- **Fleet Management** - `services/fleet_management/README.md`
- **GIS Service** - `services/gis_service/README.md`
- **Notification Service** - `services/notification_service/README.md`
- **Billing Service** - `services/billing_service/README.md`
- **AI Forecasting** - `services/ai_demand_forecasting/README.md`
- **Maintenance** - `services/maintenance_service/README.md`
- **Reporting** - `services/report_service/README.md`

---

## 🔒 Security Notes

1. **Change the SECRET_KEY in production:**
   ```bash
   python3 -c "import secrets; print(secrets.token_urlsafe(32))"
   ```

2. **Use HTTPS in production:**
   - Deploy behind nginx/Apache with SSL
   - Update CORS settings in `main.py` for your domain

3. **Secure PostgreSQL credentials:**
   - Never commit `.env` file to version control
   - Use environment variables in production
   - Set strong passwords for database users

4. **JWT Token Security:**
   - Tokens expire after 24 hours (configurable)
   - Store tokens securely in browser (httpOnly cookies)
   - Validate token signature on every request

---

## 📝 Data Import

To import your own data, update CSV files in `seed_data/`:

1. **Users** - Update `users.csv` with your ministry employees
2. **Vehicles** - Update `vehicles.csv` with fleet details
3. **Drivers** - Update `drivers.csv` with driver information
4. **Ministries** - Update `ministries.csv` with departments

Then reinitialize:
```bash
rm -f govride_dev.db
python3 init_db.py
```

---

## 🆘 Support

For issues or questions:

1. Check **LOGIN_GUIDE.md** for authentication help
2. Check **DATABASE_SETUP.md** for database issues
3. Review service-specific READMEs in `services/*/README.md`
4. Check logs: `tail -f /var/log/govride/*.log`
5. API documentation: http://localhost:8000/docs (Swagger UI)

---

## 📋 System Requirements

### Minimum
- Python 3.10+
- 4GB RAM
- 2GB disk space (with seed data)
- SQLite (included with Python)

### Recommended (Production)
- Python 3.10+
- 8GB+ RAM
- 20GB+ SSD storage
- PostgreSQL 12+
- Ubuntu 20.04 LTS or similar
- Nginx/Apache with SSL

---

## 📄 License

Government of Lesotho - Ministry Fleet Management System  
© 2025 All Rights Reserved

---

**Ready to deploy? Start with:**
```bash
cd backend_new
python3 init_db.py
uvicorn main:app --port 8000
```

Then visit: **http://localhost:8000/app**
