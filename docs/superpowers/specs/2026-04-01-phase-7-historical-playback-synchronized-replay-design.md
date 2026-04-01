# Phase 7 Historical Playback and Synchronized Replay Design

Date: 2026-04-01
Status: Draft approved in conversation, written for review before implementation planning

## 1. Purpose

This document defines the Phase 7 design for the City MOT system described in [docs/superpowers/specs/2026-03-27-city-mot-system-design.md](/home/zyw/v2/boxmot_demo2/.worktrees/phase-6-realtime-monitoring-dashboard/docs/superpowers/specs/2026-03-27-city-mot-system-design.md) and built cumulatively through Phase 6 in `.worktrees/phase-6-realtime-monitoring-dashboard`.

Phase 7 is the point where the platform stops treating `/history` as a reserved placeholder and starts delivering an actual history-analysis workspace. The goal is not a raw recording browser. The goal is a usable replay console with:

- single-camera historical playback
- synchronized multi-camera replay around a shared time anchor
- overlay rendering aligned to historical results
- an explicit timeline that shows recording coverage, result coverage, and playback gaps
- export of snapshots and short clips through a platform-level export boundary

Phase 7 must preserve the cumulative architecture from earlier phases. It does not replace recording, result ingest, or realtime media contracts. It composes them into history-focused read models and interaction flows that later phases can continue to extend.

## 2. Confirmed Scope Decisions

The following decisions were explicitly confirmed during brainstorming and are normative for this design:

- The cumulative baseline for Phase 7 is the code and total spec inside `.worktrees/phase-6-realtime-monitoring-dashboard`, not the top-level workspace branch.
- Phase 7 should use a dedicated history orchestration layer rather than pushing time-alignment and join logic into the frontend.
- `/history` should preserve the Phase 6 mental model of one main analysis channel plus supporting channels, but in replay mode rather than realtime focus mode.
- Multi-camera replay should use one shared playback anchor while allowing each camera to surface its own local readiness, gap, or no-overlay state.
- Phase 7 should adopt `platform-level export boundaries + basic export UI`.
- The initial UI must support:
  - exporting the current main-view snapshot
  - exporting a short clip around the current replay window
- Phase 7 must not silently absorb full Phase 8 work such as result-version productization, offline re-analysis workflows, or track-search flows.
- Phase 7 must leave clean extension points for:
  - Phase 8 result-version selection and track search
  - Phase 9 event-query handoff
  - Phase 10 defense/demo media export reuse

## 3. Source Baseline and Phase Dependencies

Phase 7 depends on cumulative Phase 1-6 work already present in `.worktrees/phase-6-realtime-monitoring-dashboard`:

- Phase 1 system shell:
  - `apps/api`
  - `apps/web`
  - route shell and protected frontend navigation
- Phase 2 RBAC and auth:
  - token login
  - permission enforcement
  - route visibility by section
- Phase 3 device and stream domain:
  - `Camera`, `EdgeNode`, and `StreamSession`
  - device metadata and runtime session state
- Phase 4 recording index:
  - `recording_segments`
  - time-range recording queries
  - recording gaps and degraded segment semantics
- Phase 5 structured result ingestion:
  - aligned frame results, track observations, and track points
  - result overlay and coverage queries
  - `analysis_result_versions` as a persistent version namespace
- Phase 6 realtime monitoring:
  - media-provider abstraction
  - ticketed HLS access
  - `/realtime` to `/history` handoff semantics via camera and time anchors
  - main-channel operator mental model

Phase 7 must reuse those boundaries rather than replace them.

Practical implementation assumption:

- The Phase 7 implementation should be branched from `.worktrees/phase-6-realtime-monitoring-dashboard`, or an equivalent branch/worktree that already contains the full Phase 1-6 cumulative code.

## 4. Phase 7 Goal and Non-Goals

### 4.1 Goal

Deliver the actual operator/analyst-facing history workspace for the cumulative City MOT system: time-aligned single-camera playback and synchronized multi-camera replay with overlays, explicit timeline semantics, and exportable evidence surfaces.

### 4.2 Required Outcomes

- `/history` becomes a real history-analysis workspace rather than a placeholder.
- Operators and analysts can open one camera at a selected time anchor and replay historical video with aligned overlays.
- Users can open multiple cameras around one shared anchor for synchronized replay.
- The history timeline explicitly shows:
  - recording coverage
  - playback gaps
  - result coverage
- Gap states and no-overlay states are surfaced explicitly rather than hidden behind empty playback.
- Realtime handoff into history works through camera/time anchors without requiring a second search step.
- Snapshot and short-clip export are available through a platform-managed export boundary.
- The resulting contracts remain extendable for Phase 8 result-version UX, Phase 9 event workflows, and Phase 10 thesis/demo exports.

