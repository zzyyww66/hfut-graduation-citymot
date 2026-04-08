# Phase 8 Realtime Architecture Recovery and Demo Dataset Stabilization Design

Date: 2026-04-06
Status: Implemented and verified in the Phase 8 worktree on 2026-04-07

## 1. Purpose

This document defines the recovery design for the current Phase 8 worktree after architecture review uncovered three coupled failure classes:

- the frontend still lands on placeholder surfaces even though the project has moved well beyond Phase 2
- the realtime dashboard does not truly support 14 simultaneous demo channels and still degrades or destabilizes channels through ticket churn, recorder-backed secondaries, standby behavior, and black-screen resets
- the automatic analysis bootstrap path is routed through history-only media assumptions and therefore fails for live sessions

The goal of this design is not to introduce a new feature phase. The goal is to return the current product to a healthy, truthful, demo-safe state while preserving the existing 14-camera precomputed demo dataset and the Phase 8 history capabilities.

## 2. Verified Current Facts

### 2.1 The active 14-camera demo reuse path is manifest plus per-camera JSONL

The current reusable detection and tracking package for the 14 demo cameras is:

- dataset manifest:
  - `runtime/demo/results/manifest.json`
- per-camera structured results:
  - one JSONL file per camera under `runtime/demo/results/results/`, for example `demo-01.jsonl` and `demo-14.jsonl`
- paired demo videos:
  - one MP4 file per camera under `runtime/demo/results/videos/`, for example `demo-01.mp4` and `demo-14.mp4`

This package is the active replay dataset used by the Phase 5 structured result replay runtime. It is much smaller in operational complexity than detector cache trees such as `dets/` and `embs/`, and it is the correct place to preserve demo reuse for the web product. It is not tiny on disk in the current worktree, however: `runtime/demo/results/` is currently about `546 MB`.

The manifest currently describes:

- dataset slug: `phase8-demo14-boxmot-baseline`
- one channel entry per `demo-01` through `demo-14`
- `video_relpath`, `result_relpath`, `offset_ms`, and `fps`
- source metadata that points back to the BoxMOT baseline used to generate the results

### 2.2 The fixed demo-cache package is a separate mechanism and is currently absent

Phase 8 also contains a second reuse mechanism: fixed per-camera demo cache packages under:

- `runtime/demo/cache/<camera-slug>/manifest.json`

The code path exists, but the current runtime tree does not contain these packages, and `CITYMOT_DEMO_CACHE_ENABLED` is currently false. That means the active 14-camera demo behavior is presently coming from `runtime/demo/results/manifest.json` plus JSONL replay, not from the fixed demo-cache package.

### 2.3 Video encoding is heterogeneous and should be treated as a stability risk

The 14 demo MP4 files are not normalized:

- `demo-01` through `demo-10`: `mpeg4`, `Simple Profile`
- `demo-11` through `demo-14`: `h264`, `High`
- resolutions vary from `640x300` to `1932x1080`
- frame rates vary between `20`, `24`, `25`, and `30`

This encoding mix is not the primary cause of the current black-screen behavior, because the dominant issue is architectural load shedding and hidden standby behavior. However, the encoding mix does increase ffmpeg/HLS variability and should be normalized for deterministic demos.

## 3. Problem Statement

The current system conflates runtime state ownership, analysis ownership, result-version activation, media publication, dashboard projection, and transport ticket lifecycle.

The most severe examples are:

- `StreamSession` owns both capture lifecycle and analysis/result binding
- realtime publication policy now exists, but projection truth is still incomplete and some frontend paths can temporarily diverge from backend-confirmed primary-media truth
- realtime dashboard reads still mutate backend state and rotate access tickets, so polling the read model can destabilize playback
- auto-startup analysis depends on the history media provider, which only makes sense for finalized recording segments
- results ingestion still performs session rebinding and realtime notifier work
- frontend route defaults still allow users to land on placeholder sections
- frontend route components are carrying both server-state orchestration and view-state orchestration in single oversized files

This makes the product hard to reason about and also makes the demo behavior misleading:

