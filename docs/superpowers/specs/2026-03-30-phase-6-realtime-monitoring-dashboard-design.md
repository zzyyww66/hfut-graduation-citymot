# Phase 6 Realtime Monitoring Dashboard Design

Date: 2026-03-30
Status: Draft approved in conversation, written for review before implementation planning

## 1. Purpose

This document defines the Phase 6 design for the City MOT system described in [docs/superpowers/specs/2026-03-27-city-mot-system-design.md](/home/zyw/v2/boxmot_demo2/.worktrees/phase-5-edge-simulator-result-ingestion/docs/superpowers/specs/2026-03-27-city-mot-system-design.md) and built cumulatively through Phase 5 in `.worktrees/phase-5-edge-simulator-result-ingestion`.

Phase 6 is the point where the system stops using `/realtime` as a protected verification page and starts delivering the actual operator-facing monitoring console. The goal is not a generic video wall. The goal is a usable 16-channel realtime dashboard with:

- true browser-playable video for both the main channel and secondary channels
- a clear main analysis channel with mixed manual and auto-follow behavior
- overlay rendering driven by the Phase 5 result query contract
- realtime device and ingest health visibility
- a unified realtime event stream that combines result events and platform runtime events

Phase 6 must preserve the cumulative architecture from earlier phases. It does not replace the Phase 5 result pipeline. It consumes it and adds the realtime aggregation, media, and UX layers that later phases can continue to extend.

## 2. Confirmed Scope Decisions

The following decisions were explicitly confirmed during brainstorming and are normative for this design:

- The cumulative baseline for Phase 6 is the code and total spec inside `.worktrees/phase-5-edge-simulator-result-ingestion`, not the top-level workspace branch.
- Phase 6 continues with the Phase 5 `16-channel` user-provided replay target.
- The dashboard layout should use the `Control Tower` structure:
  - left device-state rail
  - center main analysis workspace
  - right realtime event and detail stack
- The main analysis channel should use a mixed mode:
  - manual lock is supported
  - auto-follow can be enabled or disabled
  - automatic switching is allowed only when the user has enabled follow behavior
- Both the main channel and the secondary channels must use real video in the browser, not synthetic image placeholders.
- Browser video delivery should prefer `HLS`.
- Phase 6 should use a mixed media-source strategy:
  - default to reusing the Phase 4 recording-segment path for live-like HLS delivery
  - leave an explicit extension point for a future dedicated realtime transcode path
- The realtime event stream should combine:
  - result-package events from Phase 5 when present
  - platform runtime events such as device offline, ingest degradation, alignment warnings, and replay/result freshness issues
- Phase 6 should use `REST bootstrap + WebSocket increment updates` rather than pure polling.
- Overlay data must come from the Phase 5 result query layer, not direct file reads or raw-table assembly inside the frontend.

## 3. Source Baseline and Phase Dependencies

Phase 6 depends on cumulative Phase 1-5 work already present in `.worktrees/phase-5-edge-simulator-result-ingestion`:

- Phase 1 system shell:
  - `apps/api`
  - `apps/web`
  - shared app boot, runtime config, and route shell
- Phase 2 RBAC and auth:
  - token login
  - permission enforcement
  - section-level route visibility
- Phase 3 device and ingestion lifecycle:
  - `EdgeNode`, `Camera`, and `StreamSession`
  - device CRUD and session-control APIs
  - runtime session manager and health state
- Phase 4 recording index:
  - recording segment persistence
  - time-range recording queries
  - recording health status and coverage semantics
- Phase 5 structured result ingestion:
  - authenticated replay publisher
  - idempotent result ingest
  - aligned frame, track, and track-point persistence
  - result status, coverage, and overlay query APIs
  - the current `/realtime` verification surface

Phase 6 must reuse those boundaries rather than replace them.

Practical implementation assumption:

- The Phase 6 implementation should be branched from `.worktrees/phase-5-edge-simulator-result-ingestion`, or an equivalent branch/worktree that already contains the full Phase 1-5 cumulative code.

