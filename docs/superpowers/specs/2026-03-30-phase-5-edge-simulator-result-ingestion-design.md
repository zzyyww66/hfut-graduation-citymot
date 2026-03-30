# Phase 5 Edge Simulator and Structured Result Ingestion Design

Date: 2026-03-30
Status: Draft approved in conversation, written for review before implementation planning

## 1. Purpose

This document defines the Phase 5 design for the City MOT system described in [docs/superpowers/specs/2026-03-27-city-mot-system-design.md](/home/zyw/v2/boxmot_demo2/docs/superpowers/specs/2026-03-27-city-mot-system-design.md).

Phase 5 is the point where the platform stops being only a device-and-recording shell and starts behaving like a real multi-channel analysis system. The goal is not to build the full realtime dashboard yet. The goal is to establish a reliable structured-result pipeline:

- a 16-channel replay node for the user-provided video set
- a formal result package contract
- a central ingest API with idempotent writes
- timestamp alignment between structured results and the Phase 4 recording timeline
- minimal query and verification surfaces that later phases can consume directly

This phase intentionally uses pre-generated tracking results as the primary path. The platform must not depend on live GPU tracking during demos or defense sessions. The design therefore separates result production from result ingestion and replay.

## 2. Confirmed Scope Decisions

The following decisions were explicitly confirmed during brainstorming and are normative for this design:

- The Phase 5 demo target is the user-provided 16-channel video set, not the earlier Duke 8-channel draft target.
- Phase 5 uses pre-generated structured result files as the primary data source for replay.
- The system should remain compatible with a future online-tracking publisher, but that is not the Phase 5 required delivery path.
- `events` must be present in the replay and ingest protocol as an optional field, but Phase 5 does not require real event generation or event persistence logic beyond empty-or-pass-through support.
- The 16 channels share one logical global start time for alignment purposes.
- Phase 5 must use the cumulative implementation in `.worktrees/phase-4-recording-index` as the practical baseline for prior phases.
- Phase 5 must not simplify into frontend-direct file reads. All structured results must cross a platform ingestion boundary.

## 3. Source Baseline and Phase Dependencies

Phase 5 depends on Phase 1-4 work that already exists in `.worktrees/phase-4-recording-index`:

- Phase 1 system shell:
  - `apps/api`
  - `apps/web`
  - shared settings, FastAPI app boot, frontend route shell
- Phase 2 RBAC and auth:
  - token login
  - permission enforcement
  - role-aware shell section visibility
- Phase 3 device and ingestion lifecycle:
  - `EdgeNode`, `Camera`, and `StreamSession`
  - `simulated_edge` source type
  - runtime session manager and session lifecycle
  - `/api/v1/devices/*` management and session control APIs
- Phase 4 recording index:
  - `recording_segments`
  - recorder runtime integration
  - time-range recording queries
  - recording health state surfaced in backend and frontend

Phase 5 must reuse those boundaries rather than replace them.

Practical implementation assumption:

- The Phase 5 implementation should be branched from `.worktrees/phase-4-recording-index`, or an equivalent branch that already contains the full Phase 1-4 cumulative code.

## 4. Phase 5 Goal and Non-Goals

### 4.1 Goal

Make the user-provided 16-channel replay behave like real edge-node output by introducing a formal replay-package contract, a replay runtime, a structured-result ingest path, and a time-aligned persistence/query model that later phases can build on directly.

### 4.2 Required Outcomes

- 16 simulated channels can replay pre-generated structured tracking output in realtime.
- The center platform accepts structured result uploads through authenticated APIs.
- Result timestamps are aligned to the shared global replay clock and checked against recorded segment coverage.
- Writes are idempotent across replay retries and duplicate batch delivery.
- Minimal result query APIs exist for later realtime and playback surfaces.
- A minimal operator-facing verification surface exists so the ingest pipeline can be validated before Phase 6 begins.

### 4.3 Non-Goals

Phase 5 does **not** implement:

- the full Phase 6 multi-camera realtime dashboard
- the full Phase 7 playback and synchronized replay UI
- Phase 8 re-analysis jobs or selectable result-version switching
- Phase 9 rule-driven event generation or statistics pages
- a platform-managed offline tracking generation pipeline
- direct frontend reads from local result files

## 5. Recommended Architecture

Phase 5 introduces a structured-result channel that runs in parallel with the existing recording channel from Phase 4.

For an active camera stream session, the system should conceptually support two coordinated outputs:

1. recording output
   - already provided by Phase 4
   - writes recording segments and segment metadata

2. structured-result output
   - added in Phase 5
   - replays pre-generated detections, tracks, track points, and optional events
   - pushes those results to the center platform through an authenticated ingest API

This means a Phase 5 `StreamSession` remains the runtime anchor for both channels. The result channel must not invent an unrelated lifecycle model.

## 6. Core Components

Phase 5 should add four main capability units.

### 6.1 Replay Package Contract

Purpose:

- define how the user-provided 16-channel dataset is described on disk
- define how each channel maps to a platform camera
- define how replay timestamps are derived
- give the replay runtime a stable input format

Recommended package layout:

- one dataset manifest file
- one result file per channel
- one video file reference per channel

Each manifest channel entry must include:

- `camera_slug`
- `video_relpath`
- `result_relpath`
- `offset_ms`
- either explicit `timestamps` support in the result file or replay metadata that includes `fps`

Each result record must support at least:

- `frame_index`
- `frame_timestamp_ms` or an equivalent time basis
- `detections`
- `tracks`
- `track_points`
- `events` optional

The replay package is a read-only input artifact. Phase 5 consumes it but does not generate it.

### 6.2 Edge Replay Runtime

Purpose:

- read the dataset manifest and channel result files
- drive 16 channel result replay against a shared logical clock
- publish structured results to the center platform as if they came from an edge node

Design notes:

- keep the existing `StreamSession` lifecycle from Phase 3
- do not overload the Phase 4 frame-source adapters with result-publishing concerns
- instead, introduce a result replay worker or publisher component that runs alongside the existing recording runtime
- each active camera channel keeps its own replay state, but all channels share one dataset clock

This architecture keeps the existing frame/recording path intact while adding a structured-result path with clean boundaries.

### 6.3 Result Ingestion Service

Purpose:

- authenticate structured result uploads
- validate camera, stream session, and payload shape
- align timestamps to the platform timeline
- write data transactionally and idempotently

The ingest service should accept batch uploads rather than one HTTP request per frame. A batch-oriented contract is simpler to retry and easier to diagnose.

### 6.4 Result Query Surface

Purpose:

- expose latest result state for a camera
- expose time-range result coverage and overlay data
- support Phase 5 verification surfaces
- provide the shared read contract for Phase 6 realtime views and Phase 7 replay overlays

Phase 6 and Phase 7 should consume this read layer rather than query raw tables ad hoc.

## 7. Data Model Direction

Phase 5 should persist structured results in a way that remains useful for later phases. The design should avoid both extremes:

- not only raw opaque JSON blobs
- not an over-built analytics schema that drags in Phase 8-9 complexity early

Recommended persisted objects:

### 7.1 Result Stream or Result Version Anchor

Purpose:

- give Phase 5 a canonical realtime result namespace
- leave room for Phase 8 to add alternate result versions cleanly

Phase 5 may persist only one logical mode such as `realtime`, but the model should leave a later extension point rather than hard-coding “only one result universe exists forever”.

### 7.2 Ingest Batch

Purpose:

- record each uploaded batch for idempotency, diagnostics, and retry handling

Recommended fields:

- camera identity
- stream session identity
- batch sequence number
- payload checksum
- batch time window
- processing status
- warning counters

### 7.3 Frame Result

Purpose:

- represent a single aligned result timestamp for a camera and stream session
- anchor overlay queries and per-frame detail

Recommended fields:

- camera id
- stream session id
- result stream or version id
- source frame index
- source relative timestamp
- absolute aligned timestamp
- alignment status
- raw detection payload if detections are not yet fully normalized

