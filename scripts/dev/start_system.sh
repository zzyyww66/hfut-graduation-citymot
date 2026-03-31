#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT_DIR"

if ! command -v docker >/dev/null 2>&1; then
  echo "Error: docker is required to start PostgreSQL and Redis. Install Docker and retry." >&2
  exit 1
fi

mkdir -p runtime/recordings
mkdir -p runtime/demo/results
mkdir -p runtime/hls

echo "Starting PostgreSQL and Redis and waiting for readiness..."
docker compose -f compose.system.yml up -d --wait postgres redis

echo
echo "Next commands:"
echo "  cp .env.system.example .env"
echo "  uv sync --all-extras --all-groups"
echo "  uv run alembic upgrade head"
echo "  uv run python -m apps.api.bootstrap.seed_rbac"
echo "  uv run uvicorn apps.api.main:app --reload --host 0.0.0.0 --port 8000"
echo "  npm --prefix apps/web install"
echo "  npm --prefix apps/web run dev -- --host 0.0.0.0 --port 5173"
