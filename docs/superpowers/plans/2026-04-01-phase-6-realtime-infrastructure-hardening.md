# Phase 6 Realtime Infrastructure Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the two approved medium-term Phase 6 architecture risks by restoring historical semantics for platform runtime events and by extracting a stable realtime media provider boundary without changing the existing `/realtime` frontend contract.

**Architecture:** Split platform runtime persistence into an append-only event log plus a current active-state table, and move realtime media access behind a provider accessor that still defaults to the existing recording-segment-backed HLS implementation. Keep the Phase 6 REST, websocket, and HLS route contracts unchanged.

**Tech Stack:** FastAPI, SQLAlchemy, Alembic, pytest, SQLite test DB, React/Vitest regression suite

---

## Scope Contract

**Source spec:** `docs/superpowers/specs/2026-03-27-city-mot-system-design.md`; `docs/superpowers/specs/2026-03-30-phase-6-realtime-monitoring-dashboard-design.md`; `docs/superpowers/specs/2026-04-01-phase-6-realtime-infrastructure-hardening-design.md`

**Target slice:** Phase 6 backend hardening for platform runtime event persistence semantics and realtime media provider abstraction

**Locked requirements:**

- `persist platform-originated realtime events for dashboard restore, diagnostics, and later Phase 9 reuse`
- `the realtime media layer ... leaves an explicit provider boundary for later dedicated low-latency transcode output`
- `Phase 6 should use REST bootstrap + WebSocket increment updates rather than pure polling`
- `the dashboard receives initial state through REST and state changes through WebSocket updates`
- `the resulting contracts remain extendable for Phase 7, Phase 8, and Phase 9 without redefining the Phase 5 result pipeline`

**Locked non-goals:**

- `Phase 6 does not implement the full Phase 7 historical playback and synchronized replay UI`
- `Phase 6 does not implement Phase 9 rule configuration and formal rule-engine management`
- `Phase 6 does not implement frontend-direct reads from local files`
- this hardening task does not add a second realtime media provider implementation

## File Structure

- Modify: `apps/api/db/models/realtime.py`
- Modify: `apps/api/db/models/__init__.py`
- Create: `alembic/versions/20260401_0010_phase6_realtime_hardening.py`
- Create: `apps/api/realtime/provider.py`
- Modify: `apps/api/realtime/media.py`
- Modify: `apps/api/realtime/service.py`
- Modify: `apps/api/routes/realtime.py`
- Modify: `tests/system/test_realtime_api.py`
- Modify: `tests/system/test_realtime_runtime.py`
- Modify: `tests/system/test_realtime_media.py`

### Task 1: Lock the new platform-event persistence semantics with failing tests

**Files:**
- Modify: `tests/system/test_realtime_api.py`
- Modify: `apps/api/realtime/service.py`
- Modify: `apps/api/db/models/realtime.py`

- [ ] **Step 1: Write the failing tests**

Add focused regressions that prove:

```python
def test_realtime_dashboard_repeated_platform_condition_preserves_history_without_duplicate_active_state(...):
    ...

def test_realtime_dashboard_clears_platform_active_state_when_condition_resolves(...):
    ...
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/system/test_realtime_api.py -k "preserves_history_without_duplicate_active_state or clears_platform_active_state_when_condition_resolves" -q`
Expected: FAIL because the current schema collapses repeated platform conditions behind the unique `signature_key` row and has no separate active-state lifecycle.

- [ ] **Step 3: Write minimal persistence model changes**

Implement:

```python
class PlatformRuntimeEventState(Base):
    __tablename__ = "platform_runtime_event_states"
    ...
```

and adjust runtime-event service helpers so event-log inserts and active-state upserts are separate operations.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/system/test_realtime_api.py -k "preserves_history_without_duplicate_active_state or clears_platform_active_state_when_condition_resolves" -q`
Expected: PASS

### Task 2: Add and verify the schema migration

**Files:**
- Create: `alembic/versions/20260401_0010_phase6_realtime_hardening.py`
- Modify: `apps/api/db/models/realtime.py`

- [ ] **Step 1: Write the migration**

The migration must:

```python
def upgrade() -> None:
    ...
    # drop unique constraint on platform_runtime_events.signature_key
    # create platform_runtime_event_states
    # backfill latest active states
```

- [ ] **Step 2: Run targeted migration verification**

Run: `uv run pytest tests/system/test_realtime_api.py -k "dedupes_runtime_platform_event_rows_across_repeated_reads" -q`
Expected: FAIL or need update because the old assertion assumes event-log uniqueness semantics.

- [ ] **Step 3: Update the regression to the new behavior**

Change the assertion so it checks:

```python
assert event_log_count >= 1
assert active_state_count == 1
```

- [ ] **Step 4: Run migration-sensitive tests**

Run: `uv run pytest tests/system/test_realtime_api.py -k "platform_event" -q`
Expected: PASS

### Task 3: Lock the media provider boundary with failing tests

**Files:**
- Modify: `tests/system/test_realtime_media.py`
- Modify: `tests/system/test_realtime_runtime.py`
- Create: `apps/api/realtime/provider.py`
- Modify: `apps/api/realtime/service.py`
- Modify: `apps/api/routes/realtime.py`

- [ ] **Step 1: Write the failing tests**

Add regressions that patch the provider accessor rather than the concrete provider class:

```python
def test_realtime_dashboard_uses_media_provider_accessor(...):
    ...

def test_realtime_media_routes_use_media_provider_accessor(...):
    ...
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/system/test_realtime_runtime.py tests/system/test_realtime_media.py -k "provider_accessor" -q`
Expected: FAIL because the current code constructs `RecordingSegmentHlsProvider()` directly inside services and routes.

- [ ] **Step 3: Write minimal provider abstraction**

Add:

```python
class RealtimeMediaProvider(Protocol):
    def materialize(...): ...
    def resolve_asset_path(...): ...

def get_realtime_media_provider() -> RealtimeMediaProvider:
    return RecordingSegmentHlsProvider()
```

Then switch the realtime service and media routes to use the accessor.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/system/test_realtime_runtime.py tests/system/test_realtime_media.py -k "provider_accessor" -q`
Expected: PASS

### Task 4: Verify the hardened realtime backend slice

**Files:**
- Modify only if the focused regressions expose integration gaps

- [ ] **Step 1: Run focused realtime backend regressions**

Run: `uv run pytest tests/system/test_realtime_api.py tests/system/test_realtime_media.py tests/system/test_realtime_runtime.py tests/system/test_realtime_ws_api.py -q`
Expected: PASS

- [ ] **Step 2: Run broader realtime regressions**

Run: `uv run pytest tests/system/test_realtime_focus.py tests/system/test_realtime_api.py tests/system/test_realtime_media.py tests/system/test_realtime_runtime.py tests/system/test_realtime_ws_api.py -q`
Expected: PASS

- [ ] **Step 3: Re-run frontend realtime regressions**

Run: `cd apps/web && npm test -- --run src/pages/RealtimePage.test.tsx src/realtime/realtimeSocket.test.ts src/realtime/HlsVideo.test.tsx src/realtime/RealtimeOverlayLayer.test.tsx`
Expected: PASS
