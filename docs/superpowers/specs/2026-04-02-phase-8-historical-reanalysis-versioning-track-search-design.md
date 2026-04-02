# Phase 8 Historical Re-Analysis, Result Versioning, and Track Search Design

Date: 2026-04-02
Status: Draft approved in conversation, written for review before implementation planning

## 1. Purpose

This document defines the Phase 8 design for the City MOT system described in `docs/superpowers/specs/2026-03-27-city-mot-system-design.md` and built cumulatively through Phase 7 in the current Phase 8 worktree baseline.

Phase 8 is the point where the platform stops treating historical replay as a read-only console and turns it into a real historical analysis workspace. The goal is not to bolt on a background script launcher. The goal is to let an operator or analyst stay inside `/history` and:

- trigger offline re-analysis for a selected historical window
- observe analysis job state and progress through platform-managed contracts
- switch the history workspace between realtime and offline result versions
- search tracks inside the selected historical context
- open a lightweight track detail page and hand off back into the same replay workspace

Phase 8 must preserve the cumulative architecture from earlier phases. It extends the Phase 7 history workspace and the Phase 5 result pipeline. It does not replace them.

## 2. Confirmed Scope Decisions

The following decisions were explicitly confirmed during brainstorming and are normative for this design:

- The cumulative baseline for Phase 8 is the code and total spec inside the Phase 7 cumulative worktree, not the top-level workspace branch.
- Phase 8 should use the existing `/history` workspace as the main product surface rather than introducing a second competing historical-analysis UI.
- `/history` should remain the primary replay workspace and gain:
  - result-version selection
  - offline re-analysis launch controls
  - analysis job status visibility
  - structured track search entry points
- Phase 8 should not create a general-purpose algorithm experiment center.
- User-triggered offline re-analysis in Phase 8 should be limited to the frozen platform baseline and should not expose free detector, ReID, tracker, or threshold editing.
- Track search should remain structured and version-aware rather than introducing appearance-similarity search.
- Phase 8 should deliver a lightweight track detail page rather than the full long-term `track_snapshots` productization implied by the total system spec.
- The lightweight track detail page should show:
  - camera and result-version identity
  - start and end time
  - duration
  - a small set of representative frames
  - a direct handoff back into `/history`
- Phase 8 must leave clean extension points for:
  - Phase 9 event-query and statistics handoff
  - Phase 10 thesis/demo case deep links and versioned history comparisons

## 3. Source Baseline and Phase Dependencies

Phase 8 depends on cumulative Phase 1-7 work already present in the current worktree:

- Phase 1 system shell:
  - `apps/api`
  - `apps/web`
  - protected navigation and route shell
- Phase 2 RBAC and auth:
  - token login
  - permission enforcement
  - role-driven section visibility
- Phase 3 device and stream domain:
  - `Camera`, `EdgeNode`, and `StreamSession`
  - stream identity and runtime ownership
- Phase 4 recording index:
  - `recording_segments`
  - historical segment lookup by camera and time
  - gap and degraded-segment semantics
- Phase 5 structured result ingestion:
  - `analysis_result_versions`
  - aligned frame results
  - track observations and track points
  - version-aware overlay and coverage queries
- Phase 6 realtime monitoring:
  - version-aware dashboard extension points
  - secure media-provider boundaries
  - camera/time handoff semantics into history
- Phase 7 historical playback:
  - `HistoryWorkspaceSnapshot`
  - history timeline and overlay composition
  - history media provider and ticketing
  - history export boundaries

Phase 8 must reuse those boundaries rather than replace them.

Practical implementation assumption:

- The Phase 8 implementation should be branched from the cumulative Phase 7 worktree, or an equivalent branch/worktree that already contains the full Phase 1-7 code.

## 4. Phase 8 Goal and Non-Goals

### 4.1 Goal

Deliver a real history-analysis workflow on top of Phase 7 replay: user-triggered offline re-analysis, selectable result versions, structured track search, and a lightweight track-detail handoff that stays anchored to the same `/history` workspace.

### 4.2 Required Outcomes