- the UI claims “fifteen live secondaries” while the code only keeps a tiny live subset active
- the project appears to support startup-time analysis while the startup path fails through a history-only dependency
- the project appears to have reusable fixed demo cache while the actual working demo path is the replay manifest plus JSONL package

## 4. Recovery Goals

### 4.1 Required Outcomes

- The 14-camera demo must keep reusing the existing `manifest.json` plus per-camera JSONL result package rather than recomputing detection and tracking.
- The system must expose which reuse source is active for each camera: replay dataset reuse, fixed demo cache, live realtime ingest, or no result source.
- The existing explicit realtime publication policy must remain visible, authoritative, and truthful. A demo mode that claims 14-way live previews must actually materialize all 14 preview publications.
- Automatic startup analysis must stop depending on history-only finalized segments.
- `StreamSession` must return to being a capture-runtime record, not a dumping ground for analysis lifecycle and overlay binding.
- Realtime and history projections must become read-only consumers of domain state.
- The default authenticated route must stop landing on placeholder content when functional surfaces exist.
- The demo dataset must gain a first-class validation and normalization workflow.
- The platform contract must explicitly reconcile the current 14-camera replay dataset with older 16-channel conventions that still exist in docs and tests.

### 4.2 Non-Goals

This recovery design does not include:

- a complete rewrite of the current product
- replacing the existing Phase 5 structured result replay contract
- changing the BoxMOT baseline or retraining the tracker
- content-hash-based reuse of arbitrary user videos
- multi-machine distributed scaling

## 5. Core Design Decisions

### 5.1 Separate state owners by lifecycle, not by page

Recommended backend state owners:

1. `CaptureSession`
   - owner: device runtime
   - fields: source, status, health, reconnect, last heartbeat, stopped time

2. `RecordingTimeline`
   - owner: recording index
   - fields: segments, gap semantics, latest finalized and partial coverage

3. `AnalysisJob`
   - owner: analysis orchestrator
   - fields: queued, processing, succeeded, failed, retry, failure stage and reason

4. `AnalysisBinding`
   - owner: analysis orchestrator
   - fields: which result version is currently bound to which live session or history workspace selection, origin, binding health

5. `ResultCatalog`
   - owner: results domain
   - fields: result versions, frame results, track observations, track points, ingest metadata

6. `MediaPublication`
   - owner: shared media kernel
   - fields: camera, profile, source kind, publication status, latest segment end, degradation reason

7. `OperatorViewState`
   - owner: realtime operator preference domain
   - fields: focus, manual lock, return camera, auto-follow mode, viewport load policy

8. `DashboardProjection` and `HistoryWorkspaceProjection`
   - owner: read-model layer
   - responsibility: join data from the domains above without writing back into them

### 5.2 Treat replay-manifest reuse as a first-class product mode

The current working 14-camera demo does not need `dets/` or `embs/`. It already has the reusable product-ready form:

- `manifest.json`
- one per-camera `jsonl`
- one per-camera demo video

This should be formalized as `replay_dataset_reuse`, not treated as an incidental dev artifact.

Required behavior:

- when a camera slug is present in the active replay dataset manifest and its JSONL is valid, the runtime may mark the session as `replay_reuse_ready`
- realtime and devices views should expose that the active overlay source is replay reuse
- startup should not create an `auto_startup` analysis job for a camera whose active operator mode is already satisfied by replay reuse

### 5.3 Keep fixed demo cache as an optional secondary optimization

The per-camera fixed demo-cache package under `runtime/demo/cache/<camera-slug>/` remains useful, but only as a secondary optimization.

Its role should be:

- preserve an already materialized canonical result version when the replay package is intentionally disabled
- provide a future bridge to startup-time analysis reuse outside the replay-dataset path

It should not be the only explanation for demo reuse because it is not the mechanism currently driving the 14-camera demo.

### 5.4 Harden the existing explicit publication policy

The codebase already has explicit publication policy values and dashboard exposure. The recovery work should harden that capability so backend publication truth remains authoritative across all media and focus paths, for example:

- `full_grid`
  - materialize primary and all visible secondaries
  - intended for fixed demo presentations

- `bounded_grid`
  - materialize primary plus the first N secondaries
  - intended for constrained single-machine use

- `focus_only`
  - materialize only the focused channel
  - intended for minimum-resource fallback

The dashboard must expose which policy is active. The UI must not imply 14-way live if policy is `bounded_grid` or `focus_only`. Primary-stage promotion must also remain gated by backend-confirmed media truth rather than fallback tile assumptions.

### 5.5 Auto-startup analysis must use live-session media, not history-only media

`auto_startup` is a live-session concern. Its media provider must therefore be resolved from live-session media sources or a shared media kernel that can supply session-tied materialization.

Required behavior:

- `auto_startup` may use replay reuse immediately when available
- if no replay reuse is available, it may create a live-session analysis job
- live-session analysis must not require finalized historical segments
- manual `/history` re-analysis remains on the history media path

This cleanly separates two use cases that are currently mixed together:

- startup-time monitoring readiness
- offline historical re-analysis

### 5.6 Results domain stops rebinding sessions

The results domain should ingest immutable facts only:

- version rows
- ingest batches
- frame results
- track observations
- track points

It should not decide which version is currently bound to a live session, and it should not be responsible for realtime dashboard refresh orchestration.

That binding belongs to the analysis orchestrator, and projection refresh belongs to read-model projection infrastructure.

### 5.7 Frontend state is split into server-state and view-state

Recommended frontend partitions:

- `auth/shell`
- `devices/server-state`
- `devices/view-state`
- `realtime/server-state`
- `realtime/view-state`
- `history/route-state`
- `history/server-state`

Required frontend changes:

- stop using placeholder pages as the default authenticated landing path
- stop keeping route state and workspace state as separate competing truth sources
- stop combining websocket transport, overlay polling, viewport gating, and rendering in a single route file

### 5.8 Add demo dataset validation and optional normalization

The demo dataset needs a supported preparation contract:

1. validate manifest integrity
2. validate per-camera JSONL coverage
3. validate video codec, width, height, fps, and duration
4. optionally produce a normalized H.264 dataset package for deterministic demo delivery

Normalization target:

- codec: H.264
- pixel format: `yuv420p`
- width: 1280
- height: 720
- fps: 25
- audio: none or muted passthrough not required for the current UI

The normalized package should generate a new manifest rather than mutating the original package in place.

## 6. Target Architecture

### 6.1 Domain Flow

1. camera session starts
2. device runtime creates or resumes `CaptureSession`
3. replay dataset resolver checks whether `camera_slug` exists in the active replay dataset manifest
4. if replay reuse exists, the orchestrator writes an `AnalysisBinding` for that source and no startup job is created
5. otherwise, the orchestrator creates a live-session `auto_startup` analysis job
6. results ingestion persists immutable result facts into `ResultCatalog`
7. analysis orchestrator activates the appropriate `AnalysisBinding`
8. media kernel publishes `MediaPublication` records according to the configured publication policy
9. realtime and history projections read the above state and push revisioned updates to the frontend

### 6.2 Projection Rules

Realtime projection must expose:

- camera runtime status
- active analysis binding source
- publication status per profile
- last result freshness
- overlay availability
- explicit degradation reasons
- active publication policy

History projection must expose:

- active monitoring result version
- manually selected alternate version
- whether the active monitoring version comes from replay reuse, fixed demo cache, or live analysis

## 7. Migration Strategy

### 7.1 Phase A: Truth and diagnostics first

Before changing behavior, add health surfaces that expose:

- active replay dataset manifest status
- per-camera JSONL availability and parse status
- per-camera video probe metadata
- active publication policy
- active analysis binding source

This prevents future debugging from relying on screenshots and database inspection alone.

### 7.2 Phase B: Move ownership out of `StreamSession`

Introduce `AnalysisBinding` and migrate readers and writers in this order:

1. create new binding persistence
2. backfill existing active `StreamSession` analysis fields into binding rows
3. dual-write from orchestrator while keeping old fields readable
4. move realtime, history, devices, and API schemas to the new binding source through compatibility readers
5. remove legacy rebinding writes from results ingestion
6. delete legacy analysis-binding fields from `StreamSession`

