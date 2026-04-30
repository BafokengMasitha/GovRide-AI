#!/usr/bin/env python3
"""
Database initialization script.

Creates all tables and seeds data from CSV files.
Run this before starting the app for the first time.

    python init_db.py
"""

import os
import sys
import logging

# Set up paths
_base = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _base)
sys.path.insert(0, os.path.join(_base, 'services'))
sys.path.insert(0, os.path.join(_base, 'auth'))

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)s | %(name)s | %(message)s'
)
log = logging.getLogger("init_db")

# Load environment
from dotenv import load_dotenv
load_dotenv()

def main():
    """Initialize database: create tables and seed data."""
    
    log.info("=" * 70)
    log.info("GovRide AI Database Initialization")
    log.info("=" * 70)
    
    try:
        # 1. Create all tables
        log.info("Step 1: Creating database tables...")
        from database.schema import create_all_tables
        create_all_tables()
        log.info("✓ Tables created successfully")
        
        # 2. Get database session
        log.info("Step 2: Initializing database session...")
        from database.schema import SessionLocal
        db = SessionLocal()
        log.info("✓ Database session ready")
        
        # 3. Seed data
        log.info("Step 3: Seeding database with CSV data...")
        try:
            # Check if already seeded
            from database.schema import Ministry
            ministry_count = db.query(Ministry).count()
            if ministry_count > 0:
                log.info(f"Database already contains {ministry_count} ministries — skipping seed")
                db.close()
                log.info("=" * 70)
                log.info("✅ Database is ready!")
                log.info("=" * 70)
                return
            
            # Seed all data
            from database.seed_csv_data import seed_all
            seed_all(db)
            log.info("✓ Data seeded successfully")
            
        finally:
            db.close()
        
        log.info("=" * 70)
        log.info("✅ Database initialization complete!")
        log.info("=" * 70)
        log.info("\nLogin credentials:")
        log.info("  Employee:      thabo@gov.ls / employee123")
        log.info("  Admin Manager: mpho@gov.ls / admin123")
        log.info("  Fleet Manager: masechaba@gov.ls / fleet123")
        log.info("  Driver:        masechaba.s@gov.ls / driver123")
        log.info("\nTo start the app:")
        log.info("  cd backend_new")
        log.info("  uvicorn main:app --reload --port 8000")
        
    except Exception as e:
        log.error(f"❌ Database initialization failed: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
