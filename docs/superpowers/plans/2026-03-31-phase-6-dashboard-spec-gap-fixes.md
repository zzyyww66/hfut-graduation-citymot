# Phase 6 Dashboard Spec Gap Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the two approved Phase 6 spec gaps by pushing runtime-only dashboard changes over websocket increments and by making `alert_count` represent active alerts instead of raw recent-event totals.

**Architecture:** Reuse the existing realtime aggregation service and websocket hub. Extract or centralize the dashboard refresh notifier so result ingest and device runtime changes share the same push path, and compute active alerts from current abnormal channel conditions rather than every recent event row.

**Tech Stack:** FastAPI, SQLAlchemy, pytest, React/Vitest, in-process realtime event hub

---

## Scope Contract

**Source spec:** `docs/superpowers/specs/2026-03-27-city-mot-system-design.md`; `docs/superpowers/specs/2026-03-30-phase-6-realtime-monitoring-dashboard-design.md`

**Target slice:** Phase 6 realtime monitoring dashboard websocket increment behavior and channel active-alert summary behavior

**Locked requirements:**

- `Phase 6 should use REST bootstrap + WebSocket increment updates rather than pure polling.`
- `The dashboard receives initial state through REST and state changes through WebSocket updates.`
- `Recommended event types:` `dashboard.snapshot.refreshed`, `channel.updated`, `focus.updated`, `event.created`, `overlay.updated`, `media.status.changed`
- `Each channel entry should include at least:` `active alert count`
- `left device-state rail` must show `clear indication of active alerts and focus state`

**Locked non-goals:**

- `Phase 6 does not implement the full Phase 7 historical playback and synchronized replay UI`
- `Phase 6 does not implement a plain symmetric video wall with no main analysis logic`

## File Structure

- Modify: `tests/system/test_realtime_ws_api.py`
- Modify: `tests/system/test_realtime_api.py`
- Modify: `apps/api/devices/runtime.py`
- Modify: `apps/api/results/service.py`
- Modify: `apps/api/realtime/service.py`
- Optional create: `apps/api/realtime/notifier.py`
- Optional create: `apps/api/realtime/alerts.py`

### Task 1: Lock runtime websocket behavior with a failing regression test

**Files:**
- Modify: `tests/system/test_realtime_ws_api.py`
- Modify: `apps/api/devices/runtime.py`
- Modify: `apps/api/results/service.py`
- Optional create: `apps/api/realtime/notifier.py`

- [ ] **Step 1: Write the failing test**

```python
def test_runtime_only_device_state_change_emits_dashboard_refresh_and_channel_update(...):
    ...
    expected_types = {"dashboard.snapshot.refreshed", "channel.updated"}
    assert expected_types <= observed_types
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/system/test_realtime_ws_api.py -k "runtime_only_device_state_change"`
Expected: FAIL because runtime stop/start paths do not publish dashboard websocket increments today.

- [ ] **Step 3: Write minimal implementation**

```python
def publish_realtime_dashboard_refreshes(*, camera_id: int) -> None:
    ...
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/system/test_realtime_ws_api.py -k "runtime_only_device_state_change"`
Expected: PASS

### Task 2: Lock active-alert counting semantics with a failing regression test

**Files:**
- Modify: `tests/system/test_realtime_api.py`
- Modify: `apps/api/realtime/service.py`
- Optional create: `apps/api/realtime/alerts.py`

- [ ] **Step 1: Write the failing test**

```python
def test_realtime_dashboard_channel_alert_count_counts_active_alerts_not_info_noise(...):
    ...
    assert target_channel["alert_count"] == 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/system/test_realtime_api.py -k "alert_count_counts_active_alerts"`
Expected: FAIL because `alert_count` currently reflects raw recent events.

- [ ] **Step 3: Write minimal implementation**

```python
def _count_active_alerts_for_channel(...)-> int:
    ...
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/system/test_realtime_api.py -k "alert_count_counts_active_alerts"`
Expected: PASS

### Task 3: Verify the integrated realtime slice

**Files:**
- Modify only if prior tasks expose integration gaps

- [ ] **Step 1: Run focused backend regression**

Run: `uv run pytest tests/system/test_realtime_api.py tests/system/test_realtime_ws_api.py`
Expected: PASS

- [ ] **Step 2: Run broader realtime regression**

Run: `uv run pytest tests/system/test_realtime_focus.py tests/system/test_realtime_api.py tests/system/test_realtime_media.py tests/system/test_realtime_runtime.py tests/system/test_realtime_ws_api.py`
Expected: PASS

- [ ] **Step 3: Re-run frontend page tests if payload semantics changed**

Run: `cd apps/web && npm test -- --run src/pages/RealtimePage.test.tsx`
Expected: PASS
