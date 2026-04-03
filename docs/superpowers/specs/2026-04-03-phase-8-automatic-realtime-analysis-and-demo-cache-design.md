# Phase 8 Automatic Realtime Analysis and Demo Cache Design

Date: 2026-04-03
Status: Draft approved in conversation, written for review before implementation planning

## 1. Purpose

This document defines a Phase 8 extension for the cumulative City MOT system in the current Phase 8 worktree.

The existing platform already has:

- simulated-edge and file-backed camera sessions
- Phase 5 structured result ingestion and overlay queries
- Phase 6 realtime dashboard playback and overlay rendering
- Phase 7 historical replay
- Phase 8 offline re-analysis jobs and result-version switching

What it does not yet provide is the product behavior expected from a realtime pedestrian tracking platform:

- when a new camera session starts, the platform should automatically enter the detection and tracking flow
- when cached results already exist for a stable demo camera, the platform should reuse them instead of recomputing
- when no cached results exist yet, the platform should show truthful "analyzing" state first and then begin rendering overlay boxes as soon as results become available

The goal is to preserve the existing media and result architecture while making `/devices` startup behave like a real monitoring platform and still support deterministic demonstration of the fixed 14-video dataset.

## 2. Confirmed Scope Decisions

The following decisions were explicitly confirmed during brainstorming and are normative for this design:

- The platform must present a real capability: new video or RTSP sources should automatically start analysis rather than requiring manual history-only re-analysis.
- The first open of a new stream may show an explicit "analyzing" state for a short time before overlay boxes appear.
- The trigger point for automatic analysis is `/devices` session start, not first `/realtime` page entry.
- The demonstration optimization is limited to the fixed 14 demo cameras.
- Demo reuse should match by fixed camera identity such as `demo-01` through `demo-14`, not by file hash, path similarity, or video content matching.
- Demo reuse exists only to stabilize repeated demonstrations; it must not become the only supported platform behavior.
- The frontend must not run BoxMOT directly. BoxMOT remains a backend worker responsibility.
- The player continues to consume media, overlay read models, and job/status state; it must not read raw result files directly.

## 3. Goal and Non-Goals

### 3.1 Goal

Deliver startup-time automatic analysis for realtime monitoring while preserving an internal cache-first optimization for the fixed 14-camera demo set.

### 3.2 Required Outcomes

- Starting a camera session from `/devices` automatically triggers analysis bootstrap.
- If a fixed demo camera has reusable cached results, the active session begins with overlay available immediately.
- If no reusable results exist, the session enters an explicit `analyzing` state and a background analysis job starts automatically.
- Once the job produces results, `/realtime` begins rendering boxes without requiring a manual refresh or manual history workflow.
- The system remains truthful when analysis fails: video may continue, but overlay state must show degraded or failed analysis rather than pretending boxes are available.
- `/history` keeps its result-version model, including manually triggered offline re-analysis, but can also expose the automatically selected current result version.

### 3.3 Non-Goals

This design does **not** implement:

- zero-latency first-frame overlay guarantees
- content-based cache matching
- a second competing admin workflow for demo mode
- frontend-direct reads from `runtime/demo/results`
- free-form detector, ReID, or tracker configuration from the UI
- replacing the existing Phase 8 history analysis workflow

## 4. Recommended Architecture

The recommended design adds an automatic analysis bootstrap layer at session startup while reusing the existing result-version and overlay contracts.

### 4.1 Core Flow

1. operator starts a camera session from `/devices`
2. session startup resolves media source as it does today
3. startup invokes a new analysis bootstrap decision step
4. bootstrap chooses one of three paths:
   - bind fixed demo cache immediately
   - reuse an already available active realtime result version
   - create a new automatic analysis job
5. `/realtime` and `/history` continue reading media plus overlay state through existing APIs
6. when a new automatic analysis job completes, the session's active result version updates and overlay appears

This keeps the player and dashboard read-only while moving all BoxMOT execution into backend orchestration.

### 4.2 Capability Units

The design adds or extends five backend units:

1. session-start analysis bootstrap
   - runs during `/devices` session start
   - decides reuse vs automatic analysis

2. demo cache resolver
   - maps `demo-01` through `demo-14` to fixed reusable result versions
   - only active when demo-cache settings are enabled

3. automatic analysis job orchestration
   - reuses the Phase 8 analysis job and worker model
   - introduces an auto-triggered job path in addition to manual history-triggered jobs

4. session result-version activation
   - exposes which result version is active for the running session
   - updates automatically when a new job completes successfully

5. frontend analysis-state projection
   - surfaces `ready_with_overlay`, `starting_analysis`, `video_only_degraded`, and `stopped` states to `/devices` and `/realtime`

## 5. Result-Version and Cache Strategy

### 5.1 Result-Version Semantics

The platform should continue exposing a current active result version rather than inventing a separate overlay channel for demo caches.

Recommended semantic model:

- `realtime`
  - the currently active monitoring result namespace
  - may come from live automatic analysis or fixed demo-cache reuse

- `offline_reanalysis`
  - history-triggered manual re-analysis output
  - stays selectable in `/history`

This preserves a clean product story:

- `/realtime` shows the active monitoring result
- `/history` can still compare alternate versions

The implementation may persist cache provenance internally, for example `cache_strategy=demo_fixed_camera`, but the primary UI does not need to expose that as a separate top-level mode.

### 5.2 Fixed Demo Cache Matching

The cache resolver matches only by camera identity:

- `demo-01` -> demo cache for `demo-01`
- `demo-02` -> demo cache for `demo-02`
- ...
- `demo-14` -> demo cache for `demo-14`

There is no file hash matching and no path-based heuristics.

This decision is intentionally narrow because the cache exists to stabilize the demonstration dataset rather than to become a generic media deduplication system.

