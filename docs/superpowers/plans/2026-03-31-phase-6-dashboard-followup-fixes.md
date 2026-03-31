# Phase 6 Dashboard Follow-Up Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the remaining verified Phase 6 realtime dashboard issues around event-window saturation, platform runtime event dedupe, and alignment-warning alert semantics.

**Architecture:** Keep the current realtime aggregation shape, but tighten three boundaries: event merging must preserve current active platform alerts under a capped event window, persisted platform runtime events need a database-backed dedupe key, and result/alignment warning state must separate historical totals from current active warning conditions.

**Tech Stack:** FastAPI, SQLAlchemy, Alembic, pytest, in-process realtime event hub

---

## Scope Contract

**Source spec:** `docs/superpowers/specs/2026-03-27-city-mot-system-design.md`; `docs/superpowers/specs/2026-03-30-phase-6-realtime-monitoring-dashboard-design.md`

**Target slice:** Phase 6 realtime aggregation correctness for unified event stream visibility, runtime-event persistence safety, and active alert semantics

**Locked requirements:**

- `The realtime event stream should combine:`
- `result-package events from Phase 5 when present`
- `platform runtime events such as device offline, ingest degradation, alignment warnings, and replay/result freshness issues`
- `Phase 6 should use REST bootstrap + WebSocket increment updates rather than pure polling.`
- `Each channel entry should include at least:` `active alert count`
- `left device-state rail` must show `clear indication of active alerts and focus state`

**Locked non-goals:**

- `Phase 6 does not implement the full Phase 7 historical playback and synchronized replay UI`
- `Phase 6 does not implement cross-camera global identity association`

## File Structure

- Modify: `apps/api/realtime/service.py`
- Modify: `apps/api/results/service.py`
- Modify: `apps/api/results/schemas.py`
- Modify: `apps/api/db/models/realtime.py`
- Create: `alembic/versions/20260331_0009_phase6_platform_event_signature.py`
- Modify: `tests/system/test_realtime_api.py`
- Modify: `tests/system/test_realtime_models.py`
- Modify: `tests/system/test_results_service.py`

### Task 1: Lock event-window saturation behavior with a failing test

**Files:**
- Modify: `tests/system/test_realtime_api.py`
- Modify: `apps/api/realtime/service.py`

- [ ] **Step 1: Write the failing test**
- [ ] **Step 2: Run it and confirm a current active platform alert is dropped when the recent event window is already full**
- [ ] **Step 3: Implement the minimal merge policy change that keeps active platform conditions visible without regressing existing “real events remain visible” behavior**
- [ ] **Step 4: Re-run the focused test and the existing capped-window realtime test**

### Task 2: Lock platform runtime event dedupe at the schema layer

**Files:**
- Modify: `tests/system/test_realtime_models.py`
- Modify: `apps/api/db/models/realtime.py`
- Create: `alembic/versions/20260331_0009_phase6_platform_event_signature.py`
- Modify: `apps/api/realtime/service.py`

- [ ] **Step 1: Write the failing metadata/schema regression**
- [ ] **Step 2: Run it and confirm the model/migrated table do not yet expose a unique signature key**
- [ ] **Step 3: Add a database-backed signature key plus conflict-safe insert/reload behavior for synthesized platform runtime events**
- [ ] **Step 4: Re-run the focused model and realtime API regressions**

### Task 3: Lock alignment-warning semantics with failing tests

**Files:**
- Modify: `tests/system/test_results_service.py`
- Modify: `tests/system/test_realtime_api.py`
- Modify: `apps/api/results/service.py`
- Modify: `apps/api/results/schemas.py`
- Modify: `apps/api/realtime/service.py`

- [ ] **Step 1: Write one failing test for historical alignment warnings being double-counted in result status and one for stale historical warnings inflating active alert state**
- [ ] **Step 2: Run them and confirm they fail for the intended reasons**
- [ ] **Step 3: Implement separate historical-total and latest-batch alignment warning fields, and derive active alignment-warning conditions only from the current/latest batch signal**
- [ ] **Step 4: Re-run focused result-status and realtime-dashboard regressions**

### Task 4: Verify the integrated realtime slice

**Files:**
- Modify only if previous tasks expose integration bugs

- [ ] **Step 1: Run focused backend regression**
Run: `uv run pytest tests/system/test_realtime_api.py tests/system/test_realtime_models.py tests/system/test_results_service.py`

- [ ] **Step 2: Run broader realtime regression**
Run: `uv run pytest tests/system/test_realtime_focus.py tests/system/test_realtime_api.py tests/system/test_realtime_media.py tests/system/test_realtime_runtime.py tests/system/test_realtime_ws_api.py`

- [ ] **Step 3: Re-run the relevant frontend socket/page tests**
Run: `cd apps/web && npm test -- --run src/pages/RealtimePage.test.tsx src/realtime/realtimeSocket.test.ts`