### 7.4 Track Observation

Purpose:

- persist per-frame track instances used for overlay, search, and later detail pages

Recommended fields:

- frame result id
- track id
- bounding box
- score
- class id
- confidence-like or tracker metadata fields as needed

### 7.5 Track Point

Purpose:

- persist a lightweight time-series path for drawing trajectories and supporting later search/detail views

Recommended fields:

- camera id
- stream session id
- track id
- absolute timestamp
- anchor point coordinates

### 7.6 Event Compatibility Support

Purpose:

- preserve protocol compatibility for later event generation phases

Phase 5 does not need a complete event model. It is sufficient to:

- allow optional event arrays in the ingest payload
- store them as raw pass-through payloads or a narrow compatibility table if that helps later migration
- avoid making event presence mandatory for acceptance

## 8. Time Alignment Rules

Phase 5 must align structured results to the same time domain used by Phase 4 recording segments.

### 8.1 Global Replay Clock

- the dataset manifest defines `dataset_start_at`
- each channel defines `offset_ms`
- each result record provides `frame_timestamp_ms`, or falls back to `frame_index / fps` only if explicit timestamps are unavailable

Aligned platform timestamp:

`absolute_timestamp = dataset_start_at + channel_offset_ms + frame_timestamp_ms`

### 8.2 Recording Alignment

For each persisted result timestamp, the ingest service must check whether the timestamp falls within at least one `recording_segment` range for the same camera and stream session.

If a matching segment exists:

- mark the result as aligned

If a matching segment does not exist:

- do not reject the entire batch by default
- persist the result with an alignment warning
- expose warning counts in verification APIs

This allows Phase 5 to tolerate minor runtime skew while still surfacing timeline integrity issues.

## 9. Idempotency Rules

Phase 5 must support replay retries, restarts, and duplicate delivery without duplicating persisted results.

### 9.1 Batch-Level Idempotency

Recommended uniqueness basis:

- `camera_id`
- `stream_session_id`
- `batch_sequence`
- `payload_checksum`

Behavior:

- same sequence and same checksum: treat as duplicate success
- same sequence and different checksum: reject as a conflict

### 9.2 Record-Level Idempotency

Recommended uniqueness basis:

- frame result: `camera_id + stream_session_id + absolute_timestamp + source_frame_index`
- track observation: `frame_result_id + track_id`
- track point: `camera_id + stream_session_id + track_id + absolute_timestamp`

Behavior:

- replays that resend already-persisted frames should not create duplicates
- partially retried batches should upsert or safely no-op at record level
- the ingest service should use transactional writes so a half-applied batch cannot survive a failure

## 10. Error Handling Rules

Phase 5 must make failure modes explicit.

### 10.1 Replay Package Errors

Examples:

- missing manifest fields
- unknown camera slug
- invalid result file shape
- malformed JSON or broken JSONL

Required behavior:

- fail the affected channel clearly
- do not bring down unrelated channels
- expose channel-level error state in verification surfaces

### 10.2 Auth and Target Errors

Examples:

- invalid or missing ingest credentials
- unknown camera
- unknown stream session

Required behavior:

- reject the batch
- return clear API error detail
- keep error semantics suitable for operator debugging

### 10.3 Timeline and Idempotency Conflicts

Examples:

- duplicated sequence with different checksum
- invalid timestamp ordering
- impossible stream-session binding

Required behavior:

- reject conflicting writes
- mark the replay channel degraded
- do not silently overwrite previously accepted data

### 10.4 Alignment Warnings

Examples:

- result timestamps have no covering recording segment

Required behavior:

- accept the batch unless a stricter validation mode is explicitly enabled later
- persist alignment warnings
- expose warning counters to operators and future playback logic

### 10.5 Partial Persistence Failures

Required behavior:

- use transactional writes
- rollback the whole batch on failure
- rely on idempotent retry rather than half-success recovery

## 11. Minimal User-Facing Verification Surface

