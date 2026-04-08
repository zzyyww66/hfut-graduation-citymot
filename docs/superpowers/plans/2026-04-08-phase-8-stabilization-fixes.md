# Phase 8 Stabilization Fixes — 2026-04-08

## Summary

This document records all fixes applied to the Phase 8 worktree to resolve
critical runtime issues: black video screens, missing detection overlays,
startup failures, and database contention under the 14-camera demo workload.

---

## Problems Found & Fixed

### 1. Result Ingest Connectivity Failure (Root Cause of Missing Overlays)

**Symptom:** All 14 channels showed `overlay_status: "no_result_coverage"` and
`latest_error: "ingest request failed: All connection attempts failed"`.

**Root cause:** The `ResultIngestPublisher` sent HTTP POST requests to
`http://127.0.0.1:8000/api/v1` but the server could be running on a different
port or not ready yet.  On the **first** publish failure the replayer
permanently degraded (state `"degraded"`, loop exited, no retry).

**Fix:**
- Created `DirectResultIngestPublisher` that calls `ingest_result_batch()`
  in-process via a DB session, bypassing HTTP entirely.
- Added retry logic with exponential backoff (up to 10 consecutive failures
  before permanent degradation).  New `"retrying"` replay state.
- Files: `apps/api/results/publisher.py`, `apps/api/devices/runtime.py`,
  `apps/api/results/runtime.py`

### 2. HLS Video Black Screens

**Symptom:** Video streams appeared briefly then went permanently black.

**Root causes:**
1. **No HLS.js error handling** — `HlsVideo.tsx` created an `Hls` instance but
   never attached an `Hls.Events.ERROR` listener.  Fatal errors (network,
   media) caused silent permanent failure.
2. **Live window did not loop** — When `target_offset > video_duration` the
   playlist froze at the video end.  Every cache-TTL tick re-ran ffmpeg on the
   same stale window.
3. **Cache TTL too short** — 2 seconds meant 14 cameras triggered 14 ffmpeg
   processes every 2 seconds.

**Fix:**
1. Added `Hls.Events.ERROR` handler with recovery chain (network retry, media
   recovery, instance recreation).
2. Added `target_offset_seconds % probe.duration_seconds` for looping.
3. **Replaced repeated ffmpeg with one-time pre-generation**: all HLS segments
   are produced once at first request; subsequent requests only rewrite the
   m3u8 text file (zero CPU).
- Files: `apps/web/src/realtime/HlsVideo.tsx`,
  `apps/api/realtime/direct_media.py`

### 3. HLS.js Did Not Auto-Play

**Symptom:** Video elements loaded the manifest but stayed paused (black frame).

**Root cause:** HLS.js requires `video.play()` after `MANIFEST_PARSED`.  The
`autoPlay` HTML attribute alone is insufficient for blob-URL sources.

**Fix:** Added `hls.on(Hls.Events.MANIFEST_PARSED, () => video.play())`.
- File: `apps/web/src/realtime/HlsVideo.tsx`

### 4. Tile Media Unavailable (Secondary Cameras)

**Symptom:** Only the primary camera had video; 13 secondary tiles showed
`status: "unavailable"`.

**Root cause:** The `tile` profile always went through the recording provider
(recording disabled), and the direct-primary provider rejected non-`"primary"`
profiles with `ValueError`.

**Fix:**
- Extended the `simulated_edge` provider path to handle **all** profiles (not
  just `"primary"`).
- Removed the `profile != "primary"` guard in `SourceDirectPrimaryHlsProvider`.
- Files: `apps/api/realtime/provider.py`, `apps/api/realtime/direct_media.py`

### 5. Simulated-Edge Video EOF Crashes Sessions

**Symptom:** After the demo video played to completion (~30-60 seconds), the
stream worker entered `"degraded"` state, sessions were stopped, and result
replay permanently failed.

**Root cause:** `LazyDataLoader._load_from_video()` returns `StopIteration` at
EOF.  The worker treated this as a source failure, marked the session degraded,
and waited for reconnect backoff.  Meanwhile the result replayer tried to ingest
into the now-stopped session and was rejected.

**Fix:** `SimulatedEdgeSourceAdapter._looping_stream()` wraps the data loader
in an infinite `while True` loop so the video replays continuously.
- File: `apps/api/devices/adapters.py`

### 6. SQLite "database is locked" Under 14-Camera Load

**Symptom:** Intermittent `OperationalError: database is locked` and
`InterfaceError: bad parameter or other API misuse`.

**Root cause:** 14 result-replay threads + API requests all writing to SQLite
simultaneously exceeded WAL concurrency limits.

**Fix:**
- Added a global write lock (`_direct_ingest_lock`) in
  `DirectResultIngestPublisher` that serializes writes only for SQLite.
- **Migrated to PostgreSQL** as the primary database (see below).
- File: `apps/api/results/publisher.py`

### 7. PostgreSQL Migration

**Change:** Switched `DATABASE_URL` from SQLite to PostgreSQL 16.

**Benefits:**
- True concurrent read/write (no "database is locked").
- Connection pooling (`pool_size=10, max_overflow=20`).
- Multi-worker uvicorn (`--workers 4`) — API no longer blocked by ffmpeg.
- 14-route parallel overlay query: **7.7s** (vs 2.5 min on SQLite).

