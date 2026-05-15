#!/usr/bin/env bash
# Start the complete CityMOT demo system.
#
# Usage:
#   ./scripts/demo/start_demo.sh
#
# Prerequisites:
#   - uv installed
#   - Node.js and npm for frontend
#   - ffmpeg/ffprobe for HLS transcoding and demo recording registration
#   - PostgreSQL configured in .env
#   - Demo dataset in runtime/demo/results/ (14 cameras)
#
# This script will:
#   1. Migrate the configured PostgreSQL database
#   2. Seed RBAC roles and bootstrap admin
#   3. Start the backend (FastAPI on port 8000)
#   4. Seed 14 demo cameras and start stream sessions
#   5. Hide demo-14 so it can be recreated from the frontend during presentation
#   6. Register demo recordings for the history page
#   7. Repair stale demo event/statistics rows from previous runs
#   8. Start the frontend (Vite on port 5173)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
cd "$PROJECT_ROOT"

STARTUP_LOG="${CITYMOT_STARTUP_LOG:-/tmp/citymot-demo-startup.log}"
: > "$STARTUP_LOG"
exec > >(tee -a "$STARTUP_LOG") 2>&1

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

log() { echo -e "${GREEN}[DEMO]${NC} $*"; }
warn() { echo -e "${YELLOW}[WARN]${NC} $*"; }
err() { echo -e "${RED}[ERROR]${NC} $*" >&2; }

cleanup() {
    local exit_code=$?
    if [ "$exit_code" -ne 0 ]; then
        err "Startup failed. Full startup log: $STARTUP_LOG"
        if [ -f /tmp/citymot-backend.log ]; then
            err "Backend log: /tmp/citymot-backend.log"
        fi
        if [ -f /tmp/citymot-frontend.log ]; then
            err "Frontend log: /tmp/citymot-frontend.log"
        fi
    fi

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

    if [ "$exit_code" -ne 0 ] && [ "${CITYMOT_NO_PAUSE_ON_ERROR:-0}" != "1" ] && [ -r /dev/tty ]; then
        printf '\nCityMOT demo startup failed. Press Enter to close this window...' > /dev/tty
        read -r _ < /dev/tty || true
    fi
}
trap cleanup EXIT

log "Startup log: $STARTUP_LOG"

# Check prerequisites
command -v uv >/dev/null || { err "uv not found. Install it first."; exit 1; }
command -v node >/dev/null || { err "node not found. Install Node.js first."; exit 1; }
command -v ffmpeg >/dev/null || { err "ffmpeg not found. Install it first."; exit 1; }
command -v ffprobe >/dev/null || { err "ffprobe not found. Install it first."; exit 1; }
command -v curl >/dev/null || { err "curl not found. Install it first."; exit 1; }

if [ ! -f ".env" ]; then
    warn ".env not found; copying .env.example for local demo defaults."
    cp .env.example .env
fi

# Check demo dataset
if [ ! -f "runtime/demo/results/manifest.json" ]; then
    err "Demo dataset not found at runtime/demo/results/manifest.json"
    exit 1
fi

video_count=$(find runtime/demo/results/videos -maxdepth 1 -name 'demo-*.mp4' 2>/dev/null | wc -l | tr -d ' ')
result_count=$(find runtime/demo/results/results -maxdepth 1 -name 'demo-*.jsonl' 2>/dev/null | wc -l | tr -d ' ')
if [ "$video_count" -lt 14 ] || [ "$result_count" -lt 14 ]; then
    err "Demo dataset is incomplete: videos=$video_count jsonl=$result_count, expected 14 each."
    exit 1
fi

# Kill existing processes on our ports
log "Cleaning up existing processes..."
for port in 8000 5173; do
    port_pids="$(lsof -ti:"$port" 2>/dev/null || true)"
    if [ -n "$port_pids" ]; then
        kill -9 $port_pids 2>/dev/null || true
    fi
done
sleep 1

# Prepare runtime directories
log "Preparing runtime directories..."
mkdir -p runtime/recordings runtime/hls runtime/history/exports runtime/history/analysis-jobs

if [ "${CITYMOT_FORCE_UV_SYNC:-0}" = "1" ] || [ ! -d ".venv" ]; then
    log "Installing Python dependencies with uv..."
    uv sync --all-extras --all-groups
else
    log "Python virtualenv exists; skipping uv sync. Set CITYMOT_FORCE_UV_SYNC=1 to force reinstall."
fi

log "Checking configured database..."
uv run python - <<'PY'
from sqlalchemy import create_engine, text
from apps.api.settings import get_settings

settings = get_settings()
engine = create_engine(settings.database_url, future=True)
with engine.connect() as conn:
    conn.execute(text("select 1"))
print("database ok")
PY

log "Migrating configured database..."
uv run alembic upgrade head

# Seed RBAC
log "Seeding RBAC roles..."
uv run python -m apps.api.bootstrap.seed_rbac

# Install frontend dependencies
if [ "${CITYMOT_FORCE_NPM_INSTALL:-0}" = "1" ] || [ ! -d "apps/web/node_modules" ]; then
    log "Installing frontend dependencies..."
    npm --prefix apps/web install --silent 2>&1 | tail -1
else
    log "Frontend node_modules exists; skipping npm install. Set CITYMOT_FORCE_NPM_INSTALL=1 to force reinstall."
fi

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

if [ "${CITYMOT_HIDE_DEMO_14_ON_START:-1}" = "1" ]; then
    uv run python -m scripts.demo.hide_demo_camera \
        --api-timeout-seconds "${CITYMOT_DEMO_HIDE_API_TIMEOUT_SECONDS:-30}" \
        hide demo-14 \
        --force-db-stop >/dev/null
else
    warn "Keeping demo-14 visible because CITYMOT_HIDE_DEMO_14_ON_START=0."
fi

if [ "${CITYMOT_REGISTER_HISTORY_DEMO:-1}" = "1" ]; then
    log "Registering demo recordings for history playback..."
    uv run python -m scripts.demo.register_demo_recordings
else
    warn "Skipping history recording registration because CITYMOT_REGISTER_HISTORY_DEMO=0."
fi

if [ "${CITYMOT_REPAIR_DEMO_EVENTS_ON_START:-1}" = "1" ]; then
    log "Repairing stale demo event statistics..."
    uv run python -m scripts.demo.repair_demo_events
else
    warn "Skipping demo event repair because CITYMOT_REPAIR_DEMO_EVENTS_ON_START=0."
fi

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
    if [ "$i" -eq 15 ]; then
        err "Frontend failed to start. Check /tmp/citymot-frontend.log"
        exit 1
    fi
    sleep 1
done

FRONTEND_URL="$(uv run python - <<'PY'
from apps.api.settings import get_settings

print(get_settings().ui_origin.rstrip("/"))
PY
)"

echo ""
log "========================================"
log "  City MOT Demo is running!"
log "========================================"
log ""
log "  Frontend:  $FRONTEND_URL"
log "  Backend:   http://localhost:8000"
log "  API Docs:  http://localhost:8000/docs"
log ""
log "  Login:     admin@citymot.io / change-me-now"
log ""
log "  Backend log:  /tmp/citymot-backend.log"
log "  Frontend log: /tmp/citymot-frontend.log"
log ""
log "  Realtime: $FRONTEND_URL/realtime"
log "  History:  $FRONTEND_URL/history?camera_ids=1&camera_ids=2&camera_ids=3&primary_camera_id=1"
log ""
log "  Press Ctrl+C to stop."
log "========================================"

# Wait for either process to exit
wait -n "$BACKEND_PID" "$FRONTEND_PID" 2>/dev/null || true
