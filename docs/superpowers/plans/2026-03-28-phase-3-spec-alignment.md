# Phase 3 Unified Ingestion Runtime Spec Alignment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Bring Phase 3 into line with the approved spec by replacing session-only bookkeeping with a real unified ingestion runtime for file replay, simulated-edge replay, and RTSP sources.

**Architecture:** Keep Phase 3 bounded to device management and ingestion runtime supervision, but make `start` and `stop` operate on real runtime session handles rather than only creating database rows. Use one adapter contract for all three source types, one runtime manager that owns background supervision and reconnect state, and one API/UI surface that exposes live session health without pulling in recording, result ingest, playback, or rule evaluation.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy, Alembic, threading, React, TypeScript, pytest, Vitest

---

## Scope Contract

**Source spec:** `docs/superpowers/specs/2026-03-27-city-mot-system-design.md`

**Target slice:** `Phase 3: Device Management and Unified Ingestion Layer`

**Locked requirements:**
- unify file replay, simulated edge replay, and RTSP ingestion
- camera and edge-node CRUD
- source adapter abstraction
- stream session management
- health and reconnect state
- device management UI
- devices can be configured and started through the platform

**Locked non-goals:**
- Do not simplify into:
  - separate hard-coded local-video path logic and separate RTSP logic

## File Structure Map

- Modify: `apps/api/settings.py`
  - add runtime poll configuration for session supervision
- Modify: `apps/api/main.py`
  - install app lifespan and initialize/shutdown the ingestion runtime manager
- Modify: `apps/api/db/models/devices.py`
  - persist runtime heartbeat metadata for stream sessions
- Create: `alembic/versions/20260328_0004_phase3_ingestion_runtime.py`
  - add any new runtime/session supervision columns
- Modify: `apps/api/devices/adapters.py`
  - replace inline normalization-only branching with adapter objects behind one contract
- Create: `apps/api/devices/runtime.py`
  - add the runtime manager and supervised session worker abstraction
- Modify: `apps/api/devices/session_service.py`
  - make start/stop drive the runtime manager and persist live session state
- Modify: `apps/api/devices/schemas.py`
  - expose live runtime metadata in API responses
- Modify: `apps/api/routes/devices.py`
  - return the richer runtime-backed session payloads
- Modify: `tests/system/test_stream_sessions.py`
  - prove start launches a supervised runtime, updates heartbeat, and tracks reconnects
- Modify: `tests/system/test_devices_api.py`
  - prove API start/stop uses runtime state, not row-only bookkeeping
- Modify: `apps/web/src/devices/types.ts`
  - add runtime heartbeat metadata
- Modify: `apps/web/src/pages/DevicesPage.tsx`
  - present unified ingestion session state, heartbeat, and reconnect visibility
- Modify: `apps/web/src/pages/DevicesPage.test.tsx`
  - assert the page renders runtime-backed state
- Modify: `README.md`
  - document the Phase 3 unified ingestion runtime behavior

### Task 1: Add Failing Runtime Supervision Tests

**Files:**
- Modify: `tests/system/test_stream_sessions.py`
- Modify: `tests/system/test_devices_api.py`

- [ ] **Step 1: Write failing backend tests for real runtime-backed session start/stop**

Add tests that prove:
- existing camera and edge-node CRUD still works while runtime supervision is introduced
- `start_stream_session()` creates a session row, launches a runtime handle, and records `last_heartbeat_at`
- a failed runtime probe degrades the session and increments reconnect attempts
- `stop_stream_session()` stops the runtime handle and marks the session stopped

- [ ] **Step 2: Run focused backend tests to verify RED**

Run: `uv run pytest tests/system/test_stream_sessions.py tests/system/test_devices_api.py -q`
Expected: FAIL because the current implementation only writes session rows and does not supervise a live runtime.

### Task 2: Implement the Unified Ingestion Runtime

**Files:**
- Modify: `apps/api/settings.py`
- Modify: `apps/api/db/models/devices.py`
- Create: `alembic/versions/20260328_0004_phase3_ingestion_runtime.py`
- Modify: `apps/api/devices/adapters.py`
- Create: `apps/api/devices/runtime.py`
- Modify: `apps/api/devices/session_service.py`
- Modify: `apps/api/main.py`

- [ ] **Step 1: Add the runtime session persistence contract**

Persist runtime heartbeat metadata on `StreamSession` so live supervision is visible after start and stop.

- [ ] **Step 2: Implement adapter objects behind one source contract**

Replace source-type branching with one adapter interface that supports:
- source normalization
- initial probe
- subsequent health checks

- [ ] **Step 3: Implement the runtime manager**

Create a runtime manager that:
- owns one live runtime session per active camera
- runs background supervision for health checks
- updates session/camera status and reconnect counters
- shuts down cleanly on app shutdown

- [ ] **Step 4: Make session start/stop drive the runtime manager**

`start_stream_session()` must:
- create or reuse the session row
- start a real runtime handle
- wait for the initial probe result
- return the live session state

`stop_stream_session()` must:
- stop the runtime handle
- close any duplicate active rows
- return the stopped session state

- [ ] **Step 5: Run focused backend tests to verify GREEN**

Run: `uv run pytest tests/system/test_stream_sessions.py tests/system/test_devices_api.py -q`
Expected: PASS

### Task 3: Expose Runtime State Through API and UI

**Files:**
- Modify: `apps/api/devices/schemas.py`
- Modify: `apps/api/routes/devices.py`
- Modify: `apps/web/src/devices/types.ts`
- Modify: `apps/web/src/pages/DevicesPage.tsx`
- Modify: `apps/web/src/pages/DevicesPage.test.tsx`

- [ ] **Step 1: Write failing frontend tests for runtime-backed visibility**

Add assertions that the devices page shows:
- live session status
- reconnect attempts
- last heartbeat or equivalent runtime freshness
- unified source details from the normalized source payload

- [ ] **Step 2: Run the frontend test to verify RED**

Run: `npm --prefix apps/web test -- --run apps/web/src/pages/DevicesPage.test.tsx`
Expected: FAIL because the page does not yet render runtime heartbeat/state visibility.

- [ ] **Step 3: Implement API and UI contract updates**

Expose the new runtime metadata from the backend and render it in the `/devices` page without introducing Phase 4+ functionality.

- [ ] **Step 4: Run the frontend test to verify GREEN**

Run: `npm --prefix apps/web test -- --run apps/web/src/pages/DevicesPage.test.tsx`
Expected: PASS

### Task 4: Documentation and Final Verification

**Files:**
- Modify: `README.md`

- [ ] **Step 1: Update Phase 3 documentation**

Describe that Phase 3 now starts unified ingestion runtime sessions rather than only persisting session rows.

- [ ] **Step 2: Run final verification**

Run: `uv run pytest tests/system/test_stream_sessions.py tests/system/test_devices_api.py -q`
Expected: PASS

Run: `npm --prefix apps/web test -- --run apps/web/src/pages/DevicesPage.test.tsx`
Expected: PASS
