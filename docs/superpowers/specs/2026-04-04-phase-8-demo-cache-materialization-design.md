# Phase 8 Demo Cache Materialization Design

Date: 2026-04-04
Status: Draft approved in conversation, written for review before implementation planning

## 1. Purpose

This document defines a focused follow-up slice on top of the existing Phase 8 automatic realtime analysis behavior.

The current Phase 8 work already supports:

- startup-time automatic analysis bootstrap for realtime sessions
- fixed demo-cache lookup by canonical result-version slug `<camera-slug>-demo-cache`
- fallback to reusable active realtime results or a new `auto_startup` analysis job

What it still lacks is persistence for the fixed 14-camera demonstration workflow:

- the first successful automatic analysis for `demo-01` through `demo-14` is not automatically solidified into a reusable demo cache
- the system does not yet emit a durable on-disk cache artifact for those successful demo runs
- repeated demonstrations therefore still depend on whether a matching canonical demo-cache result version already exists in the database

The goal of this follow-up is to make the first successful automatic analysis for the fixed 14 demo cameras automatically become the canonical reusable demo cache, while keeping the database as the official runtime source of truth and treating the disk cache as a persistence and acceleration artifact for demonstration stability.

## 2. Confirmed Scope Decisions

The following decisions were explicitly confirmed during brainstorming and are normative for this design:

- The feature applies only to the fixed 14 demonstration cameras `demo-01` through `demo-14`.
- Demo reuse matches by fixed camera identity only, not by file hash, path similarity, or media fingerprinting.
- The database remains the formal runtime source of truth for overlays, history, and active result-version selection.
- The disk cache exists to accelerate and stabilize the demonstration workflow; it is not the primary read path for `/realtime` or `/history`.
- On the first successful automatic analysis for an eligible demo camera, the system should automatically materialize a reusable fixed demo cache without requiring a manual export step.
- Later session startup should continue using the existing fixed demo-cache bootstrap branch, but only when the canonical demo-cache result is backed by a valid on-disk cache artifact.
- This slice does not need to support reconstructing all database state from disk after a database wipe.

## 3. Goal and Non-Goals

### 3.1 Goal

Automatically promote the first successful `auto_startup` result for each eligible demo camera into a canonical `<camera-slug>-demo-cache` result version and emit a durable disk cache artifact that can be reused in later demonstrations.

### 3.2 Required Outcomes

- The first successful automatic analysis for `demo-01` through `demo-14` produces a reusable fixed demo cache automatically.
- The resulting cache is represented in both places:
  - a canonical database result version with slug `<camera-slug>-demo-cache`
  - a durable disk artifact under a deterministic cache root for that camera
- Subsequent startup for those demo cameras can keep using the existing fixed demo-cache lookup path.
- Fixed demo-cache lookup must only succeed when both of the following are true:
  - the canonical `<camera-slug>-demo-cache` result version exists and has frame coverage
  - the corresponding disk cache artifact exists and is structurally valid
- If cache materialization fails after a successful analysis run, the current session still remains usable with its successful realtime result, but the fixed demo cache is not published.

### 3.3 Non-Goals

This design does **not** implement:

- generic cache materialization for non-demo cameras
- content-based or hash-based cache identity
- a new user-facing admin workflow for exporting demo cache manually
- replacing database-backed overlay queries with direct disk reads
- automatic database restoration from disk cache after a database reset
- free-form detector, tracker, or ReID selection in the UI

## 4. Recommended Architecture

The recommended architecture extends the successful `auto_startup` path with a post-success cache promotion stage for the fixed 14 demo cameras.

### 4.1 High-Level Flow

1. operator starts a demo camera session from `/devices`
2. startup bootstrap runs as it does today
3. if no fixed cache is available yet, the session follows the normal `auto_startup` analysis path
4. when the `auto_startup` job succeeds for an eligible demo camera:
   - export the successful result to a deterministic disk cache directory
   - validate the exported cache artifact
   - only after export succeeds, promote the successful result into the canonical `<camera-slug>-demo-cache` result version
5. later startup for the same demo camera reuses the canonical fixed demo cache through the existing bootstrap branch

### 4.2 Core Principle

Publishing the canonical fixed demo cache must be atomic from the product point of view:

- the system must not expose `<camera-slug>-demo-cache` as reusable if the disk cache artifact is missing or incomplete
- partial export state must remain invisible to the fixed demo-cache bootstrap path

This prevents the demonstration workflow from binding to a half-written cache.

## 5. Canonical Demo Cache Contract

### 5.1 Eligible Cameras

Only camera slugs in the fixed set `demo-01` through `demo-14` are eligible for automatic demo-cache materialization.

The runtime gating remains:

- `CITYMOT_DEMO_CACHE_ENABLED=true`
- camera slug included in `CITYMOT_DEMO_CACHE_CAMERA_IDS`

### 5.2 Canonical Result-Version Identity

Each eligible camera has exactly one canonical fixed demo-cache identity:

- `demo-01` -> `demo-01-demo-cache`
- `demo-02` -> `demo-02-demo-cache`
- ...
- `demo-14` -> `demo-14-demo-cache`