Phase 5 is not responsible for the full Phase 6 realtime dashboard, but it does need a minimal UI or equivalent protected verification surface.

That surface should let an authorized user inspect:

- current replay dataset identity
- per-camera replay state
- last successful ingest timestamp
- duplicate or warning counters
- alignment warning presence
- recent result coverage for a selected camera

This verification surface may live in:

- the existing `/devices` page, or
- a lightweight `/realtime` verification enhancement

It must remain explicitly a Phase 5 verification surface, not a disguised Phase 6 dashboard.

## 12. API Direction

Phase 5 should add two API families.

### 12.1 Ingest APIs

Responsibilities:

- accept authenticated structured result batches
- validate manifest-derived channel identity against the platform camera/session state
- write batches idempotently

Recommended traits:

- batch-oriented
- permission-guarded
- explicit duplicate/conflict semantics
- operator-readable warning and error responses

### 12.2 Query APIs

Responsibilities:

- latest result status for a camera
- recent result coverage
- time-range overlay query for a camera and result stream
- optional warning/status summaries for verification UIs

These read APIs are the intended bridge into Phase 6 and Phase 7.

## 13. Testing Strategy

Phase 5 should be validated in four layers.

### 13.1 Protocol and Package Tests

- manifest validation
- channel mapping
- timestamp derivation
- malformed file handling
- duplicate batch conflict behavior

### 13.2 Ingest Service Tests

- auth guard enforcement
- batch idempotency
- frame, track, and track-point persistence
- transactional rollback on failure
- alignment warning generation against `recording_segments`

### 13.3 Replay Runtime Tests

- single-channel replay
- multi-channel replay
- shared dataset clock alignment
- channel-isolated failure handling
- replay restart and safe duplicate resend behavior

### 13.4 Minimal Frontend Verification Tests

- permission-gated verification surface rendering
- ingest status display
- alignment warning display
- recent result coverage query behavior

## 14. Acceptance Criteria

Phase 5 is complete only when all of the following are true:

- a 16-channel replay dataset can be registered or configured against existing platform cameras
- replay can push structured results for all mapped channels in realtime using the shared logical start time
- the center platform ingests `detections`, `tracks`, and `track_points` through authenticated APIs
- `events` may be absent without causing ingest failure
- the platform records duplicate batches idempotently and rejects checksum conflicts explicitly
- persisted results carry aligned absolute timestamps and alignment status against Phase 4 recording coverage
- a minimal protected verification surface exposes replay and ingest state
- Phase 6 and Phase 7 can consume Phase 5 query contracts without redefining the result pipeline

## 15. Phase-to-Phase Handoff Contract

Phase 6 must assume:

- a realtime structured-result query surface already exists
- overlay data should come from Phase 5 result queries, not direct file access or raw table assembly

Phase 7 must assume:

- replay overlays depend on joining Phase 4 recording segments with Phase 5 aligned result timestamps
- synchronized history uses the Phase 5 global-time semantics rather than inventing a second clock model

Phase 8 must assume:

- Phase 5 introduced the right persistence anchors for later result-version expansion
- re-analysis should write through the same ingest and query boundaries where practical

Phase 9 must assume:

- Phase 5 left an event payload position in the protocol
- event generation should extend the structured-result pipeline rather than bypass it

## 16. Explicit Guardrails

The following shortcuts are not allowed:

- reading result files directly from the frontend
- bypassing RBAC with demo-only ingest endpoints
- creating a separate replay-only timeline model that ignores Phase 4 recording segments
- writing only opaque JSON blobs with no stable query surface for later phases
- claiming Phase 6 dashboard delivery as part of Phase 5 completion

## 17. Recommended Implementation Starting Point

To keep the implementation grounded in the actual completed work:

- use `.worktrees/phase-4-recording-index` as the baseline branch/worktree for Phase 5 development
- carry forward the cumulative Phase 1-4 docs and tests from that tree
- write the Phase 5 plan against that cumulative baseline rather than the current top-level workspace state if they differ
