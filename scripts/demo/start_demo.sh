#!/usr/bin/env bash
# Start the complete CityMOT demo system.
#
# Usage:
#   ./scripts/demo/start_demo.sh
#
# Prerequisites:
#   - uv installed with Python dependencies (uv sync)
#   - Node.js and npm for frontend
#   - ffmpeg for HLS transcoding
#   - PostgreSQL configured in .env
#   - Demo dataset in runtime/demo/results/ (14 cameras)
#
# This script will:
#   1. Migrate the configured PostgreSQL database
#   2. Seed RBAC roles and bootstrap admin
#   3. Start the backend (FastAPI on port 8000)
#   4. Seed 14 demo cameras and start stream sessions
#   5. Start the frontend (Vite on port 5173)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
cd "$PROJECT_ROOT"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

log() { echo -e "${GREEN}[DEMO]${NC} $*"; }
warn() { echo -e "${YELLOW}[WARN]${NC} $*"; }
err() { echo -e "${RED}[ERROR]${NC} $*" >&2; }

cleanup() {
    log "Shutting down..."
    # Kill background processes
    if [ -n "${BACKEND_PID:-}" ]; then
        kill "$BACKEND_PID" 2>/dev/null || true
    fi
    if [ -n "${FRONTEND_PID:-}" ]; then
        kill "$FRONTEND_PID" 2>/dev/null || true
    fi
    # Also kill any uvicorn or vite processes we started
    pkill -f "uvicorn apps.api.main" 2>/dev/null || true
    pkill -f "vite.*apps/web" 2>/dev/null || true
    log "Done."
}
trap cleanup EXIT

# Check prerequisites
command -v uv >/dev/null || { err "uv not found. Install it first."; exit 1; }
command -v node >/dev/null || { err "node not found. Install Node.js first."; exit 1; }
command -v ffmpeg >/dev/null || { err "ffmpeg not found. Install it first."; exit 1; }

# Check demo dataset
if [ ! -f "runtime/demo/results/manifest.json" ]; then
    err "Demo dataset not found at runtime/demo/results/manifest.json"
    exit 1
fi

# Kill existing processes on our ports
log "Cleaning up existing processes..."
lsof -ti:8000 2>/dev/null | xargs kill -9 2>/dev/null || true
lsof -ti:5173 2>/dev/null | xargs kill -9 2>/dev/null || true
sleep 1

# Prepare runtime directories
log "Preparing runtime directories..."
mkdir -p runtime/recordings runtime/hls runtime/history/exports runtime/history/analysis-jobs

# Initialize database
log "Migrating configured database..."
uv run alembic upgrade head 2>&1 | grep -v "^INFO" || true

# Seed RBAC
log "Seeding RBAC roles..."
uv run python -m apps.api.bootstrap.seed_rbac 2>&1 | head -1

# Install frontend dependencies
log "Installing frontend dependencies..."
npm --prefix apps/web install --silent 2>&1 | tail -1

# Start backend
log "Starting backend on port 8000..."
uv run uvicorn apps.api.main:app --host 0.0.0.0 --port 8000 > /tmp/citymot-backend.log 2>&1 &
BACKEND_PID=$!

# Wait for backend to be ready
for i in $(seq 1 30); do
    if curl -s http://localhost:8000/api/v1/healthz > /dev/null 2>&1; then
        log "Backend is ready."
        break
    fi
    if [ "$i" -eq 30 ]; then
        err "Backend failed to start. Check /tmp/citymot-backend.log"
        exit 1
    fi
    sleep 1
done

# Seed demo cameras and start sessions
log "Seeding 14 demo cameras..."
uv run python -m scripts.demo.seed_demo 2>&1

# Start frontend
log "Starting frontend on port 5173..."
npm --prefix apps/web run dev -- --host 0.0.0.0 --port 5173 > /tmp/citymot-frontend.log 2>&1 &
FRONTEND_PID=$!

# Wait for frontend
for i in $(seq 1 15); do
    if curl -s http://localhost:5173 > /dev/null 2>&1; then
        log "Frontend is ready."
        break
    fi
    sleep 1
done

echo ""
log "========================================"
log "  City MOT Demo is running!"
log "========================================"
log ""
log "  Frontend:  http://localhost:5173"
log "  Backend:   http://localhost:8000"
log "  API Docs:  http://localhost:8000/docs"
log ""
log "  Login:     admin@citymot.io / change-me-now"
log ""
log "  Backend log:  /tmp/citymot-backend.log"
log "  Frontend log: /tmp/citymot-frontend.log"
log ""
log "  Press Ctrl+C to stop."
log "========================================"

# Wait for either process to exit
wait -n "$BACKEND_PID" "$FRONTEND_PID" 2>/dev/null || true