### 4.3 Non-Goals

Phase 7 does **not** implement:

- the full Phase 8 offline re-analysis workflow
- the full Phase 8 result-version selector UX
- track search or track detail as a primary product surface
- Phase 9 rule configuration or statistics pages
- multi-user shared playback sessions
- a full export-center administration UI
- frontend-direct reads from local video or result files

## 5. Recommended Architecture

Phase 7 should add a focused history composition layer on top of the earlier phases rather than introducing a new raw data path:

1. history orchestration layer
   - aggregates recording coverage, result coverage, media descriptors, and replay-state metadata into one history-facing read model

2. history media layer
   - reuses the Phase 6 provider boundary and ticketing approach
   - resolves browser-playable media for historical time windows

3. history export layer
   - persists export jobs and assets
   - serves Phase 7 basic snapshot/clip export UX while remaining reusable later

4. history workspace UI
   - replaces the placeholder `/history`
   - keeps one main analysis channel plus supporting channels
   - uses a shared playback anchor for synchronized replay

This preserves the earlier contracts:

- Phase 4 remains the source of truth for segment coverage and playback gaps.
- Phase 5 remains the source of truth for overlay and result coverage.
- Phase 6 remains the source of truth for secure media-provider boundaries and handoff semantics.

Phase 7 is therefore a history orchestration phase, not a pipeline rewrite.

## 6. Core Capability Units

Phase 7 should add five main capability units.

### 6.1 History Workspace Service

Purpose:

- assemble one history-analysis workspace snapshot from recording, results, media, and replay parameters
- avoid forcing the frontend to orchestrate Phase 4-6 APIs directly

Responsibilities:

- build the initial `HistoryWorkspaceSnapshot`
- resolve the effective primary camera and secondary camera set
- attach media descriptors for the current replay anchor and selected window
- expose a stable contract for initial page load and state refresh

### 6.2 History Timeline Service

Purpose:

- merge recording coverage, degraded segments, playback gaps, and result coverage into one replay timeline model

Responsibilities:

- surface explicit gap regions
- show result-covered vs result-missing portions of the selected window
- keep the timeline suitable for both single-camera and synchronized multi-camera replay

This is a core backend responsibility, not a frontend-only visualization concern.

### 6.3 History Media Provider

Purpose:

- resolve browser-playable historical media descriptors using the same security posture as Phase 6

Required behavior:

- reuse the Phase 6 provider boundary rather than introducing hard-coded path logic
- support historical-window media resolution for:
  - main playback
  - secondary synchronized playback
- preserve ticketed or scoped media access rather than exposing public paths

### 6.4 History Export Service

Purpose:

- provide a platform-level export boundary for replay-derived evidence

Responsibilities:

- create and track export jobs
- materialize snapshot and short-clip assets
- record failure reasons and asset metadata
- remain reusable by later history, event, and algorithm-lab workflows

### 6.5 History Workspace UI

Purpose:

- render the actual replay workspace for operators and analysts

Responsibilities:

- render one clear main analysis panel
- support synchronized secondary panels around the same anchor
- keep time navigation, gap awareness, and export actions visible
- preserve the Phase 6 mental continuity of a dominant analysis channel without carrying over realtime auto-follow logic

## 7. History Backend Contracts

Phase 7 should define explicit history-facing contracts rather than letting `/history` fan out ad hoc across existing endpoints.

### 7.1 Workspace Bootstrap Contract

Purpose:

- return one complete history workspace snapshot when the page opens or when the user changes anchor or selected cameras

Recommended response structure:

- `selection`
- `timeline`
- `channels`
- `media`
- `export_capabilities`
- `server_time`

The workspace contract should include at least:

- current anchor timestamp
- visible window start/end
- primary camera id
- selected secondary camera ids
- one timeline summary per camera
- one media descriptor per visible playback surface
- current overlay readiness per camera

### 7.2 Per-Camera Timeline Contract

Purpose:

- expose detailed timeline data for one camera and one time window

Recommended contents:

- segment intervals
- gap intervals
- degraded-segment intervals
- result coverage intervals
- alignment-warning counters

The timeline model must be suitable for rendering layered tracks, not just one flat availability flag.

### 7.3 History Overlay Contract

Purpose:

- expose replay overlay data for the selected historical window

Requirements:

- preserve the Phase 5 overlay semantics for aligned frames and tracks
- support the history workspace without requiring direct raw-table reads
- remain compatible with later `result_version_id` expansion

### 7.4 Export Contracts

Purpose:

- expose stable platform-managed export semantics instead of direct static downloads

Recommended operations:

- create export job
- read export job status
- retrieve asset descriptor or download handle once ready

Phase 7 only needs basic snapshot and short-clip UX, but the contract must not assume exports are always synchronous or always single-camera forever.

### 7.5 Security Requirements

Phase 7 must not introduce history-specific demo shortcuts that bypass the security posture established in earlier phases.

Required rules:

- history workspace bootstrap remains protected by normal Phase 2 bearer-token auth
- history media access reuses scoped or ticketed access rather than exposing public recording paths
- export creation remains permission-protected and bound to authenticated users
- export asset access must be scoped to the requesting user or another explicitly authorized role, not exposed as permanent public file URLs
- realtime handoff into `/history` may carry camera/time anchors, but it must not become a backdoor that bypasses normal page authorization

## 8. Workspace Layout and Interaction Model

Phase 7 should implement a history workspace that is visibly related to Phase 6 without becoming a clone of the realtime page.

### 8.1 Layout

The history page should be organized into three functional regions:

1. query and timeline control region
   - camera selection
   - time selection
   - single vs synchronized replay controls
   - timeline with coverage and gap semantics

2. main analysis workspace
   - one large primary replay viewport
   - overlay rendering
   - current anchor and window context
   - export controls

3. secondary channels and detail region
   - synchronized secondary replay surfaces
   - local readiness, gap, or no-overlay indicators
   - selected-point or selected-window detail summaries

### 8.2 Single-Camera Playback

Required behavior:

- open directly from a camera and time anchor
- load replay media and overlays for the selected window
- keep timeline scrubbing aligned with overlay state
- show explicit unavailable states when the selected anchor hits a gap

This is the minimum viable history workflow and must work directly from Phase 6 handoff URLs.

### 8.3 Synchronized Multi-Camera Replay

Required behavior:

- maintain one shared playback anchor
- render each selected camera against that same anchor
- allow cameras to independently report:
  - `ready`
  - `gap`
  - `no_overlay`
  - `degraded`

This keeps time semantics coherent without requiring every camera to have identical coverage.

### 8.4 Primary/Secondary Camera Semantics

Phase 7 should preserve the dominant analysis channel concept from Phase 6, but simplify interaction for replay:

- the user can promote any visible secondary camera to the primary workspace
- primary-camera changes do not change the shared playback anchor
- primary-camera changes affect:
  - the large viewport
  - the default export target
  - the detail panel focus

Phase 7 should not import Phase 6 realtime auto-follow behavior into history replay.

### 8.5 Timeline Semantics

The history timeline must represent at least four layers of meaning:

- recording coverage
- playback gaps
- result coverage
- current playback anchor

The page must not reduce this to a generic media scrubber. It must show when replay is impossible, when video exists but overlays do not, and when aligned result coverage is degraded.

## 9. Data Model Direction

Phase 7 should add the minimum structured persistence needed for reusable export workflows without over-building a full future subsystem.

### 9.1 History Export Job

Purpose:

- represent one export request created from the history workspace

Recommended fields:

- requesting user id
- export kind = `snapshot` or `clip`
- primary camera id
- selected camera ids or exported camera ids
- anchor timestamp
- window start
- window end
- include-overlays flag
- requested result-version id optional
- status
- failure reason
- created at
- updated at

### 9.2 History Export Asset

Purpose:

- represent one produced file for a completed export job

Recommended fields:

- export job id
- storage path
- content type
- file size
- checksum
- created at
- expires at optional

### 9.3 History Workspace Read Model

Purpose:

- define the aggregate read contract returned by the workspace bootstrap endpoint

The workspace snapshot should include:

- `selection`
- `primary_channel`
- `secondary_channels`
- `timelines`
- `media`
- `export_capabilities`
- `server_time`

### 9.4 History Timeline Item Types

Purpose:

- keep timeline rendering explicit and future-proof

Recommended logical item categories:

- `recording_segment`
- `playback_gap`
- `degraded_segment`
- `result_coverage`
- `result_gap`

Phase 8 should be able to extend these models with version-aware state rather than replacing them.

## 10. Error Handling

Phase 7 must degrade locally and explicitly rather than pretending replay is continuous.

### 10.1 Recording Gap Handling

If a requested anchor or window hits missing recording coverage:

- the timeline must display the gap explicitly
- the affected playback surface must show an unavailable state
- the rest of the history workspace must remain usable
- export requests that depend on the missing range must fail clearly or shrink according to explicit policy

### 10.2 Overlay Missing or Misaligned

If replay media exists but overlay coverage is missing or unaligned:

- video playback may continue
- overlay rendering must fail independently
- the UI must state whether overlays are missing or unaligned
- the system must not silently imply “no tracked objects” when the real state is “no result coverage”

