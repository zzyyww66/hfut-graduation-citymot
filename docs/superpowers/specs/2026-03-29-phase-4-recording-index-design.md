# Phase 4 Recording Segments and Time Index Design

## Context

Phase 4 extends the Phase 3 device-management and unified-ingestion slice with recording and indexed segment lookup. The implementation starts from the committed `codex/phase-3-device-ingestion` baseline, where camera CRUD, source normalization, stream-session lifecycle state, and the `/devices` management page already exist.

The Phase 4 source requirements come from [`docs/superpowers/specs/2026-03-27-city-mot-system-design.md`](/home/zyw/v2/boxmot_demo2/.worktrees/phase-4-recording-index/docs/superpowers/specs/2026-03-27-city-mot-system-design.md):

- fixed-duration segment recording
- segment metadata storage
- time-range segment query
- integrity and retention metadata
- recording health indicators

Deliverable:

- all active streams produce indexed recording segments

Do not simplify into:

- one huge file per stream

## Scope Decisions

The following scope decisions were explicitly approved before writing this design:

- `file` and `simulated_edge` sources must produce real recording segments, on-disk metadata, and indexed query results in Phase 4.
- `rtsp` keeps the recorder interface and test contract in Phase 4, but does not need full real segment persistence yet.
- Phase 4 does not introduce a new primary navigation page. Recording status, recent segments, and time-range query stay inside the existing `/devices` page.

## Goals

- Record active `file` and `simulated_edge` sessions into fixed-duration segments.
- Persist recording metadata in a dedicated recording index domain instead of embedding it in stream-session rows.
- Expose camera/time-range recording lookup that later phases can reuse for playback, result alignment, and offline re-analysis.
- Surface recording health separately from stream-source health.
- Preserve a clean upgrade path for Phases 5 through 8 without forcing a full independent recording runtime in Phase 4.

## Chosen Architecture

Phase 4 uses a session-driven but domain-separated design:

`Source Adapter -> Stream Session Worker -> Recorder -> Recording Index Service -> Devices Page Recording Panel`

The stream-session runtime created in Phase 3 remains the orchestration boundary. It starts and stops a recorder for each active session, but it does not own recording persistence rules or query behavior. Recording becomes a separate domain with its own models, services, schemas, routes, and tests.

This is intentionally not a full independent recording runtime yet. The key Phase 5-8 dependency is a stable segment index and health contract, not a separate process tree. Phase 4 therefore prioritizes correct segment metadata, query semantics, and failure signaling over early runtime separation.

## Service Boundaries

### Devices Runtime

The Phase 3 ingestion runtime keeps responsibility for:

- stream-session lifecycle
- source probing and reconnects
- source health state
- starting and stopping a recorder alongside each active session

It must not become the home for recording query logic, retention policy evaluation, or segment resolution APIs.

### Recording Domain

The new recording domain owns:

- segment file layout and write/finalize behavior
- recording-segment persistence
- camera/time-range segment lookup
- recording health summaries
- retention metadata and expiry markers
- gap detection for query responses

This boundary is chosen so Phase 7 playback and Phase 8 offline re-analysis can depend on the recording domain directly without reusing device-runtime internals.

## Data Model

Phase 4 adds a dedicated `recording_segments` table.

Required columns:

- `id`
- `camera_id`
- `stream_session_id`
- `segment_index`
- `start_timestamp`
- `end_timestamp`
- `local_path`
- `container`
- `codec`
- `fps`
- `frame_count`
- `duration_seconds`
- `status`
- `integrity_flag`
- `retention_expires_at`
- `created_at`
- `updated_at`

### Segment Status

`status` describes the persistence lifecycle of one segment:

- `writing`
- `finalized`
- `partial`
- `failed`
- `expired`

### Integrity Flag

`integrity_flag` describes whether the stored segment is safe for later replay and re-analysis:

- `ok`
- `truncated`
- `missing_file`
- `corrupt`

`stream_sessions.health_state` remains the source/runtime health field. Recording health is derived separately from recent segment outcomes and writer activity.

## Recording Lifecycle

When a stream session starts:

1. The runtime creates a recorder bound to the session descriptor and the resolved camera/source metadata.
2. The recorder opens the current segment writer for that session.
3. Frames from the active source are appended to the current segment until the fixed-duration threshold is reached.
4. The current segment is finalized, persisted to the index, and the next segment opens immediately.

