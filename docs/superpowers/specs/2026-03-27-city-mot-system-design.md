# City MOT System Design

Date: 2026-03-27
Status: Draft approved in conversation, written for review before implementation planning

## 1. Purpose

This document defines the system design for a graduation-project-grade urban multi-object tracking platform built on the current BoxMOT-based repository. The current repository already contains the improved ByteTrack algorithm and supporting evaluation utilities. The next stage is not another tracker experiment. It is a complete system around that tracker:

- edge-side video ingestion and analysis
- center-side web platform
- recording and playback
- history re-analysis
- events and statistics
- an algorithm lab page that explains the improved ByteTrack mechanism in a defensible way during thesis defense

This design is intentionally more detailed than a high-level proposal. It is meant to prevent later implementation from collapsing into a rough demo.

## 2. Confirmed Scope Decisions

The following decisions were explicitly confirmed during brainstorming and are normative for this spec:

- The eventual system should target architecture that can scale to roughly 16-24 concurrent camera channels, and the final implementation target will use a user-provided 16-channel video set for the demo deployment.
- Physical deployment for v1 is single-machine, but logical boundaries must allow later split into edge nodes and center services.
- The center platform is pure web.
- RBAC is required. v1 is not a single-user shortcut.
- v1 must support both:
  - simulated edge nodes using local video and replayed structured results
  - real RTSP or equivalent live stream ingestion
- All camera streams must be recordable and searchable by time range.
- Historical analysis must support both:
  - replay of already-produced results
  - re-running analysis for selected recorded time ranges
- v1 does not implement cross-camera global identity association.
- Historical analysis priorities are:
  - playback with tracks overlaid
  - track-centric search
  - event analysis
  - traffic/statistical summaries
- The algorithm lab page is a research/presentation page first, not a generic operations page.
- The expected implementation window is about 1-2 months, so the roadmap must separate core delivery from later enhancements.

## 3. Current Repository Baseline

The current repository already provides substantial algorithm-side assets that the system design must reuse rather than replace:

- Improved ByteTrack implementation in `boxmot/trackers/bytetrack/bytetrack.py`
- Spatial prior field implementation in `boxmot/trackers/bytetrack/spatial_prior.py`
- Existing analysis utility for spatial prior visualization in `boxmot/utils/analysis/bytetrack_spatial_prior_vis.py`
- Tracking and evaluation entry points in `boxmot/engine/cli.py` and `boxmot/engine/evaluator.py`
- Unit tests covering entry gating, adaptive zones, recent-lost ReID, zombie rescue, and spatial prior behavior in `tests/unit/test_trackers.py`
- The frozen system tracking baseline is `yolov8m_pretrain_crowdhuman` + `osnet_x0_25_msmt17` + `bytetrack` with `boxmot/configs/trackers/bytetrack_dual_tuned.yaml`.

The system must be designed around these facts:

- The improved tracker keeps the standard ByteTrack high-score and low-score association flow.
- Additional routing happens after the standard association stages.
- Entry routing is not a single static rule. It combines geometric entry logic, adaptive effective zone behavior, and spatial-prior-based region labeling.
- Spatial-prior maturity is staged. It starts as `learn_only` and only later becomes `entry_only`.
- Recent-lost recovery and zombie rescue must be represented as real runtime decisions, not rewritten in the UI as vague “smart recovery”.

## 4. Goals and Non-Goals

### 4.1 Goals

- Build a complete web-based urban MOT system around the improved ByteTrack core.
- Support realistic system boundaries between edge analysis and center platform while allowing single-machine demo deployment.
- Support both live monitoring and historical replay.
- Support history re-analysis with result versioning.
- Support event generation and traffic statistics.
- Produce a strong, explainable algorithm lab page aligned with the current tracker logic.
- Keep the design compatible with future deployment on real edge devices.

### 4.2 Non-Goals for v1

- No cross-camera global identity or MTMCT.
- No mandatory multi-machine distributed deployment in v1.
- No object storage dependency in v1; local file storage is acceptable if abstracted cleanly.
- No native desktop client.
- No online hyperparameter tuning or production A/B testing surface.