### 10.3 Multi-Camera Coverage Mismatch

If selected cameras do not all cover the same anchor or window:

- the shared anchor remains intact
- each camera reports local readiness independently
- the page must not collapse synchronized replay globally because one camera is missing coverage

### 10.4 Export Failure Handling

If snapshot or clip generation fails:

- the export job must enter a failed state
- the failure reason must remain queryable
- the user must be able to distinguish transient processing failure from missing playback coverage

### 10.5 Auth and Media Access Failure

If media tickets expire or media access fails:

- replay access should fail explicitly
- the user should be able to refresh the workspace and obtain fresh scoped access
- the system must not expose long-lived public history media paths

## 11. Testing Strategy

Phase 7 should be verified across backend, frontend, and integrated replay behavior.

### 11.1 Backend Tests

Minimum backend coverage should include:

- history workspace aggregation
- timeline synthesis from segments, gaps, and result coverage
- history media-descriptor generation and scoped access
- single-camera anchor resolution
- synchronized multi-camera anchor resolution
- export-job creation, success, and failure handling
- future compatibility with optional `result_version_id` without requiring Phase 8 UI

### 11.2 Frontend Tests

Minimum frontend coverage should include:

- `/history` renders the Phase 7 workspace instead of the placeholder page
- realtime handoff query params open the correct camera and anchor
- timeline layers render coverage and gaps distinctly
- primary/secondary camera promotion preserves the shared anchor
- single-camera replay shows aligned overlays when available
- synchronized replay surfaces local gap or no-overlay states independently
- snapshot and short-clip export actions are visible and trigger platform jobs

### 11.3 Integration and Smoke Tests

Minimum integrated validation should include:

- operators can hand off from `/realtime` into a meaningful history workspace state
- one camera can replay a selected historical window with overlays
- multiple cameras can replay around the same anchor without losing time alignment
- playback gaps are visible and not hidden behind fake continuity
- a snapshot export and a short-clip export both complete through platform-managed flows

## 12. Acceptance Criteria

Phase 7 is complete only when all of the following are true:

- `/history` is a real replay workspace, not the old placeholder
- operators and analysts can open a camera/time anchor directly into historical playback
- synchronized multi-camera replay works around a shared anchor
- the timeline explicitly shows recording coverage, gaps, and result coverage
- overlay rendering is shown for replay windows using the structured result contract
- the page explicitly distinguishes:
  - missing recording coverage
  - degraded recording
  - missing overlays
  - unaligned overlays
- users can export at least:
  - the current primary snapshot
  - one short clip around the current replay window
- export actions go through platform-managed jobs or assets rather than direct static file guesses
- the delivered contracts remain extendable for Phase 8, Phase 9, and Phase 10 without redefining the earlier recording or result pipelines
- the delivered page is not a raw file browser and not a plain video player without time alignment or overlays

## 13. Phase-to-Phase Handoff Contract

Phase 8 must assume:

- the Phase 7 history workspace already has a stable anchor, timeline, media, and overlay composition boundary
- result-version UX should extend this boundary rather than replace it
- track search should hand off into the same camera/time replay workspace

Phase 9 must assume:

- event-query results can hand off into `/history` using camera and time anchors
- event-derived evidence export should reuse the same export-job and export-asset boundaries

Phase 10 must assume:

- the Phase 7 export layer can be reused for case-study figures and short clips
- synchronized replay can serve as a foundation for side-by-side algorithm demonstrations
- the history timeline semantics already support truthful presentation of gaps and coverage rather than demo-only continuity

## 14. Explicit Guardrails

The following shortcuts are not allowed:

- replacing Phase 7 with a directory or file browser for recordings
- shipping playback with no overlay or no time-alignment semantics
- representing synchronized replay as unrelated independent players with no shared anchor
- letting the frontend guess or construct local media paths directly
- reducing export to direct static URL downloads with no platform object or status boundary
- silently implementing full Phase 8 result-version product UX inside Phase 7
- silently implementing track search as a primary Phase 7 surface
- silently implementing Phase 9 event management inside Phase 7

## 15. Recommended Implementation Starting Point

To keep implementation grounded in the actual completed work:

- use `.worktrees/phase-6-realtime-monitoring-dashboard` as the baseline branch/worktree for Phase 7 development
- carry forward the cumulative Phase 1-6 docs and tests from that tree
- replace the current `/history` placeholder with the Phase 7 workspace rather than creating a competing route
- add a dedicated history orchestration boundary instead of teaching the frontend to orchestrate Phase 4-6 APIs directly
- build the export layer with reusable job and asset boundaries even if the first UI only exposes basic snapshot and short-clip actions