When a source runs dry or a stop request arrives:

- a fully completed segment is marked `finalized`
- an incomplete but readable segment is marked `partial`
- a write/finalize/storage failure is marked `failed`

When a write failure occurs:

- the affected segment row records `status=failed`
- `integrity_flag` reflects the best-known failure class
- recording health becomes degraded
- the stream session may continue retrying source access according to Phase 3 behavior

## Recording Health Model

Phase 4 introduces recorder health as a separate summary computed from:

- whether a writer is currently active for the session
- the status and integrity of the most recent segment
- the recency of the latest successful finalize event
- the latest recorder error, if any

This prevents source health and recording health from being collapsed into one ambiguous state. A session can be source-healthy but recording-degraded, or source-degraded while still exposing useful historical segments already written.

## Storage Layout

Phase 4 writes recording data under `CITYMOT_RECORDINGS_ROOT` using a camera- and time-bucketed directory layout:

`<recording_root>/<camera_slug>/<YYYY>/<MM>/<DD>/<HH>/<stream_session_id>/segment-<segment_index>/`

Each segment directory contains:

- the recorded segment payload
- `metadata.json`
- optional auxiliary artifacts such as a first-frame thumbnail if useful for debugging

`metadata.json` mirrors the index row with at least:

- `camera_id`
- `stream_session_id`
- `segment_index`
- `start_timestamp`
- `end_timestamp`
- `frame_count`
- `fps`
- `status`
- `integrity_flag`

The database is the authoritative query index. Disk metadata exists for recovery, validation, and operational debugging.

## Query Contract

Phase 4 adds a recording lookup API that supports:

- `camera_id`
- `start`
- `end`
- `include_expired`

The response returns:

- ordered segments overlapping the requested time range
- a recording-health summary for the camera
- explicit gap objects when coverage is not continuous across the requested range

Gap reporting is mandatory. The API must never imply a continuous recording range when segments are missing, partial, or failed. This is the semantic foundation that Phase 7 timeline gap markers and Phase 8 replay-job selection will reuse.

## Frontend Surface

Phase 4 extends the existing `/devices` page instead of creating a new top-level route.

The page gains:

- per-camera recording health indicators
- a recent-segments panel for the selected camera
- retention summary display
- a time-range query form and inline result panel
- explicit gap and degraded-segment presentation

Phase 4 does not add real playback controls. The UI only proves that segments are being produced, indexed, and queried by time.

## Testing Strategy

Phase 4 validation must cover three layers.

### Backend runtime and persistence

- starting a `file` session creates indexed segments
- starting a `simulated_edge` session creates indexed segments
- segment rollover occurs at the configured duration boundary
- source exhaustion or stop produces `partial` or `finalized` rows as appropriate
- write failures degrade recording health and produce failed segment rows

### Backend API

- camera/time-range queries return ordered overlapping segments
- gaps are explicit in query responses
- per-camera recording status summarizes the latest recorder state
- expired segments remain queryable only when explicitly requested

### Frontend

- `/devices` shows recording health without adding a new primary navigation page
- the page displays recent segments and time-range query results
- gaps and degraded segments are visible and not disguised as normal coverage

## Explicit Non-Goals

Phase 4 does not implement:

- Phase 5 structured result upload or central result ingestion
- Phase 6 realtime monitoring dashboard or WebSocket streaming
- Phase 7 media playback controls or overlay replay
- Phase 8 offline worker execution or result-version management
- a full retention janitor subsystem
- real persisted `rtsp` recording segments

## Why This Supports Later Phases

This design is intentionally optimized for Phase 5 through Phase 8:

- Phase 5 can align uploaded detections, tracks, and events to `recording_segments` by `camera_id`, `stream_session_id`, and segment time range.
- Phase 6 can reuse recording health and recent-segment summaries in the monitoring shell.
- Phase 7 can build playback and timeline components on top of the existing time-range query and gap semantics.
- Phase 8 can feed offline re-analysis jobs from the same indexed segment lookup without coupling workers to device runtime internals.

The recorder can later move into an independent runtime if operational needs justify it. That refactor will remain mechanical as long as the segment index, query APIs, and health contracts defined here stay stable.
