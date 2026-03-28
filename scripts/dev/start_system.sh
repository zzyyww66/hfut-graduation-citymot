#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT_DIR"

mkdir -p runtime/recordings

echo "Starting PostgreSQL and Redis..."
docker compose -f compose.system.yml up -d postgres redis

echo
echo "Next commands:"
echo "  cp .env.system.example .env"
echo "  uv sync --all-extras --all-groups"
echo "  CITYMOT_DATABASE_URL=postgresql+psycopg://citymot:citymot@localhost:5432/citymot uv run alembic upgrade head"
echo "  uv run uvicorn apps.api.main:app --reload --host 0.0.0.0 --port 8000"
echo "  npm --prefix apps/web install"
echo "  npm --prefix apps/web run dev -- --host 0.0.0.0 --port 5173"
