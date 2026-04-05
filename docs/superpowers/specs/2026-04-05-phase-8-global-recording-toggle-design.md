# Phase 8 Global Recording Toggle Design

Date: 2026-04-05
Status: Draft approved in conversation, written for review before implementation planning

## 1. Purpose

This document defines a narrow follow-up change for the Phase 8 runtime: make recording globally switchable, with recording disabled by default.

The motivation is operational rather than product expansion. During local testing, automatic recording can consume significant disk space even when the operator only needs live ingestion, realtime overlays, or automatic analysis behavior. The system therefore needs a single global runtime control that can disable recording writes without disabling the rest of the camera session pipeline.

## 2. Confirmed Scope Decisions

The following decisions were explicitly confirmed in conversation and are normative for this design:

- The change is implemented in the Phase 8 worktree.
- The feature is a single global toggle, not a per-camera toggle.
- The toggle is configured only through system settings / `.env`.
- The default value is disabled.
- No new `/devices` UI control is added in this slice.
- No new request field is added to the start-session API in this slice.

## 3. Goal and Non-Goals

### 3.1 Goal

Allow operators and developers to globally disable recording writes while keeping stream-session startup, realtime behavior, and analysis bootstrap intact.

### 3.2 Required Outcomes

- A new global setting controls whether recording is active.
- The setting defaults to `false`.
- When the setting is `false`, starting a camera session does not create or advance recording segments on disk or in the database.
- When the setting is `true`, the current recording behavior continues to work without functional regression.
- Realtime monitoring, result replay, and Phase 8 automatic analysis bootstrap still run when recording is disabled.

### 3.3 Non-Goals

This design does **not** implement:

- a per-camera recording toggle
- a per-session recording toggle on the start endpoint
- a `/devices` UI switch or settings form
- new role or permission behavior for recording control
- changes to history requirements when recordings are absent
- any automatic cleanup or migration of previously recorded data

## 4. Recommended Architecture

The recommended implementation introduces one explicit boolean setting and threads it through the runtime session descriptor so that recording enablement is decided before the session worker starts recorder activity.

### 4.1 Setting Contract

Add a new settings field:

- environment variable: `CITYMOT_RECORDING_ENABLED`
- type: boolean
- default: `false`

This setting is authoritative for whether the runtime may write recording segments.

### 4.2 Runtime Contract

The session-start path should pass the setting into the ingestion runtime descriptor explicitly instead of relying on recorder internals to infer disabled state.

Recommended flow:

1. `/devices/cameras/{camera_id}/start` starts a stream session as it does today
2. `start_stream_session()` reads `settings.recording_enabled`
3. the runtime descriptor carries `recording_enabled`
4. the runtime worker uses that flag to decide whether recorder preparation, frame writes, segment touches, and recorder finalization are active

This keeps the recording decision visible at the orchestration layer and avoids hidden no-op behavior.

## 5. Behavior

### 5.1 Recording Disabled

When `CITYMOT_RECORDING_ENABLED=false`:

- stream sessions still start normally
- source adapters still load frames normally
- simulated-edge result replay still publishes results normally
- Phase 8 automatic analysis bootstrap still runs normally
- no recording segment should be created for the session
- no `runtime/recordings/...` segment directory should be materialized for the session

The recording status surface should remain truthful:

- recording is not active
- no writer is running
- no segment should appear merely because the session is healthy

### 5.2 Recording Enabled

When `CITYMOT_RECORDING_ENABLED=true`, the existing recording path remains active:

- recorder preparation still occurs
- segments are created and finalized as they are today
- existing recording tests that represent current behavior should continue to pass

## 6. API and UI Impact

No external API shape changes are required.

Specifically:

- `POST /api/v1/devices/cameras/{camera_id}/start` keeps its current request and response contract
- no new field is added to device or stream-session schemas for this slice
- `/devices` continues to render recording health using the existing read models

This change is operational configuration only.

## 7. Failure Handling

### 7.1 Disabled Is Not an Error

Recording disabled is an intentional runtime mode, not a degraded recording failure.

The system must not:

- mark the stream session failed just because recording is disabled
- emit a fake recorder error
- pretend a writer is active when it is not

### 7.2 Existing Recording Data

Previously written recording segments remain queryable under the existing history and recordings APIs. Disabling recording only affects new writes for future session activity.

## 8. Testing Strategy

At minimum, implementation must cover both branches:

1. Default-disabled branch
   - clear the environment variable
   - start a session
   - verify the session runs without creating recording segments
   - verify no recording directory is written for that session

2. Explicit-enabled branch
   - set `CITYMOT_RECORDING_ENABLED=true`
   - run an existing recording-focused runtime test or equivalent targeted regression
   - verify recording segments are still produced

Tests should stay focused on behavior, not on implementation details such as whether a recorder object exists internally.

## 9. Documentation Updates

The implementation should update:

- `.env.system.example` to expose `CITYMOT_RECORDING_ENABLED=false`
- any relevant runtime or README text that currently implies recording always starts with every session

## 10. Recommendation

This feature should be implemented as a small Phase 8 operational hardening slice with no API expansion and no frontend control surface. A single global settings flag is sufficient for the stated problem and keeps the system easy to reason about during local testing.