## 4. Phase 6 Goal and Non-Goals

### 4.1 Goal

Deliver the actual operator-facing realtime monitoring dashboard for the cumulative City MOT system: 16-channel true-video monitoring with a clear main analysis channel, overlay rendering, unified device/runtime visibility, and a realtime event stream.

### 4.2 Required Outcomes

- `/realtime` becomes a real monitoring dashboard rather than a Phase 5 verification page.
- Operators can monitor 16 channels concurrently in the browser with true video playback.
- One channel is always treated as the main analysis channel.
- The main channel supports mixed manual-lock and event-follow behavior.
- Both main and secondary channels can show overlay information driven by the Phase 5 result query contract.
- Device state, recording health, and result freshness are visible alongside the video surface.
- A realtime event stream merges result-originated events and platform runtime events.
- The dashboard receives initial state through REST and state changes through WebSocket updates.
- The media path is compatible with later Phase 7 replay work and can be upgraded later for lower-latency live media without breaking the Phase 6 UI contract.

### 4.3 Non-Goals

Phase 6 does **not** implement:

- the full Phase 7 historical playback and synchronized replay UI
- Phase 8 result-version switching UX or re-analysis job workflows
- Phase 9 rule configuration and formal rule-engine management
- cross-camera global identity association
- a plain symmetric video wall with no main analysis logic
- frontend-direct reads from local files

## 5. Recommended Architecture

Phase 6 adds three focused layers on top of Phase 1-5 rather than inventing a new vertical slice:

1. realtime media layer
   - exposes browser-playable true video using HLS
   - defaults to reusing the Phase 4 recording path as the live-like media source
   - leaves an explicit provider boundary for later dedicated low-latency transcode output

2. realtime aggregation layer
   - reads device state from Phase 3 services
   - reads recording state from Phase 4 services
   - reads result status and overlays from Phase 5 services
   - produces one dashboard-oriented read model for REST bootstrap and WebSocket increment delivery

3. realtime dashboard UI
   - replaces the Phase 5 verification page at `/realtime`
   - renders the `Control Tower` layout
   - manages main-channel state, secondary-channel visibility, event-follow behavior, and drill-down flows

This architecture preserves the earlier phase contracts:

- Phase 5 remains the source of truth for structured result reads.
- Phase 4 remains the source of truth for recording-aligned media coverage.
- Phase 3 remains the source of truth for device and stream-session state.

Phase 6 is therefore a composition phase, not a data-pipeline rewrite.

## 6. Core Capability Units

Phase 6 should add five main capability units.

### 6.1 Realtime Dashboard Read Service

Purpose:

- assemble one operator-facing dashboard snapshot from existing device, recording, result, and runtime-event sources
- avoid pushing raw service fan-out and join logic into the frontend

Responsibilities:

- build the initial `RealtimeDashboardSnapshot`
- resolve the effective main-channel state
- attach media descriptors for all visible channels
- expose a stable contract for frontend boot and reconnect

This layer must consume Phase 5 result-query services rather than bypass them.

### 6.2 Realtime Event Hub

Purpose:

- broadcast dashboard-relevant changes through WebSocket
- keep push semantics focused and bounded instead of turning Phase 6 into a general-purpose event bus

Responsibilities:

- publish dashboard increment events such as:
  - channel-state updates
  - focus updates
  - new realtime events
  - overlay refresh signals
  - media degradation signals
- support reconnect-safe resync through snapshot refresh
- remain replaceable later with a Redis-backed broadcaster if scaling becomes necessary

For v1 single-machine deployment, an in-process hub is acceptable if the interface remains clean.

### 6.3 Realtime Media Provider

Purpose:

- provide browser-playable true video descriptors for main and secondary channels
- keep the media-source implementation swappable

Required behavior:

- default to a provider that organizes the Phase 4 recording path into live-like HLS outputs
- expose at least two profiles:
  - `tile`
  - `primary`
- allow later addition of a dedicated realtime transcode provider without changing dashboard-facing contracts

