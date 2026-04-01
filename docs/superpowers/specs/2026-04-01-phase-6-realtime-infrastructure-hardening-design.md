# Phase 6 Realtime Infrastructure Hardening Design

Date: 2026-04-01
Status: Approved in conversation, written before implementation

## 1. Purpose

This document hardens two Phase 6 areas that are already functional but still below the intended medium-term architecture:

- platform runtime event persistence semantics
- realtime media provider abstraction

The goal is to remove two sources of predictable future refactor pressure without changing the existing Phase 6 `/realtime` frontend contract.

## 2. Scope

This design only changes backend persistence and service boundaries behind the existing Phase 6 dashboard contracts.

In scope:

- preserve platform runtime event history as an append-only event log
- keep a separate current active-condition view for dashboard aggregation
- introduce a stable realtime media provider boundary
- keep the current recording-segment-backed HLS implementation as the default provider
- keep existing REST, websocket, and HLS route contracts compatible

Out of scope:

- Phase 7 historical playback UI
- a second realtime media provider implementation
- Phase 9 rule management or event rule authoring
- frontend contract redesign

## 3. Source Requirements

From `docs/superpowers/specs/2026-03-30-phase-6-realtime-monitoring-dashboard-design.md`:

- platform runtime events should be persisted for dashboard restore, diagnostics, and later Phase 9 reuse
- the realtime media layer must leave an explicit provider boundary for a future dedicated realtime transcode path
- dashboard bootstrap and websocket contracts must remain stable
- Phase 6 should remain extendable for later phases without redefining the Phase 5 result pipeline

## 4. Current Problems

### 4.1 Platform Runtime Events

`platform_runtime_events` currently behaves like a de-duplicated current-state table because a global unique `signature_key` prevents repeated inserts for the same condition. This makes dashboard reads stable, but it collapses historical recurrence and weakens future diagnostics and statistics.

### 4.2 Realtime Media Provider

Realtime services and media routes instantiate `RecordingSegmentHlsProvider` directly. The current implementation works, but the boundary is not truly swappable because the dashboard service layer depends on a concrete provider class instead of a stable provider contract.

## 5. Design

### 5.1 Runtime Event Log Plus Active State

Keep `platform_runtime_events` as the historical event log. Remove its global uniqueness behavior so repeated occurrences of the same condition can be stored over time.

Add a new table, `platform_runtime_event_states`, that tracks which normalized platform conditions are currently active for dashboard purposes.

Behavior:

- when a normalized platform condition becomes active for the first time, insert one event-log row and upsert one active-state row
- when the same condition remains active across repeated snapshot builds, keep the active-state row but do not write duplicate event-log rows
- when the condition disappears, delete the active-state row
- dashboard event merging uses:
  - recent result events
  - recent event-log rows
  - currently active platform conditions derived from `platform_runtime_event_states`

This preserves current dashboard semantics while restoring historical recurrence.

### 5.2 Realtime Media Provider Boundary

Introduce a `RealtimeMediaProvider` protocol with the two operations already needed by the existing system:

- `materialize(...)`
- `resolve_asset_path(...)`

Keep `RecordingSegmentHlsProvider` as the default implementation.

Add one accessor, `get_realtime_media_provider()`, used by:

- realtime dashboard snapshot aggregation
- realtime media asset routes

This keeps the current HLS flow intact while removing service-layer coupling to a concrete provider class.

## 6. Data Model Changes

### 6.1 `platform_runtime_events`

Treat as append-only history:

- keep existing columns
- drop the global unique constraint on `signature_key`

### 6.2 `platform_runtime_event_states`

Add a new table with the minimum fields needed for active-condition tracking:

- `id`
- `camera_id`
- `stream_session_id`
- `event_type`
- `source_kind = platform`
- `severity`
- `title`
- `detail`
- `signature_key`
- `focus_recommended`
- `focus_reason`
- `first_occurred_at`
- `last_observed_at`
- `created_at`
- `updated_at`

`signature_key` should be unique in this new table because this table represents current active state, not historical recurrence.

## 7. Migration Strategy

- create a new alembic revision
- drop the unique constraint on `platform_runtime_events.signature_key`
- create `platform_runtime_event_states`
- backfill active-state rows from the latest event rows per signature so the dashboard remains continuous after upgrade

No frontend data contract changes are required.

## 8. Testing Strategy

Backend regression coverage must prove:

- repeated platform conditions can be preserved as distinct event-log rows
- repeated dashboard reads do not spam duplicate historical rows while a condition remains active
- active-state rows are removed when a condition clears
- realtime dashboard aggregation still shows current active platform conditions
- realtime services and routes use the provider accessor instead of hard-coding `RecordingSegmentHlsProvider`
- existing realtime API, websocket, and runtime media tests remain green

## 9. Acceptance Criteria

This hardening work is complete when:

- platform runtime event history no longer collapses repeated occurrences into one permanent row
- dashboard reads still expose stable current active platform conditions
- the Phase 6 `/realtime` API contract is unchanged
- realtime media services depend on a provider boundary rather than directly instantiating `RecordingSegmentHlsProvider`
- the current recording-segment-backed HLS path remains the default provider
- focused realtime backend regressions pass without breaking existing Phase 6 behavior
