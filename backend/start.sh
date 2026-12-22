#!/bin/sh
# Start the Smart Digital Library backend on a hosted platform.
# Runs database migrations, seeds the catalogue (idempotent — safe on
# every restart), then serves the API on $PORT.
set -e

echo "Running database migrations..."
alembic upgrade head

echo "Seeding catalogue (idempotent)..."
python seed.py

echo "Starting API on port ${PORT:-8000}..."
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