- `/history` becomes the Phase 8 history-analysis workspace, not only the Phase 7 replay console.
- Users can create offline re-analysis jobs from selected camera and time windows inside the platform.
- Analysis jobs are queued, processed, and surfaced through stable API and UI contracts.
- Successful re-analysis jobs produce new `offline_reanalysis` result versions rather than overwriting realtime results.
- `/history` can switch between realtime and offline result versions for the same historical selection.
- Structured track search works inside the current historical context and selected result version.
- A lightweight track detail page exists and can hand off back into the same `/history` replay workspace.
- The resulting contracts remain extendable for Phase 9 event-query flows and Phase 10 thesis/demo case-study flows.

### 4.3 Non-Goals

Phase 8 does **not** implement:

- manual script execution outside the platform as the primary re-analysis workflow
- a free-form experiment UI for detector, ReID, tracker, or threshold tuning
- cross-camera global identity association
- appearance-similarity or image-driven track retrieval
- full `track_snapshots` productization or long-term media curation workflows
- Phase 9 event-rule configuration or statistics pages
- Phase 10 algorithm-lab explanation, defense exports, or curated demo flow management

## 5. Recommended Architecture

Phase 8 should add one new orchestration domain and one new query domain on top of the existing history and result contracts:

1. analysis job orchestration layer
   - validates requests
   - creates jobs and target result versions
   - tracks progress, retries, and failure reasons

2. offline re-analysis worker layer
   - resolves historical segments from Phase 4
   - reads historical media using existing platform boundaries
   - runs offline analysis against the frozen baseline
   - writes results through the existing Phase 5 ingest boundary

3. version-aware history workspace extension
   - extends the existing Phase 7 workspace bootstrap contract
   - adds result-version selection and analysis capabilities without replacing the replay model

4. track search and lightweight detail layer
   - builds track-level read models from existing persisted result data
   - provides search, detail, and replay handoff surfaces

This preserves the earlier contracts:

- Phase 4 remains the source of truth for historical segment resolution and gap semantics.
- Phase 5 remains the source of truth for result-version identity and persisted result data.
- Phase 7 remains the source of truth for anchor, timeline, media, and overlay composition.

Phase 8 is therefore an orchestration and query-expansion phase, not a new ingest pipeline.

## 6. Core Capability Units

Phase 8 should add four main capability units.

### 6.1 Analysis Job Service

Purpose:

- create, validate, track, and expose offline re-analysis jobs

Responsibilities:

- validate camera and time-window requests against recording coverage
- create target `analysis_result_versions` rows for offline output
- create platform-owned analysis jobs and job-run records
- expose job status, progress, and failure reason contracts
- keep job identity stable for UI polling and later event/statistics handoff

### 6.2 Offline Re-Analysis Worker

Purpose:

- execute queued historical re-analysis jobs against stored recordings

Responsibilities:

- claim queued jobs safely
- resolve candidate segments through Phase 4 recording queries
- read historical media through existing provider boundaries rather than frontend-style local path guessing
- run the frozen detector + tracker + ReID baseline
- package results through the Phase 5 structured ingest contract using `result_source_type="offline_reanalysis"`
- update job progress and terminal status

### 6.3 Version-Aware History Workspace

Purpose:

- extend the Phase 7 `/history` workspace with version selection and re-analysis controls without replacing replay behavior

Responsibilities:

- expose available result versions for the selected historical context
- preserve one selected `result_version_id` across replay, overlay, and search actions
- surface recent or relevant analysis jobs without making the page a dedicated job console
- keep `/history` as the dominant historical-analysis surface

### 6.4 Track Search and Lightweight Track Detail

Purpose:

- add structured, version-aware historical track query surfaces tied to replay handoff

Responsibilities:

- search tracks by camera, time range, result version, minimum duration, and summary state
- return stable track identities suitable for paging and detail deep links
- expose lightweight detail summaries and representative frames
- generate direct handoff back into `/history` with a suggested anchor

## 7. Data Model Additions and Query Strategy

Phase 8 should reuse the existing persisted result structures:

- `analysis_result_versions`
- `frame_results`
- `track_observations`
- `track_points`

and add two orchestration tables:

### 7.1 `analysis_jobs`

Minimum fields should include:

- job id
- created-by user id
- job type
- status
- primary camera id
- selected camera ids
- requested window start and end
- requested replay anchor
- base result version id, nullable
- target result version id
- progress percent
- failure reason
- created, started, and finished timestamps

Phase 8 only needs one job type in practice:

- `offline_reanalysis`

The schema should still leave room for later historical analysis job categories without forcing Phase 9 or Phase 10 into a migration rewrite.

### 7.2 `analysis_job_runs`

Minimum fields should include:

- run id
- analysis job id
- attempt number
- worker identity
- run status
- heartbeat timestamp
- started and finished timestamps
- failure reason

This isolates retry, stale-worker recovery, and failure diagnostics from the stable job record.

### 7.3 Track Query Strategy

Phase 8 should **not** introduce full `track_snapshots` persistence. Instead it should use a lightweight query strategy:

- derive track summaries from `track_observations`, `frame_results`, and `track_points`
- compute lightweight track search rows at query time
- choose representative frames by deterministic rules such as:
  - first visible frame
  - mid trajectory frame
  - last visible frame
  - optionally highest-score or largest-area frame when ties need breaking

This keeps Phase 8 within the agreed scope while leaving room for a future persisted track-media model if Phase 10 or later work truly requires it.

## 8. Backend Contracts

Phase 8 should define explicit contracts rather than letting the frontend orchestrate the workflow ad hoc.

### 8.1 History Workspace Extension Contract

The existing `/history/workspace` contract should be extended with:

- `available_result_versions`
- `selected_result_version`
- `analysis_job_capabilities`
- `track_search_capabilities`

The existing workspace shape should remain intact so Phase 7 consumers can evolve incrementally rather than being rewritten.

### 8.2 Analysis Job Contracts

Recommended routes:

- `POST /history/analysis-jobs`
- `GET /history/analysis-jobs`
- `GET /history/analysis-jobs/{job_id}`
- optional `POST /history/analysis-jobs/{job_id}/cancel` if cancellation is truly supported in this phase

Create-job requests should include:

- primary camera id
- camera ids
- requested anchor
- window start and end
- optional user-visible version label or note if the UX supports it

The create path must not accept arbitrary tracker or detector configuration.

### 8.3 Track Search Contract

Recommended routes:

- `GET /history/tracks/search`
- `GET /history/tracks/{track_key}`

Search filters should include:

- camera ids
- window start and end
- result version id
- minimum duration
- summary state filters where practical
- pagination controls

The detail response should include:

- track identity
- camera identity
- result version identity
- start time, end time, duration
- lightweight state summary
- representative frames
- suggested handoff anchor and camera id for `/history`

The API must use a stable track key that is more specific than a bare local `track_id`.

## 9. UI Composition

Phase 8 should keep `/history` as the main surface and extend it with three additional UI units.

### 9.1 Result-Version Selector

Behavior:

- lives inside the `/history` workspace
- defaults to realtime
- switches the replay workspace, overlays, and track-search context together
- never silently falls back to realtime when a requested offline version has no coverage

### 9.2 Re-Analysis Launch and Job Visibility

Behavior:

- launches from the current `/history` camera and time selection
- creates one platform job rather than asking the user to run a script
- shows recent or relevant job states inside `/history`
- allows deeper inspection through a secondary job list or detail view when needed

### 9.3 Track Search and Detail

Behavior:

- search starts from the current history selection and selected result version
- search results remain structured and version-aware
- a result click may either:
  - retarget the current `/history` anchor
  - open a lightweight detail route under the history domain

The lightweight detail page should include:

- core metadata
- representative frames
- concise trajectory summary
- a clear "open in history" handoff back to `/history`

The detail page is not a second replay console. Replay remains centered on `/history`.

## 10. Execution Flow

The intended Phase 8 re-analysis flow is:

1. user opens `/history` with one or more cameras and a historical anchor
2. user launches offline re-analysis for the selected window
3. platform validates permissions, coverage, and job inputs
4. platform creates one target result version and one analysis job
5. offline worker claims the job
6. worker resolves recording segments and runs historical analysis against the frozen baseline
7. worker writes results through the existing Phase 5 ingest boundary
8. platform marks the job succeeded or failed
9. the new result version becomes selectable in `/history`
10. track search and detail pages operate against whichever result version the user selected