This keeps Phase 6 aligned with Phase 7, where history playback should reuse the same overall media semantics.

### 6.4 Platform Runtime Event Service

Purpose:

- produce and persist platform-originated events used by the realtime event stream

Event sources include at least:

- device offline or unhealthy state
- recorder failure or stale recording status
- result-ingest degradation or stale result freshness
- alignment-warning conditions surfaced from Phase 5
- media-provider degradation for a specific channel

This is intentionally narrower than Phase 9 rule-driven event generation.

### 6.5 Realtime Dashboard UI

Purpose:

- render the actual operator workspace with a clear main-analysis hierarchy

Responsibilities:

- render the `Control Tower` desktop layout
- support responsive collapse without losing the page’s operator-facing identity
- manage mixed-mode focus control
- keep secondary channels visible while highlighting the primary channel

## 7. Media and Realtime Backend Contracts

Phase 6 should define three explicit contracts rather than relying on ad hoc frontend behavior.

### 7.1 Bootstrap REST Contract

Purpose:

- return one complete dashboard snapshot when the page opens or when a reconnect needs full resync

Recommended response structure:

- `channels`
- `focus`
- `events`
- `media`
- `server_time`
- `ws_ticket`

Each channel entry should include at least:

- camera identity
- camera name and slug
- device/stream health summary
- recording health summary
- result freshness summary
- active alert count
- whether it is the current focus channel

The REST bootstrap path should be dashboard-oriented, not a thin wrapper over multiple unrelated Phase 3-5 endpoints.

### 7.2 WebSocket Increment Contract

Purpose:

- deliver realtime dashboard changes without forcing the page into high-frequency polling

Recommended event types:

- `dashboard.snapshot.refreshed`
- `channel.updated`
- `focus.updated`
- `event.created`
- `overlay.updated`
- `media.status.changed`

Requirements:

- the WebSocket should use a short-lived `ws ticket`, not rely on a long-lived bearer token embedded directly in the browser connection URL
- reconnect should be expected and supported
- reconnect logic must allow the client to refresh a full snapshot after transport interruption

### 7.3 HLS Media Contract

Purpose:

- provide browser-playable true video for all 16 channels with role-aware quality tiers

Requirements:

- secondary channels use a `tile` profile
- the main channel uses a `primary` profile
- promotion from secondary to main should upgrade the requested media profile
- media descriptors must be returned by the backend rather than letting the frontend guess file paths
- media URLs should be short-lived or ticketed so RBAC is not bypassed through static public links

### 7.4 Security Requirements

Phase 6 must not create demo-only auth shortcuts for browser media and realtime transport.

Required rules:

- dashboard bootstrap remains protected by normal Phase 2 bearer-token auth
- WebSocket uses short-lived signed access scoped to realtime subscription
- HLS access uses short-lived signed media access scoped to channel/profile
- no permanent public HLS playlist or segment path should be exposed for operator-only feeds

## 8. Dashboard Layout and Interaction Model

Phase 6 should implement the `Control Tower` layout confirmed during brainstorming.

### 8.1 Desktop Layout

The desktop page is divided into three columns:

1. left device-state rail
   - 16-channel list
   - per-channel status summary
   - quick focus selection
   - clear indication of active alerts and focus state

2. center main-analysis workspace
   - one large primary video surface
   - primary overlay rendering
   - mixed-mode focus controls
   - 15 secondary true-video tiles underneath or adjacent to the primary surface

3. right event-and-detail stack
   - unified realtime event stream
   - selected-channel detail summary
   - handoff controls into later history workflows

### 8.2 Main-Channel State Machine

The effective focus state should support three modes:

1. `manual_locked`
   - operator chooses the main channel
   - auto-follow is off
   - incoming events can recommend a switch but cannot force one

2. `manual_with_auto_follow`
   - operator chose the current main channel
   - auto-follow is on
   - sufficiently important events can promote another channel to the main position
   - the UI should retain an affordance to return to the last manually chosen channel