This canonical version is the only fixed-cache target used by session bootstrap.

### 5.3 Publication Rule

The canonical fixed demo-cache version is published only after all of the following are true:

- the `auto_startup` analysis job succeeded
- its results were exported into the disk cache format successfully
- the disk cache passes a structural validation check

If any of those fail, the session may still keep using the successful non-canonical realtime result version, but the canonical fixed demo cache remains unavailable.

## 6. Disk Cache Format

### 6.1 Format Choice

The disk cache should reuse the existing Phase 5 structured result packaging style so the platform does not introduce a second result-file format.

Recommended structure:

- `runtime/demo/cache/<camera-slug>/manifest.json`
- `runtime/demo/cache/<camera-slug>/results/<camera-slug>.jsonl`

### 6.2 Content Expectations

The cache package should record enough information to prove that the exported result corresponds to the canonical demo camera:

- dataset slug dedicated to the cache package
- camera slug
- ordered frame records and track data
- timestamps compatible with the existing structured ingest/result model
- source metadata identifying that this package was materialized from a successful `auto_startup` result

This format is intentionally close to the Phase 5 result package so future tooling can inspect, validate, or re-import it without bespoke parsers.

### 6.3 Validation Contract

Before a fixed demo cache is considered reusable, validation must confirm at least:

- `manifest.json` exists
- the manifest contains the expected camera slug entry
- the referenced JSONL file exists under the cache directory
- the package root does not escape the expected cache location
- the canonical result version still has frame coverage in the database

The bootstrap path does not need to parse the entire result file; it only needs enough validation to reject missing or obviously broken cache packages.

## 7. Cache Promotion Strategy

### 7.1 Recommended Strategy

The recommended implementation is to promote the first successful `auto_startup` result into the canonical fixed demo-cache version after export succeeds, rather than duplicating all result rows into a second database version.

Why this is preferred:

- it preserves the current runtime query model
- it avoids duplicating full frame-result payloads
- it keeps the fixed demo-cache bootstrap path aligned with the existing `<camera-slug>-demo-cache` slug contract

### 7.2 Promotion Semantics

Promotion should:

- keep the successful result data already produced by the worker
- rename or otherwise canonicalize the successful result version to `<camera-slug>-demo-cache`
- keep it marked as active if that session is still the current monitoring result
- update display metadata so operators can still identify it as the canonical demo cache

This design assumes one canonical cache version per demo camera, not a growing family of immutable cache snapshots.

### 7.3 Refresh Behavior

For the first implementation slice, automatic cache materialization is one-way:

- if no canonical cache exists yet, first successful `auto_startup` creates it
- if a canonical cache already exists, later successful runs do not overwrite it automatically

This intentionally favors demonstration stability over automatic freshness. Rebuilding a demo cache can be added later as an explicit maintenance workflow.

## 8. Runtime Read Path

### 8.1 Startup Bootstrap

The existing startup order remains conceptually the same:

1. try fixed demo cache
2. try reusable active realtime result
3. create a new `auto_startup` job
4. show degraded analysis state on bootstrap failure

The difference is that the fixed demo-cache resolver must become stricter:

- the canonical `<camera-slug>-demo-cache` database version alone is not enough
- the resolver must also verify that the corresponding disk cache package exists and validates successfully

### 8.2 Realtime and History Reads

`/realtime` and `/history` continue to read from the existing database-backed result-version model.

They do **not** switch to reading the disk cache package directly.

This preserves the current API and frontend contracts and limits the follow-up slice to cache publication and startup reuse.

## 9. Failure Handling

### 9.1 Auto-Startup Success but Cache Export Failure

If the automatic analysis succeeds but cache export fails:

- the active session stays successful and can keep showing overlay boxes
- the session should not be downgraded just because the cache export failed
- the canonical fixed demo cache is not published
- later startup still follows the normal bootstrap order and may run analysis again

### 9.2 Existing Broken Cache Package

If bootstrap sees a canonical fixed demo-cache version but the disk package is missing or invalid:

- the fixed demo-cache path is treated as a miss, not a hit
- startup falls back to reusable realtime or `auto_startup`
- the UI should not claim fixed-cache readiness

### 9.3 Non-Demo Cameras

Non-demo cameras must remain completely unaffected by this feature.

## 10. Testing Strategy

The implementation should prove the following behaviors:

1. first successful `auto_startup` for an eligible demo camera exports a disk cache package
2. the canonical fixed demo-cache version is published only after successful export and validation
3. later startup reuses the published fixed demo cache without creating a new `auto_startup` job
4. missing or invalid disk cache packages cause the fixed-cache branch to miss cleanly
5. successful analysis without cache publication still keeps the current session usable
6. non-demo cameras keep the existing realtime bootstrap behavior unchanged

## 11. Open Follow-Up Items

These are explicitly deferred beyond this slice:

- a manual "rebuild demo cache" operation
- disk-to-database recovery after a database wipe
- cache pruning or cache version rotation
- generic cache publication for non-demo cameras
