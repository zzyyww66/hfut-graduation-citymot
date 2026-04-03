# Phase 6 Primary Direct Realtime Media Design

Date: 2026-04-03
Status: Approved in conversation, written before implementation

## 1. Purpose

This document introduces one focused realtime-media improvement for the cumulative City MOT system:

- keep the existing recording-segment-backed HLS path as the baseline
- add a faster primary-video path for `/realtime`
- limit the new path to `file` and `simulated_edge` sources

The goal is to improve the operator-facing main video without redefining the existing Phase 4 recording model or the Phase 7/8 history and export boundaries.

## 2. Scope

In scope:

- add a dedicated primary-video realtime provider for `/realtime`
- keep `tile` media on the current recording-segment-backed HLS path
- support `file` and `simulated_edge` sources only
- preserve current REST, websocket, ticket, and HLS route contracts
- preserve Phase 4 JPEG recording for history, export, and re-analysis
- add fallback so the primary path degrades back to the current provider instead of failing closed

Out of scope:

- replacing Phase 4 recording storage
- changing history playback or export contracts
- adding RTSP direct-primary support
- changing frontend playback contracts or player choice
- turning this work into a general low-latency media rewrite for all 14 channels

## 3. Source Requirements

From `docs/superpowers/specs/2026-03-30-phase-6-realtime-monitoring-dashboard-design.md`:

- browser video delivery should prefer `HLS`
- Phase 6 should default to reusing the Phase 4 recording path for live-like HLS delivery
- Phase 6 must leave an explicit extension point for a future dedicated realtime transcode path
- the main and secondary channels must keep the same dashboard-facing contracts

From `docs/superpowers/specs/2026-04-01-phase-6-realtime-infrastructure-hardening-design.md`:

- the current recording-segment-backed HLS implementation remains the default provider
- the provider boundary should stay stable and swappable

From `docs/superpowers/specs/2026-04-01-phase-7-historical-playback-synchronized-replay-design.md` and `docs/superpowers/specs/2026-04-02-phase-8-historical-reanalysis-versioning-track-search-design.md`:

- later phases depend on truthful history, export, and replay contracts
- later phases do not require `jpeg_sequence` as the only media implementation
- later phases must not lose frame-accurate history and export capability

## 4. Current Problem

The current `/realtime` media path for both `tile` and `primary` uses:

1. ingest frames
2. persist every frame as `frame-*.jpg`
3. finalize recording segments
4. rebuild HLS transport segments from the JPEG sequence

This path is simple and consistent with Phase 4 history requirements, but it is inefficient for the operator-facing main video.

The local measurements gathered on 2026-04-03 showed:

- source file `runtime/demo/streams/my14cams/1.mp4` is `30 FPS`
- newly recorded `demo-01` segments were materializing at roughly `5.38` to `7.52 FPS`

The problem is therefore not the source file itself. The problem is the current main-video media path.

## 5. Design

### 5.1 Keep the Current Contracts

The following contracts must remain unchanged:

- `/api/v1/realtime/dashboard`
- `/api/v1/realtime/media/cameras/{camera_id}/{profile}/...`
- websocket payload shapes
- media ticket format and validation
- frontend `HlsVideo` behavior and route consumption

This design changes only how the backend materializes the `primary` profile for eligible cameras.

### 5.2 Refine the Provider Boundary

The current provider boundary is close to sufficient, but it has one inefficiency: one materialization call currently prepares both `tile` and `primary` assets.

Refine the internal provider contract so a caller can request one concrete profile:

- `tile`
- `primary`

This keeps the public API unchanged while preventing unnecessary primary-asset generation for non-focused channels.

### 5.3 Mixed Provider Strategy

Introduce a mixed realtime media provider with the following behavior:

- `tile` always uses the current `RecordingSegmentHlsProvider`
- `primary` uses a new direct-primary provider when:
  - the requested camera is the current focus camera
  - the source type is `file` or `simulated_edge`
  - the direct-primary feature flag is enabled
- `primary` falls back to `RecordingSegmentHlsProvider` when the direct-primary provider is unavailable, unsupported, or degraded

This keeps the current implementation as the default path while adding one focused acceleration path where it matters most.

### 5.4 Direct Primary Provider

Add a new provider dedicated to the primary profile: `SourceDirectPrimaryHlsProvider`.

Responsibilities:

- read the active `StreamSession`
- resolve the already-normalized source path from `stream_session.normalized_source`
- support only `file` and `simulated_edge`
- materialize live-like HLS assets for the `primary` profile only
- scale/pad output to the configured primary dimensions
- maintain a rolling HLS playlist with no frontend contract changes