## 5. Recommended Technology Stack

The recommended stack is chosen to fit the current repository rather than introduce avoidable integration friction.

### 5.1 Backend

- FastAPI for HTTP APIs and WebSocket endpoints
- Python workers for edge simulation, ingestion, recording control, historical analysis, and algorithm lab data extraction

Reason:

- The tracker, evaluator, and existing utilities are already Python-based.
- Reusing current algorithm code is safer than wrapping Python tracking with another backend language.

### 5.2 Frontend

- React
- TypeScript

Reason:

- The system needs a rich client with monitoring grids, synchronized playback, timeline interaction, track search, and an algorithm explanation page.

### 5.3 Data Layer

- PostgreSQL for structured metadata
- Redis for queueing, realtime state, and short-lived cache
- Local file storage for recording segments, snapshots, exports, and algorithm lab assets

Reason:

- PostgreSQL fits relational objects like users, roles, cameras, segments, jobs, tracks, events, and result versions.
- Redis provides low-friction support for job orchestration and realtime updates.
- Local file storage keeps v1 complexity under control while preserving a clean later migration path to MinIO or S3.

## 6. Logical Architecture

The system is split into three logical capability domains.

### 6.1 Edge Analysis Domain

Responsibilities:

- ingest camera streams or replay local demo streams
- record streams into time segments
- run detection, tracking, and optional event extraction
- publish structured results to the center platform

Notes:

- v1 may deploy this domain on the same machine as the center platform.
- For defense/demo, the user-provided 16-channel video set can be wrapped as multiple simulated edge nodes.
- For real deployment, one edge node may handle multiple cameras. The design does not assume one physical device per camera.

### 6.2 Center Platform Domain

Responsibilities:

- RBAC and authentication
- device and stream management
- realtime multi-camera dashboard
- recording index and playback
- historical analysis job orchestration
- event and statistics query
- administrative configuration

### 6.3 Algorithm Lab Domain

Responsibilities:

- expose explainable tracker-internal states
- support frame-accurate playback of spatial partition evolution
- support case-oriented explanation of recovery and rescue decisions
- support baseline-vs-improved comparison for thesis presentation

This domain may be implemented inside center services for v1, but it must remain conceptually separate.

## 7. Runtime Data Flows

### 7.1 Realtime Monitoring Flow

`Source Adapter -> Stream Session -> Recorder -> Analyzer Worker -> Result Publisher -> Center Web Dashboard`

Detailed behavior:

1. Source adapter normalizes file replay, RTSP, and simulated edge sources.
2. Stream session manages lifecycle, reconnects, and health state.
3. Recorder writes fixed-duration segments and emits segment metadata.
4. Analyzer worker runs YOLOv8m + improved ByteTrack + OSNet x0.25.
5. Result publisher emits structured payloads:
   - frame timestamp
   - detections
   - tracks
   - track points
   - event increments
   - health and progress metadata
6. Center Web dashboard consumes realtime updates through WebSocket and API queries.

### 7.2 Historical Playback Flow

`Playback Query -> Segment Resolver -> Segment List -> Overlay Query -> Playback UI`

Detailed behavior:

1. User chooses one or more cameras and a time range.
2. Segment resolver finds relevant recording segments from PostgreSQL.
3. Playback UI requests result overlays for the same time range and selected result version.
4. UI supports:
   - single-camera playback
   - synchronized multi-camera playback
   - track and event overlays

### 7.3 Historical Re-Analysis Flow

`Replay Selection -> Analysis Job -> Offline Worker -> New Result Version -> Playback/Query Surfaces`

Detailed behavior:

1. User chooses camera(s), time range, and analysis configuration.
2. System creates one analysis job and one result version target.
3. Offline worker reads stored segments and runs analysis.
4. New results are written without overwriting the original realtime results.
5. Playback, search, and statistics pages can switch between result versions.

## 8. Core Backend Service Boundaries