## 11. Error Handling and State Truthfulness

Phase 8 must present failure and incompleteness explicitly.

### 11.1 Analysis Job States

At minimum:

- `queued`
- `processing`
- `succeeded`
- `failed`

If cancellation is implemented, it must be real and not cosmetic.

Failure states must preserve:

- where the failure happened
- a user-visible failure reason
- enough run-level detail to diagnose worker issues

### 11.2 Result-Version Visibility

- failed or partial jobs must not be presented as complete selectable versions unless they are explicitly marked degraded
- the UI must distinguish:
  - no such version
  - version exists but has no coverage for the selected window
  - version exists but is incomplete or degraded

### 11.3 Search and Detail States

- search must distinguish no matching tracks from no result coverage
- track detail must distinguish missing track identity from missing permission or missing version
- deep links back into `/history` should degrade gracefully to the nearest valid anchor rather than producing an empty replay surface

## 12. Acceptance Criteria

Phase 8 is complete only when all of the following are true:

- `/history` supports version-aware historical replay rather than only the implicit realtime result view
- users can create offline re-analysis jobs from the platform
- job state and progress are surfaced through stable contracts rather than shell output
- successful offline jobs create selectable `offline_reanalysis` result versions
- the history workspace can switch between realtime and offline result versions for the same selection
- structured track search works inside the selected history context and chosen result version
- a lightweight track detail page exists and can hand off back into the same `/history` replay workspace
- failed jobs and missing-coverage states are shown explicitly and truthfully
- the delivered contracts remain extendable for Phase 9 and Phase 10 without redefining the recording, result, or history boundaries
- the delivered phase is not a script launcher, not a hidden admin tool, and not a second competing history product surface

## 13. Testing Strategy

Required tests should cover:

- analysis job schema validation
- job state transitions
- job failure and stale-worker handling
- result-version selection in history workspace reads
- offline result-version creation through the existing ingest boundary
- track search filtering by camera, window, and result version
- lightweight track-detail handoff back to `/history`
- frontend rendering of:
  - result-version selector
  - re-analysis launch controls
  - job state visibility
  - track search results
  - lightweight detail navigation

Manual acceptance should demonstrate:

- launching offline re-analysis from `/history`
- observing job progress
- selecting the produced offline result version
- searching tracks under that version
- opening a track detail page
- returning to `/history` near the same track

## 14. Phase-to-Phase Handoff Contract

Phase 9 must assume:

- event queries can target the same result-version-aware `/history` workspace
- event clicks can reuse the same camera and anchor handoff semantics as track search
- statistics and event pages do not need to redefine result-version identity or analysis-job identity

Phase 10 must assume:

- versioned historical cases can deep link into `/history`
- lightweight track detail links can seed thesis or demo case-study entry points
- Phase 8 did not prematurely hard-code a narrow one-off UI that blocks later defense-oriented comparison flows

## 15. Explicit Guardrails

The following shortcuts are not allowed:

- replacing offline re-analysis with manual shell scripts as the primary product workflow
- letting workers write directly to ad hoc frontend-only tables instead of the existing result ingest/query boundary
- introducing free detector, tracker, ReID, or threshold editing into the Phase 8 UI
- silently falling back from an explicitly chosen offline result version to realtime
- implementing track search without result-version awareness
- treating lightweight track detail as justification for building a second replay page
- silently absorbing Phase 9 event or statistics product surfaces into Phase 8
- silently absorbing Phase 10 algorithm-lab or defense-export scope into Phase 8

## 16. Recommended Implementation Starting Point

To keep implementation grounded in the actual completed work:

- use the cumulative Phase 7 worktree as the baseline branch/worktree for Phase 8 development
- carry forward the cumulative Phase 1-7 docs and tests from that tree
- extend the existing `/history` route rather than creating a second competing history route
- build a dedicated analysis-job orchestration boundary rather than teaching the frontend to orchestrate worker execution directly
- build lightweight track query and detail contracts on top of the existing result tables rather than forcing full `track_snapshots` persistence into this phase