This provider does not write Phase 4 recording segments and does not replace Phase 4 recording coverage.

### 5.5 Time Alignment

The direct-primary provider must not simply replay the source file from the beginning on every request.

Instead, it should align to the active runtime session:

- treat `StreamSession.started_at` as replay zero
- compute `target_offset_seconds = now - started_at`
- clamp the offset to the valid source range
- build the HLS live window around the current offset

This gives the operator a main video that is approximately aligned with the current ingest position without requiring a full synchronization rewrite.

Exact frame-level synchronization with every downstream subsystem is not the goal of this phase. The goal is to replace the inefficient main-video media path while staying close to live ingest position.

### 5.6 HLS Materialization Semantics

The direct-primary provider should continue to produce browser-consumable HLS:

- generate `index.m3u8`
- generate short transport segments for the current live window
- keep playlist length and segment duration aligned with existing realtime settings where practical
- omit `#EXT-X-ENDLIST` so the browser continues treating the playlist as live-like
- refresh the playlist and rolling segments when media routes are hit after cache expiry

The output storage does not need to share the exact same on-disk layout as the recording-backed provider, as long as `resolve_asset_path(...)` returns the correct assets for the existing routes.

### 5.7 Fallback and Degradation Rules

The direct-primary provider must fail soft.

Fallback to the recording-backed provider when:

- the source type is not `file` or `simulated_edge`
- the normalized source path is missing or unreadable
- ffmpeg materialization fails
- the source duration cannot support the requested live window
- the direct-primary feature flag is disabled

If both providers fail, return the same degraded or unavailable semantics already expected by the dashboard.

### 5.8 Phase Boundary Preservation

Phase 4 recording remains JPEG-sequence-backed for now.

That means:

- history playback still reads Phase 4 recording segments
- export still relies on the existing history and export boundaries
- re-analysis still targets recorded history rather than ephemeral direct-primary media
- Phase 10 remains free to reuse history/export capabilities without being coupled to the new primary fast path

This design intentionally accelerates the operator-facing main video without redefining the canonical recorded-history path.

## 6. Settings and Storage

Add one small feature flag:

- `CITYMOT_REALTIME_PRIMARY_DIRECT_ENABLED`

Default:

- enabled

This design does not require a new database table or migration.

The direct-primary provider should store generated HLS assets in a dedicated internal subdirectory under the realtime HLS root to avoid collisions with the recording-backed provider.

## 7. Implementation Outline

1. refine the realtime provider interface so callers request one profile at a time
2. update realtime dashboard media assembly to request only the currently needed profile
3. add the mixed provider accessor that composes:
   - recording-backed provider for `tile`
   - direct-primary provider for eligible `primary` requests
4. implement direct-primary HLS materialization for `file` and `simulated_edge`
5. preserve current route and ticket handling
6. add fallback behavior and degraded-state logging
7. verify dashboard behavior and browser playback using the existing `/realtime` surface

## 8. Testing Strategy

Automated coverage should include:

- provider routing:
  - `primary` uses direct-primary for eligible `file` and `simulated_edge` sources
  - `tile` continues to use the recording-backed provider
- fallback:
  - direct-primary failure falls back to the recording-backed provider
- dashboard integration:
  - `/api/v1/realtime/dashboard` still returns valid media descriptors
- media routes:
  - `/api/v1/realtime/media/.../primary/index.m3u8` resolves through the mixed provider without route changes
- recording safety:
  - Phase 4 recording runtime tests still pass unchanged

Manual verification should include:

- open `/realtime`
- focus `demo-01`
- confirm the primary video remains playable
- confirm the primary video advances far faster than the current `5` to `7 FPS` bottleneck
- confirm secondary tiles continue to behave as before

## 9. Explicit Guardrails

The following shortcuts are not allowed:

- rewriting all 14 channels to use the new path in this task
- replacing Phase 4 JPEG recording as part of this task
- changing history playback to depend on the new direct-primary assets
- adding RTSP support to the direct-primary provider in this task
- changing frontend route contracts to special-case direct-primary playback
- silently removing fallback to the current recording-backed provider

## 10. Success Criteria

This design is successful when all of the following are true:

- the `/realtime` main video uses a faster backend media path for focused `file` and `simulated_edge` channels
- the dashboard, websocket, ticket, and HLS route contracts remain unchanged
- Phase 4 recording, Phase 7 history playback, and Phase 8 re-analysis boundaries remain intact
- the operator-facing primary video is materially smoother than the current recording-backed path on the same demo source
- failures degrade safely back to the current baseline instead of producing a black screen