These are logical service boundaries. v1 may deploy them together, but responsibilities should remain separate.

### 8.1 Auth and RBAC Service

Responsibilities:

- login
- token verification
- user, role, permission lookup
- route and action authorization

### 8.2 Device and Stream Service

Responsibilities:

- camera CRUD
- edge node CRUD
- stream session start/stop
- live status and health
- mapping cameras to edge nodes

### 8.3 Recording Index Service

Responsibilities:

- persist recording segment metadata
- query segments by camera and time
- enforce retention metadata
- validate and report missing segments

### 8.4 Tracking Result Service

Responsibilities:

- ingest detections, tracks, track points, snapshots, and events
- store realtime result versions
- serve replay overlays and search queries

### 8.5 Analysis Job Service

Responsibilities:

- create historical analysis jobs
- schedule, retry, cancel, and monitor jobs
- bind results to result versions

### 8.6 Event and Statistics Service

Responsibilities:

- region rule evaluation
- event persistence
- aggregations and time-bucket statistics

### 8.7 Algorithm Lab Service

Responsibilities:

- produce frame-level spatial-state snapshots
- persist decision logs
- persist track lifecycle summaries
- serve specialized lab APIs

## 9. Data Model

The following is the required v1 structured model.

### 9.1 Security and Administration

- `users`
- `roles`
- `permissions`
- `user_roles`
- `role_permissions`
- `audit_logs`

### 9.2 Device and Stream Management

- `edge_nodes`
- `cameras`
- `camera_groups`
- `camera_group_members`
- `stream_sessions`

### 9.3 Recording

- `recording_segments`

Required fields:

- segment id
- camera id
- stream session id
- start timestamp
- end timestamp
- local path
- codec
- fps
- duration
- status
- integrity flag

### 9.4 Analysis and Versioning

- `analysis_jobs`
- `analysis_job_runs`
- `analysis_result_versions`

Required behavior:

- one camera/time-range may have multiple result versions
- one version must be marked as source type such as `realtime` or `offline_reanalysis`
- results must be queryable by version id

### 9.5 Tracking Results

- `detections`
- `tracks`
- `track_points`
- `track_snapshots`

Required fields for tracks:

- camera id
- result version id
- local track id
- start time
- end time
- duration
- status summary
- representative snapshot reference

### 9.6 Events and Rules

- `region_rules`
- `events`
- `statistics_snapshots`

### 9.7 Algorithm Lab Objects

- `algorithm_lab_sequences`
- `algorithm_lab_frame_snapshots`
- `algorithm_lab_decision_logs`
- `algorithm_lab_track_lifecycles`

Minimum contents:

- per-frame stage
- support sample count
- birth event count
- effective zone snapshot
- field snapshot references
- entry/core mask references
- route labels for unmatched-high detections
- recent-lost recovery decisions
- zombie rescue decisions
- per-track lifecycle state transitions

## 10. Frontend Information Architecture

The center platform is a pure web application with six primary navigation areas.

### 10.1 Overview

Shows:

- online device count
- active streams
- active analysis sessions
- recent events
- traffic summary
- storage and service health summaries

### 10.2 Realtime Monitoring

Shows:

- multi-camera live view
- one designated main analysis panel
- other channels as live preview panels
- realtime overlays
- device health and event feed

Design requirement:

- This page is not a generic video wall. It must support a user-selected main analysis channel.

### 10.3 Historical Analysis

Shows:

- single-camera playback
- synchronized multi-camera playback
- track overlay
- event list
- track search results
- statistics summary
- version selector for choosing realtime vs offline re-analysis results

### 10.4 Algorithm Lab

Shows:

- tracker mechanism evolution
- decision explanations
- baseline-vs-improved comparison

### 10.5 Device and Rule Management

Shows:

- cameras
- edge nodes
- stream configuration
- region rules
- retention settings

### 10.6 System Management

Shows:

- users
- roles
- permissions
- audit logs
- analysis jobs
- system settings

## 11. RBAC Model

The minimum role model for v1 is:

### 11.1 System Administrator

Can:

- manage users, roles, permissions
- manage cameras, nodes, rules, and system settings
- manage analysis jobs

### 11.2 Monitoring Operator

Can:

- use realtime monitoring
- use playback
- query events
- export evidence within granted scope

Cannot:

- modify system settings
- modify algorithm configuration
- administer users

### 11.3 Analyst / Researcher

Can:

- use playback and track search
- create re-analysis jobs
- access algorithm lab
- view algorithm comparison and decision explanations

Cannot:

- administer users unless also granted admin rights

## 12. Algorithm Lab Design Aligned With the Current Improved ByteTrack

This section is intentionally strict. The algorithm lab must reflect the current tracker logic, not a simplified story.

### 12.1 Why Alignment Matters

The current improved ByteTrack implementation contains staged spatial-prior learning, geometric and adaptive entry logic, recent-lost recovery, zombie rescue, and explicit routing labels. A lab page that only paints final boxes or a final heatmap would misrepresent the actual algorithm.

### 12.2 What the Current Tracker Actually Does

The existing tracker supports:

- geometric or adaptive entry-zone checks
- spatial prior learning with a stage transition from `learn_only` to `entry_only`
- explicit `spatial_entry` and `core` labels once the field is mature enough
- routing of unmatched high-confidence detections into outcomes such as:
  - `birth`
  - `recover_then_block`
  - `recover_then_birth`
  - `outside_expand`
  - `geometric_entry`
  - `spatial_entry`
- recent-lost ReID recovery before zombie rescue
- zombie rescue with center-distance gate, shape gate, ReID-aware cost, and Hungarian assignment

### 12.3 Lab Display Principle

The lab must show the state that truly existed at each frame.

This means:

- when the timeline is on frame `N`, the page must show the field and mask state from frame `N`
- the page must not show the final converged field while the video is rewound to early frames
- the page must not show mature entry/core masks during `learn_only`

### 12.4 Required Lab Modes

#### A. Evolution Mode

Purpose:

- show how the scene model grows from frame 1 onward

Must show:

- current stage: `learn_only` or `entry_only`
- current geometric/adaptive effective zone
- support sample accumulation
- birth-event accumulation
- later, field and region-mask growth after maturity thresholds are crossed

#### B. Decision Mode

Purpose:

- explain a chosen frame or chosen track event in detail

Must show:

- current association context
- unmatched-high route classification
- recent-lost recovery candidates and gates
- zombie rescue candidates, gates, costs, and assignment result

#### C. Comparison Mode

Purpose:

- compare baseline ByteTrack and improved ByteTrack on the same sequence segment

Must show:

- selected clip
- side-by-side overlay
- selected metric summary such as ID switches and recovery behavior
- explanation of where improved routing changed the result

### 12.5 Required Lab Data Artifacts

The lab page must not derive everything in-browser from final output only. The system must pre-produce or record the following artifacts:

- `effective_zone_snapshots`
- `support_points`
- `birth_points`
- `field_snapshots`
  - walkable
  - birth
  - confidence
- `region_masks`
  - entry
  - core
- `decision_logs`
  - unmatched-high route labels
  - recent-lost candidate cost details
  - zombie rescue cost details
- `track_lifecycle`
  - birth
  - tracked
  - lost
  - zombie
  - rescued
  - removed

### 12.6 Required UI Layout

The lab page must contain:

- a main video explanation viewport
- a stateful timeline, not just a plain media scrubber
- a decision explanation panel
- a selected-track lifecycle panel
- a parameter and summary panel

### 12.7 Explicit Anti-Simplifications

The lab page must not be reduced to any of the following:

- a static heatmap overlay
- a final entry/core mask shown across all frames
- a generic “AI analysis” dashboard with no route-level explanation
- a single video with boxes and no internal state explanation

## 13. Event and Statistics Design

### 13.1 v1 Event Types

The initial system must support:

- region entry
- region exit
- line crossing
- dwell or loitering

### 13.2 Event Generation Paths