3. `auto_follow`
   - the system manages main-channel selection
   - selection depends on event severity, health, freshness, and current focus state

To prevent unstable focus churn, the design requires:

- a minimum dwell time before another automatic focus switch
- no same-priority thrashing
- a short cooldown after a manual operator switch

### 8.3 Realtime Event Stream

The event stream should combine:

- `result` events from Phase 5 payloads when present
- `platform` events generated by the realtime runtime layer

Event click behavior:

- clicking an event should focus the related channel
- if the page is in `manual_locked`, the UI should not silently override the user’s lock
- if auto-follow is enabled, the event can trigger or confirm the main-channel switch

### 8.4 Responsive Behavior

Phase 6 must remain recognizably the same product on narrower screens.

Required degradation behavior:

- desktop keeps the full three-column `Control Tower`
- medium widths may collapse the right column into tabs or drawers
- narrow widths may reduce simultaneous tile visibility, but the page must still preserve:
  - one clear main channel
  - access to secondary channels
  - access to the event stream

This is responsive reflow, not a separate mobile-only monitoring product.

## 9. Data Model Direction

Phase 6 should avoid over-building new persistence while still storing the minimum state needed for reconnect-safe monitoring.

Recommended persisted objects:

### 9.1 Realtime Operator Preference

Purpose:

- persist user-specific dashboard preferences that should survive reloads

Recommended fields:

- user id
- preferred focus mode
- last manually selected camera id
- default auto-follow setting
- secondary-overlay display preferences as needed

### 9.2 Platform Runtime Event

Purpose:

- persist platform-originated realtime events for dashboard restore, diagnostics, and later Phase 9 reuse

Recommended fields:

- camera id optional
- stream session id optional
- event type
- source kind = `platform`
- severity
- occurred at
- title
- detail
- focus recommendation flag
- focus reason

### 9.3 Realtime Dashboard Snapshot Model

Purpose:

- define the aggregate read model returned by the bootstrap endpoint

The dashboard snapshot should include:

- `channels: list[RealtimeChannelSummary]`
- `focus: RealtimeFocusState`
- `events: list[RealtimeEventRead]`
- `media: list[RealtimeMediaDescriptor]`
- `server_time`
- `ws_ticket`

### 9.4 Realtime Channel Summary

Purpose:

- represent the operator-facing status of one monitored channel

Recommended fields:

- camera id
- camera slug
- display name
- edge node identity as available
- stream-session state
- recording state
- result freshness state
- alert count
- latest error summary
- focused flag

### 9.5 Realtime Media Descriptor

Purpose:

- define the media contract without leaking implementation paths into the frontend

Recommended fields:

- camera id
- profile name
- playlist URL or ticketed descriptor
- media expiry timestamp
- estimated latency class
- degradation status

Phase 6 should also keep `result_version_id` as an internal extension point in relevant dashboard reads where practical, but it must not expose a Phase 8 result-version switching UI yet.

## 10. Error Handling

Phase 6 must degrade locally instead of failing globally.

### 10.1 Media Failure Handling

If one channel’s HLS playback fails:

- that channel enters a degraded state
- the rest of the dashboard stays alive
- result, device, and event information for that channel remain available
- if the failed channel is focused, the UI should clearly show the degraded state and may recommend another channel when auto-follow is enabled

### 10.2 Result Failure Handling

If overlay or result freshness for one channel degrades:

- video may continue playing
- overlay state should fail independently from media state
- the event stream should record a platform event for the degradation
- automatic focus ranking should reduce that channel’s priority

### 10.3 Device and Recording Failure Handling

If a camera or recorder fails:

- the device rail must surface it
- the event stream must surface it
- the main workspace must not falsely suggest healthy end-to-end operation

### 10.4 WebSocket Failure Handling

If the push channel disconnects:

- the page should reconnect automatically
- the last good snapshot remains visible with explicit stale-state indication
- successful reconnect should allow full snapshot refresh

### 10.5 Bootstrap Failure Handling

If the page cannot load its initial snapshot:

- the failure state should be recoverable
- the user should be able to retry
- the UI should expose enough error detail to distinguish auth failure from backend aggregation failure

## 11. Testing Strategy

Phase 6 should be verified across backend, frontend, and integrated dashboard behavior.

### 11.1 Backend Tests

Minimum backend coverage should include:

- realtime snapshot aggregation across device, recording, result, and runtime-event sources
- WebSocket auth and ticket validation
- event-hub push behavior and reconnect-safe resync
- media-descriptor generation and profile selection
- focus-state evaluation for manual lock, mixed mode, and auto-follow
- local degradation behavior when one channel fails

### 11.2 Frontend Tests

Minimum frontend coverage should include:

- `/realtime` renders the Phase 6 dashboard instead of the Phase 5 verification surface
- `Control Tower` layout sections are present
- main-channel promotion from a secondary tile
- mixed-mode focus control behavior
- event click focus behavior
- local degradation when one media or overlay request fails
- reconnect or snapshot-refresh behavior after transport interruption

### 11.3 Integration and Smoke Tests

Minimum integrated validation should include:

- 16 channels can render true video concurrently in the dashboard
- main-channel profile upgrade works when focus changes
- Phase 5 result updates are reflected in Phase 6 status and overlay flows
- device/runtime degradation appears in both the event stream and status surfaces
- history handoff anchors can be generated from realtime context without implementing the full Phase 7 page

## 12. Acceptance Criteria

Phase 6 is complete only when all of the following are true:

- `/realtime` is a real operator-facing dashboard, not the old Phase 5 verification surface
- the dashboard can display 16 channels with true browser-playable video
- exactly one effective main analysis channel exists at a time
- the main analysis channel supports both manual lock and optional event-follow behavior
- secondary channels remain visible and promotable to the main channel
- overlay information is shown using the Phase 5 result-query contract
- device, recording, and result health are surfaced in the dashboard
- the realtime event stream combines result events and platform runtime events
- initial state comes from REST bootstrap and updates come through WebSocket
- video delivery defaults to HLS with at least `tile` and `primary` profiles
- the resulting contracts remain extendable for Phase 7, Phase 8, and Phase 9 without redefining the Phase 5 result pipeline
- the delivered page is not a plain video wall with no main analysis logic

## 13. Phase-to-Phase Handoff Contract

Phase 7 must assume:

- the main-channel semantics from Phase 6 should carry into historical replay
- the HLS media-descriptor abstraction is reusable for history playback paths
- event clicks and channel focus can hand off camera/time anchors into replay workflows

Phase 8 must assume:

- Phase 6 dashboard reads can preserve a future `result_version_id` extension point
- result-version expansion should extend the same dashboard aggregation boundaries rather than replacing them

Phase 9 must assume:

- the Phase 6 unified event read model already supports both `result` and `platform` event origins
- rule-generated events should plug into the same realtime event stream rather than creating a second competing event surface

## 14. Explicit Guardrails

The following shortcuts are not allowed:

- replacing the Phase 6 page with a symmetric video wall that has no clear main-analysis logic
- reading local video or result files directly from the frontend
- bypassing Phase 5 result-query services and rebuilding overlays ad hoc inside the UI
- shipping public long-lived HLS URLs with no scoped auth or ticketing
- using pure polling as the primary realtime mechanism
- silently implementing a Phase 7 playback page inside Phase 6
- silently implementing Phase 8 result-version UX inside Phase 6
- silently implementing Phase 9 rule management inside Phase 6

## 15. Recommended Implementation Starting Point

To keep the implementation grounded in the actual completed work:

- use `.worktrees/phase-5-edge-simulator-result-ingestion` as the baseline branch/worktree for Phase 6 development
- carry forward the cumulative Phase 1-5 docs and tests from that tree
- replace the existing Phase 5 `/realtime` verification surface with the Phase 6 dashboard rather than creating a second competing route
- add a dedicated realtime aggregation boundary instead of teaching the frontend to orchestrate Phase 3-5 APIs directly
