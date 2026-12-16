"""Verify Supabase connectivity and the required schema for this app.

Usage:
    python test_db.py

Reads credentials from environment variables (.env is supported). No secrets are
printed. Run schema.sql in the Supabase SQL editor first.
"""

import os
import sys

from dotenv import load_dotenv
from supabase import create_client

load_dotenv()

SUPABASE_URL = (os.environ.get("SUPABASE_URL") or "").strip()
SUPABASE_KEY = (
    os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or os.environ.get("SUPABASE_KEY") or ""
).strip()

if not SUPABASE_URL or not SUPABASE_KEY:
    sys.exit("SUPABASE_URL and SUPABASE_KEY (or SUPABASE_SERVICE_ROLE_KEY) must be set.")

client = create_client(SUPABASE_URL, SUPABASE_KEY)

REQUIRED_COLUMNS = {
    "users": ["id", "email", "name", "password_hash", "created_at"],
    "habits": ["id", "user_id", "name", "schedule_time", "start_time", "end_time", "start_date", "end_date"],
    "habit_logs": ["id", "habit_id", "completed_date", "completed"],
    "workout_logs": ["id", "habit_id", "user_id", "log_date", "exercises_done"],
    "roadmaps": ["user_id", "roadmap"],
}

failures = 0
for table, columns in REQUIRED_COLUMNS.items():
    try:
        # Selecting the explicit columns fails if any of them is missing.
        client.table(table).select(",".join(columns)).limit(1).execute()
        print(f"OK    {table}: columns present ({', '.join(columns)})")
    except Exception as exc:
        failures += 1
        print(f"FAIL  {table}: {exc}")

if failures:
    print(f"\n{failures} table/column check(s) failed. Run schema.sql in the Supabase SQL editor.")
    sys.exit(1)

print("\nAll required tables and columns are reachable.")