Events may come from:

- realtime structured results
- offline re-analysis results

Both paths must share the same event model so that realtime and history are consistent.

### 13.3 Statistics

The initial system must support:

- per-camera pedestrian counts
- time-bucket traffic trends
- region entry counts
- dwell summaries
- event totals by type and time range

## 14. Reliability and Error Handling

The system is expected to behave like a real monitoring platform, not like a notebook demo. The following failure modes must be designed explicitly.

### 14.1 Stream Failure

If a live stream disconnects:

- mark stream session as degraded
- preserve previously recorded segments
- retry reconnect with backoff
- surface device state in realtime UI
- write failure reason to logs and status model

### 14.2 Recorder Failure

If recording fails:

- flag segment status as failed or incomplete
- prevent playback from silently assuming success
- surface recording health in UI

### 14.3 Result Ingest Failure

If structured results arrive late, out of order, or duplicated:

- use camera id, timestamp, and version-aware idempotency keys
- reject or deduplicate stale duplicate writes
- preserve auditability of abnormal ingest

### 14.4 Historical Analysis Failure

If an offline job fails:

- mark job as failed
- store stage and reason
- allow retry without corrupting existing versions

### 14.5 Playback Gaps

If some recording segments are missing:

- show explicit gap markers on playback timeline
- continue playback around missing ranges when possible
- never pretend the timeline is continuous if data is missing

### 14.6 Service Degradation

If Redis or database becomes unavailable:

- fail requests explicitly
- avoid silent partial success
- record health status for operators and admins

## 15. Testing and Acceptance Strategy

The design is not complete unless it defines how completion will be judged.

### 15.1 Unit-Level Coverage Targets

Required unit or focused tests should cover:

- schema validation
- RBAC permission checks
- recording segment resolution
- result version selection
- analysis job state transitions
- event rule evaluation
- algorithm lab snapshot serializers

### 15.2 Integration-Level Coverage Targets

Required integration tests should cover:

- source adapter to recorder to segment index
- simulated edge replay to center result ingest
- historical job creation to offline result version creation
- playback query returning aligned segments and overlays

### 15.3 Algorithm-Lab-Specific Validation

Required validation should prove:

- early frames show `learn_only` stage behavior rather than mature field overlays
- stage transition appears only after thresholds are crossed
- current-frame field snapshots match current timeline position
- decision logs match actual tracker route labels and recovery paths

### 15.4 Manual Acceptance Gates

Before calling the system thesis-ready, it must be possible to demonstrate:

- user-provided 16-channel simulated edge demo
- at least one real RTSP source ingest
- continuous recording with searchable segments
- realtime monitoring with a main analysis panel
- single-camera playback with overlays
- synchronized multi-camera playback
- offline re-analysis creating a new result version
- event search and traffic summary
- algorithm lab evolution mode
- algorithm lab decision mode
- baseline-vs-improved algorithm comparison

## 16. 10-Phase Delivery Roadmap

This roadmap intentionally uses 10 phases rather than 3 or 4 large buckets. Each phase must have a concrete delivery surface.

### Phase 1: System Baseline and Repository Restructuring

Goal:

- convert the current tracker-focused repo into a system-ready repo structure without destabilizing the algorithm core

Tasks:

- freeze default model and tracker configuration
- freeze the user-provided 16-channel demo stream conventions
- add top-level app and service boundaries
- add unified configuration and environment setup
- add migration framework and local deployment skeleton

Deliverable:

- runnable backend and frontend shells with system structure in place

Do not simplify into:

- dumping all system code into the existing tracker package

### Phase 2: Domain Models and RBAC Foundation

Goal:

- establish core entities and permissions first

Tasks:

- define database entities
- implement login
- implement role and permission checks
- wire role-aware frontend navigation
- seed admin, operator, and analyst roles

Deliverable:

- authenticated system shell with working role separation

Do not simplify into:

- temporary single-user mode

### Phase 3: Device Management and Unified Ingestion Layer

Goal:

- unify file replay, simulated edge replay, and RTSP ingestion