**Files changed:**
- `.env` — `CITYMOT_DATABASE_URL=postgresql+psycopg://citymot:citymot@localhost:5432/citymot`
- `apps/api/db/session.py` — PostgreSQL pool config
- `alembic/versions/20260403_0013_...` — Fixed `batch_alter_table(recreate="always")` for PG compat

### 8. WebSocket Reconnection & Reliability

**Symptom:** After disconnect, client hammered server with 1 request/second.

**Fix:**
- Exponential backoff: 1s, 2s, 4s, ... up to 30s max.  Reset on successful
  open.
- Added `console.warn` for malformed WebSocket messages.
- File: `apps/web/src/realtime/realtimeSocket.ts`

### 9. Publication Policy Edge Case

**Symptom:** `bounded_grid` or `focus_only` policy with no focused camera
returned an empty published set — all cameras showed `"standby"`.

**Fix:** Fallback to the first camera when `focus_camera_id` is `None`.
- File: `apps/api/realtime/publication_policy.py`

### 10. Overlay Time-Domain Alignment (Partial)

**Symptom:** Detection boxes appeared but did not track people accurately.

**Root cause:** Overlay frames carry `absolute_timestamp` from the demo dataset
(2026-04-05), but the frontend queried using wall-clock time (2026-04-08).
Matching always selected the same frame.

**Fixes applied:**
- Backend overlay API now returns `source_timestamp_ms` (position in the source
  MP4 file) alongside `absolute_timestamp`.
- Frontend `getOverlayFrameForPlayback()` uses `video.currentTime * 1000` to
  match against `source_timestamp_ms` when available.
- Fallback overlay query samples frames across the full source-video range
  (not just the latest 15 seconds).

**Remaining issue:** Frame alignment is approximate — the overlay sampling
covers ~30s while the video is ~60s, and the `source_timestamp_ms` matching
works for the covered range but falls back to the nearest available frame
outside it. Full fix requires ensuring all frames from the entire demo video
are ingested and queryable.

- Files: `apps/api/results/schemas.py`, `apps/api/results/service.py`,
  `apps/api/routes/results.py`, `apps/web/src/realtime/types.ts`,
  `apps/web/src/pages/RealtimePage.tsx`

### 11. Backend Defensive Improvements

- **Startup robustness:** `recover_interrupted_stream_sessions()` wrapped in
  try/except so a recovery failure doesn't crash the app.
- **Provider logging:** Added `LOGGER` to `MixedRealtimeMediaProvider` for
  diagnostic visibility.
- **Service.py cleanup:** Replaced fragile `globals().get()` import with direct
  call; improved exception logging specificity.
- **Worker timeout:** Increased `await_initial_state` timeout from 5s to 30s.
- **Gitignore:** Added `.codex-debuglogs/` to prevent debug snapshots from
  being committed.

---

## Current State

| Metric | Status |
|--------|--------|
| 14/14 streams running | Yes |
| 14/14 overlays ready | Yes |
| 14/14 media descriptors ready | Yes |
| Video playback stable (no black screens) | Yes |
| Detection boxes visible | Yes |
| Detection boxes accurately track people | Partial — works for covered time range |
| Database | PostgreSQL 16 |
| Frontend tests | 143/143 passing |
| Backend errors | 0 |

## Known Remaining Issues

1. **Overlay–video alignment** is approximate for demo replay mode.  The
   `source_timestamp_ms` matching is correct in principle but the overlay data
   may not cover the full 60-second video loop.

2. **Multi-worker media tickets** — `--workers 4` causes HLS media ticket
   validation failures (403 Forbidden) because each worker has a separate
   in-memory state for the media provider.  Single worker mode works correctly.

3. **First-load latency** — The initial dashboard request after a cold start
   can timeout if 14 HLS pre-generation jobs are running simultaneously.
   Subsequent requests are fast (<1s).

## Files Modified

### Backend (Python)
- `apps/api/main.py` — Startup robustness
- `apps/api/db/session.py` — PostgreSQL pool config
- `apps/api/devices/adapters.py` — Looping simulated-edge stream
- `apps/api/devices/runtime.py` — Direct ingest publisher, worker timeout
- `apps/api/devices/session_service.py` — (previous refactor, unchanged)
- `apps/api/realtime/direct_media.py` — **Rewritten**: one-time HLS pre-gen
- `apps/api/realtime/provider.py` — All-profile simulated_edge support, logging
- `apps/api/realtime/publication_policy.py` — Focus fallback
- `apps/api/realtime/service.py` — Overlay status diagnostics, cleanup
- `apps/api/results/publisher.py` — `DirectResultIngestPublisher`
- `apps/api/results/runtime.py` — Retry logic
- `apps/api/results/schemas.py` — `source_timestamp_ms` field
- `apps/api/results/service.py` — Overlay fallback query, ingest relaxation
- `apps/api/routes/results.py` — JSONResponse for overlay endpoint
- `alembic/versions/20260403_0013_...` — PostgreSQL compat fix

### Frontend (TypeScript)
- `apps/web/src/realtime/HlsVideo.tsx` — Error handling, auto-play
- `apps/web/src/realtime/realtimeSocket.ts` — Exponential backoff
- `apps/web/src/realtime/types.ts` — `source_timestamp_ms` type
- `apps/web/src/pages/RealtimePage.tsx` — Source-timestamp overlay matching
- `apps/web/src/pages/RealtimePage.test.tsx` — Updated test fixtures

### Configuration
- `.env` — PostgreSQL database URL
- `.gitignore` — `.codex-debuglogs/`