### 5.3 Configuration Boundary

The fixed-camera demo cache must be runtime-configurable so the product can still be presented as a real system outside demonstration mode.

Recommended settings:

- `CITYMOT_DEMO_CACHE_ENABLED`
- `CITYMOT_DEMO_CACHE_CAMERA_IDS`

Behavior:

- when disabled, every camera follows the true automatic-analysis path
- when enabled, listed demo cameras attempt fixed cache reuse first
- when cache lookup misses, the system falls back to automatic analysis rather than failing silently

## 6. Session Startup Decision Model

When a stream session starts, the bootstrap logic should evaluate paths in this order:

1. fixed demo cache hit
   - only for configured demo cameras
   - bind active result version immediately
   - session state becomes overlay-ready as soon as media is available

2. reusable active realtime result hit
   - for non-demo cameras or demo cameras without fixed cache
   - allows reuse of already prepared current results when safe

3. automatic analysis job creation
   - creates one backend job for the active session
   - marks session analysis state as running

4. failure fallback
   - if bootstrap itself fails, media startup may continue
   - analysis state becomes degraded with an explicit reason

Idempotency rule:

- the platform must not create duplicate automatic analysis jobs for the same camera and active session while one is already queued or processing

## 7. Automatic Analysis Job Model

### 7.1 Job Source

The Phase 8 analysis worker already executes BoxMOT through backend orchestration.
The new behavior should extend this worker with an `auto_startup` origin rather than creating a second execution path.

Required distinction:

- manual `/history` re-analysis remains supported
- `/devices` auto-analysis becomes an additional producer of analysis jobs

### 7.2 Execution Behavior

The automatic job may follow the same broad pattern as current offline re-analysis:

- resolve media through backend media boundaries
- extract the frame sequence from materialized history media input
- run BoxMOT with the frozen baseline
- ingest structured results through the existing Phase 5 ingestion boundary
- activate the resulting realtime result version for the session

Recommended frozen baseline remains:

- detector: `yolov8m_pretrain_crowdhuman`
- reid: `osnet_x0_25_msmt17`
- tracker: `bytetrack`

### 7.3 Completion Contract

Successful automatic analysis must:

- publish results through the existing ingest boundary
- update active result-version selection for the session
- notify realtime consumers so overlay refreshes without manual reload

Failed automatic analysis must:

- record a failure stage and failure reason
- keep video playback available when media is healthy
- surface the failed analysis state to `/devices` and `/realtime`

## 8. Frontend State Model

### 8.1 `/devices`

`/devices` is the operational trigger point, so it must show what happened after session start.

Recommended states:

- `ready_with_overlay`
  - cached results or completed automatic analysis are available

- `starting_analysis`
  - video session started successfully
  - backend analysis job is running

- `video_only_degraded`
  - video is available but analysis failed or produced no usable overlay

- `stopped`
  - session not running

The exact labels can vary, but the UX must make clear that the system is either:

- ready with boxes
- analyzing
- or degraded

### 8.2 `/realtime`

The primary-stage behavior should be:

- cache hit: video and overlay appear immediately
- new analysis running: video appears first, overlay waits, and a visible "analyzing" message is shown
- analysis success: overlay appears without requiring navigation away and back
- analysis failure: video remains visible, overlay stays absent, and a truthful failure banner or status note is shown

The player must not infer analysis state from missing boxes alone. It should receive explicit analysis-state fields from backend read models.

### 8.3 `/history`

`/history` remains the version-aware analysis workspace.

Expected behavior:

- current active monitoring result version is visible as the default selected result version when relevant
- manual offline re-analysis remains available for comparison and deeper historical analysis
- the UI may show whether the currently selected version is the active monitoring version or a manual alternate version

## 9. Error Handling

The system must not silently blur these states together:

- no overlay because analysis is still running
- no overlay because analysis failed
- no overlay because no result version is active
- no overlay because the selected version has no coverage in the current window

Failure surfaces must preserve:

- failure stage
- user-visible reason
- enough worker detail for diagnosis in logs or job detail

If demo cache lookup is configured but missing:

- the platform must fall back to automatic analysis
- it must not pretend cache was bound successfully

## 10. Testing and Acceptance

### 10.1 Backend Acceptance

- starting a non-demo camera session automatically creates exactly one analysis job
- starting a demo camera session with fixed cache binds overlay-ready state without creating a duplicate job
- disabling demo cache forces demo cameras back onto automatic analysis
- completing an automatic analysis job activates overlay results for the running session
- failing an automatic analysis job leaves media usable and reports degraded analysis state

### 10.2 Frontend Acceptance

- `/devices` shows a distinct "analyzing" state after startup when no cache is available
- `/realtime` shows video first and overlay later when automatic analysis finishes
- `/realtime` shows immediate overlay for demo cache hits
- `/realtime` shows explicit degraded analysis messaging when a job fails
- `/history` still supports manual offline re-analysis and version switching after these changes

### 10.3 Demonstration Acceptance

For the fixed 14-video demo set:

- `demo-01` through `demo-14` reuse fixed cached results when demo cache is enabled
- repeated demonstrations do not require recomputing those 14 videos
- the platform can still truthfully explain that a new RTSP or non-cached source will automatically enter the same analysis flow and may show a brief analyzing period before overlay appears

## 11. Summary

The recommended design is:

- automatic analysis bootstrap on `/devices` startup
- fixed-camera demo cache as an internal optimization layer
- overlay readiness and analysis state surfaced explicitly to `/devices` and `/realtime`
- Phase 8 history analysis kept intact as the version-aware comparison surface

This gives the platform the right external behavior for both teaching and demonstration:

- it behaves like a real realtime pedestrian detection and tracking system for new sources
- it remains stable and fast for repeated demonstrations of the 14 fixed videos