Tasks:

- camera and edge-node CRUD
- source adapter abstraction
- stream session management
- health and reconnect state
- device management UI

Deliverable:

- devices can be configured and started through the platform

Do not simplify into:

- separate hard-coded local-video path logic and separate RTSP logic

### Phase 4: Recording Segments and Time Index

Goal:

- ensure all streams can be recorded and searched by time

Tasks:

- fixed-duration segment recording
- segment metadata storage
- time-range segment query
- integrity and retention metadata
- recording health indicators

Deliverable:

- all active streams produce indexed recording segments

Do not simplify into:

- one huge file per stream

### Phase 5: Edge Simulator and Structured Result Ingestion

Goal:

- make the user-provided 16-camera replay behave like real edge-node output

Tasks:

- define result upload protocol
- implement the 16-channel replay node for the user-provided video set
- ingest detections, tracks, and events centrally
- align timestamps with recording timeline
- support idempotent writes

Deliverable:

- 16 simulated edge channels feed the center platform in realtime

Do not simplify into:

- reading result files directly inside the frontend

### Phase 6: Realtime Monitoring Dashboard

Goal:

- deliver an actually usable monitoring dashboard

Tasks:

- multi-camera realtime page
- main analysis panel selection
- overlay rendering
- WebSocket updates
- device state sidebar
- realtime event stream

Deliverable:

- 16-channel realtime monitoring with a clear main analysis channel

Do not simplify into:

- a plain video wall with no main analysis logic

### Phase 7: Historical Playback and Synchronized Replay

Goal:

- deliver usable history playback rather than a raw file browser

Tasks:

- single-camera playback
- multi-camera synchronized playback
- overlay rendering on replay
- timeline component
- export snapshots and short clips

Deliverable:

- replay surfaces for single and synchronized multi-camera history

Do not simplify into:

- playback without overlays or time alignment

### Phase 8: Historical Re-Analysis, Versioning, and Track Search

Goal:

- support user-triggered re-analysis and structured history search

Tasks:

- analysis job creation
- queue and job progress
- offline workers
- new result-version creation
- track search and track detail page

Deliverable:

- re-analysis jobs produce selectable result versions and searchable tracks

Do not simplify into:

- manual script execution outside the platform

### Phase 9: Event Rules and Statistics

Goal:

- add actual analysis value beyond playback

Tasks:

- region and line rule configuration
- realtime and offline event generation
- aggregated statistics
- statistics UI
- exportable summaries

Deliverable:

- event query and traffic statistics pages

Do not simplify into:

- frontend-only fake charts

### Phase 10: Algorithm Lab and Thesis Defense Hardening

Goal:

- turn the improved ByteTrack into a strong, explainable thesis asset

Tasks:

- produce lab artifacts
- build evolution mode
- build decision mode
- build comparison mode
- prepare baseline comparison clips
- add export for thesis figures and case studies
- curate defense-ready demo flows

Deliverable:

- complete algorithm lab with defense-ready cases

Do not simplify into:

- static visual overlays with no frame-accurate internal-state replay

## 17. Implementation Order Recommendation

The implementation order should follow dependency reality, not only the phase numbering.

Recommended first-wave execution:

- Phase 1
- Phase 2
- Phase 3
- Phase 4
- Phase 5
- Phase 6

Reason:

- this sequence yields a complete first closed loop: ingest, record, receive results, authenticate, and monitor

Recommended second-wave execution:

- Phase 7
- Phase 8
- Phase 9
- Phase 10

Reason:

- these phases build on the existence of reliable recording, structured results, and UI foundations

## 18. Scope Boundary Summary

To keep the project credible and finishable, the following statement should remain true throughout implementation:

`v1 is a single-camera-tracking-centric, multi-camera monitoring and analysis platform with strong historical replay and a high-quality algorithm explanation module.`

It is not:

- a full MTMCT research platform
- a distributed production cluster from day one
- a generic smart-city platform with unrelated modules

That boundary preserves both technical quality and thesis coherence.