### 7.3 Phase C: Recover startup analysis semantics

Split startup behavior:

- demo replay reuse path for the current 14-camera package
- fixed demo-cache reuse path when explicitly enabled and present
- live-session analysis path for non-demo or cache-miss sessions

### 7.4 Phase D: Recover publication truthfulness

Keep publication policy explicit, propagate it through all projections, align UI labels with the actual publication mode, and remove remaining frontend fallback paths that can display primary media before backend confirmation.

## 8. Testing Strategy

Required verification categories:

1. replay manifest health
   - valid manifest
   - missing JSONL
   - malformed JSONL
   - missing or unsupported video

2. startup bootstrap correctness
   - replay reuse hit
   - fixed demo-cache hit
   - live auto-startup path
   - no history-provider dependency for startup

3. publication policy correctness
   - `full_grid` materializes all demo channels
   - `bounded_grid` materializes only the configured subset but reports policy truthfully
   - `focus_only` materializes only primary

4. projection correctness
   - dashboard snapshot revision increments
   - delta messages are not silently dropped without counters
   - history workspace resolves active monitoring version from `AnalysisBinding`

5. frontend truthfulness
   - default login route lands on a functional page
   - standby channels are labeled as standby, not rendered as broken live channels
   - demo dataset source is visible in operator diagnostics

## 9. Acceptance Criteria

- A healthy 14-camera demo can be started without regenerating detections or tracks.
- The product clearly identifies that the overlay source is replay reuse when driven by `runtime/demo/results/manifest.json`.
- If `full_grid` mode is selected for the demo, all 14 camera publications are actually materialized and playable.
- If a constrained publication mode is selected, the UI labels and expectations match that reduced mode.
- No startup analysis path fails because it attempted to resolve history-only finalized segments for a live session.
- Realtime and history read paths no longer depend on `StreamSession` as the single owner of capture plus analysis plus binding state.
- The demo dataset can be validated and optionally normalized with a supported script rather than ad hoc shell usage.

## 10. Implementation Record

Phase 8 recovery is now implemented in the `phase-8-historical-reanalysis-versioning` worktree.

- Results ingestion persists immutable result facts and no longer owns session rebinding.
- Active monitoring ownership is resolved through `AnalysisBinding`, and replay runtime keeps `analysis_origin == "replay_dataset"` during dataset-backed reuse.
- Realtime projections expose revision and dropped-message counters, authenticated routing skips placeholder overview, and `/history` now treats the route as the canonical selection source.
- The active operator/demo contract is the 14-camera replay package `runtime/demo/results/manifest.json`; active README text and active tests no longer claim a 16-channel demo contract.
- Demo dataset validation and normalization tooling is implemented through `scripts/demo/validate_replay_dataset.py` and `scripts/demo/normalize_replay_dataset.py`.

Verification completed on 2026-04-07:

- Backend:
  `uv run pytest tests/system/test_results_dataset_health.py tests/system/test_demo_dataset_tools.py tests/system/test_analysis_binding.py tests/system/test_startup_orchestrator.py tests/system/test_history_api.py tests/system/test_results_service.py tests/system/test_result_replay_runtime.py tests/system/test_realtime_projection_revision.py tests/system/test_realtime_publication_policy.py tests/system/test_realtime_ws_api.py tests/system/test_result_models.py tests/system/test_results_api.py tests/system/test_realtime_api.py tests/system/test_stream_sessions.py tests/system/test_runtime_files.py -q`
  Result: `256 passed`
- Frontend:
  `npm --prefix apps/web test -- --run`
  Result: `143 passed`
- Runtime smoke:
  `uv run python -m apps.api.main`
  Result: exit `0`
- Dataset validator:
  `uv run python -m scripts.demo.validate_replay_dataset --manifest runtime/demo/results/manifest.json`
  Result: exit `1` with mixed codec, resolution, and fps warnings, which is expected until the normalized package is generated.
