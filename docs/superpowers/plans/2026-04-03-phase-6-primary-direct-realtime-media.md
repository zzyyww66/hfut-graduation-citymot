# Primary Direct Realtime Media Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a faster source-backed HLS path for the focused `/realtime` primary camera while keeping recording-backed tiles, preserving Phase 4 JPEG recording, and falling back safely to the current provider.

**Architecture:** Refine the realtime media provider contract so callers request one concrete profile at a time. Keep `RecordingSegmentHlsProvider` for `tile` and fallback behavior, add `SourceDirectPrimaryHlsProvider` for `file` and `simulated_edge` primary playback, and expose both through one mixed provider accessor without changing dashboard or media-route contracts.

**Tech Stack:** Python 3.11, FastAPI service layer, SQLAlchemy ORM, OpenCV, ffmpeg, pytest

---

## Scope Contract

**Source spec:** `docs/superpowers/specs/2026-04-03-phase-6-primary-direct-realtime-media-design.md`

**Target slice:** Phase 6 realtime media for the focused `/realtime` primary camera only, using a direct source-backed HLS provider for `file` and `simulated_edge` inputs while leaving tiles and recorded history on the current recording-backed path.

**Locked requirements:**

- `add a dedicated primary-video realtime provider for /realtime`
- `keep tile media on the current recording-segment-backed HLS path`
- `support file and simulated_edge sources only`
- `preserve current REST, websocket, ticket, and HLS route contracts`
- `preserve Phase 4 JPEG recording for history, export, and re-analysis`
- `add fallback so the primary path degrades back to the current provider instead of failing closed`
- `tile always uses the current RecordingSegmentHlsProvider`
- `primary uses a new direct-primary provider when:`
- `the requested camera is the current focus camera`
- `the source type is file or simulated_edge`
- `the direct-primary feature flag is enabled`
- `primary falls back to RecordingSegmentHlsProvider when the direct-primary provider is unavailable, unsupported, or degraded`
- `treat StreamSession.started_at as replay zero`
- `compute target_offset_seconds = now - started_at`
- `clamp the offset to the valid source range`
- `build the HLS live window around the current offset`
- `generate index.m3u8`
- `generate short transport segments for the current live window`
- `omit #EXT-X-ENDLIST so the browser continues treating the playlist as live-like`

**Locked non-goals:**

- `replacing Phase 4 recording storage`
- `changing history playback or export contracts`
- `adding RTSP direct-primary support`
- `changing frontend playback contracts or player choice`
- `turning this work into a general low-latency media rewrite for all 14 channels`
- `rewriting all 14 channels to use the new path in this task`
- `replacing Phase 4 JPEG recording as part of this task`
- `changing history playback to depend on the new direct-primary assets`
- `adding RTSP support to the direct-primary provider in this task`
- `changing frontend route contracts to special-case direct-primary playback`
- `silently removing fallback to the current recording-backed provider`

## File Structure

- Modify: `apps/api/settings.py`
  - Add the `CITYMOT_REALTIME_PRIMARY_DIRECT_ENABLED` feature flag with a default of `True`.
- Modify: `apps/api/realtime/provider.py`
  - Extend the provider protocol to be profile-scoped.
  - Add `MixedRealtimeMediaProvider`.
  - Keep `get_realtime_media_provider()` as the single accessor used by services and routes.
- Modify: `apps/api/realtime/media.py`
  - Refactor `RecordingSegmentHlsProvider` so one `materialize(...)` call produces exactly one requested profile.
  - Keep the current JPEG-recording-backed HLS implementation unchanged for `tile` and fallback.
- Create: `apps/api/realtime/direct_media.py`
  - Implement `SourceDirectPrimaryHlsProvider` for `file` and `simulated_edge` sources.
  - Probe source duration/FPS from the normalized source path.
  - Generate rolling primary HLS assets under a dedicated direct-media subdirectory.
- Modify: `apps/api/realtime/service.py`
  - Pass the requested profile into `materialize(...)`.
  - Continue using the provider accessor for dashboard descriptors and media-route asset resolution.
- Modify: `tests/system/test_realtime_media.py`
  - Add profile-scoped provider tests.
  - Add direct-primary provider tests.
  - Add mixed-provider fallback tests.
- Modify: `tests/system/test_realtime_runtime.py`
  - Update the dashboard accessor test to assert profile-scoped calls.

### Task 1: Refactor the Realtime Provider Contract to be Profile-Scoped

**Files:**
- Modify: `apps/api/realtime/provider.py`
- Modify: `apps/api/realtime/media.py`
- Modify: `apps/api/realtime/service.py`
- Modify: `tests/system/test_realtime_media.py`
- Modify: `tests/system/test_realtime_runtime.py`

- [ ] **Step 1: Write the failing tests for the new profile-scoped contract**

Add one new provider test in `tests/system/test_realtime_media.py` and update the dashboard stub test in `tests/system/test_realtime_runtime.py`.

```python
def test_recording_segment_hls_provider_materializes_requested_profile_only(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    build_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id, camera_slug = _seed_realtime_media_camera(tmp_path)

    from apps.api.realtime.media import RecordingSegmentHlsProvider

    provider = RecordingSegmentHlsProvider()
    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        assert camera is not None
        media_state = provider.materialize(
            session,
            camera_id=camera.id,
            camera_slug=camera.slug,
            stream_session_id=stream_session_id,
            profile="primary",
        )

    stream_root = tmp_path / "hls" / camera_slug / str(stream_session_id)
    assert set(media_state.profiles) == {"primary"}
    assert media_state.profiles["primary"].status == "ready"
    assert (stream_root / "primary" / "index.m3u8").exists()
    assert not (stream_root / "tile" / "index.m3u8").exists()
```

```python
def test_realtime_dashboard_uses_media_provider_accessor(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)

    from apps.api.realtime.media import RealtimeHlsProfileState, RealtimeHlsSessionState

    calls: list[tuple[int, str, int | None, str]] = []

    class StubProvider:
        def materialize(
            self,
            _db: object,
            *,
            camera_id: int,
            camera_slug: str,
            stream_session_id: int | None,
            profile: str,
        ) -> RealtimeHlsSessionState:
            calls.append((camera_id, camera_slug, stream_session_id, profile))
            return RealtimeHlsSessionState(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                stream_root=None,
                profiles={
                    profile: RealtimeHlsProfileState(
                        profile=profile,
                        status="ready",
                        playlist_path=tmp_path / f"{camera_slug}-{profile}.m3u8",
                        asset_names=(),
                    )
                },
                latest_segment_end=None,
                error=None,
            )

    monkeypatch.setattr(
        "apps.api.realtime.service.get_realtime_media_provider",
        lambda: StubProvider(),
    )

    response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert response.status_code == 200
    assert {camera_id for camera_id, _camera_slug, _stream_session_id, _profile in calls} == set(camera_ids)
    assert {profile for _camera_id, _camera_slug, _stream_session_id, profile in calls} == {"primary", "tile"}
    assert all(item["status"] == "ready" for item in response.json()["media"])
```

- [ ] **Step 2: Run the targeted tests and verify they fail for the current contract**

Run:

```bash
uv run pytest tests/system/test_realtime_media.py::test_recording_segment_hls_provider_materializes_requested_profile_only -v
uv run pytest tests/system/test_realtime_runtime.py::test_realtime_dashboard_uses_media_provider_accessor -v
```

Expected:

```text
FAIL tests/system/test_realtime_media.py::test_recording_segment_hls_provider_materializes_requested_profile_only - TypeError: materialize() got an unexpected keyword argument 'profile'
FAIL tests/system/test_realtime_runtime.py::test_realtime_dashboard_uses_media_provider_accessor - TypeError: StubProvider.materialize() missing 1 required keyword-only argument: 'profile'
```

- [ ] **Step 3: Implement the minimal profile-scoped provider contract**

Update `apps/api/realtime/provider.py` so the protocol is explicitly profile-scoped.

```python
class RealtimeMediaProvider(Protocol):
    def materialize(
        self,
        db: Session,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        profile: str,
    ) -> RealtimeHlsSessionState: ...

    def resolve_asset_path(
        self,
        db: Session,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        profile: str,
        asset_name: str,
    ) -> Path: ...
```

Update `apps/api/realtime/service.py` to pass the requested profile into `materialize(...)`.

```python
for channel in channels:
    profile = "primary" if channel.camera_id == focus_camera_id else "tile"
    status = "unavailable"
    if channel.active_stream_session_id is not None:
        try:
            media_state = media_provider.materialize(
                db,
                camera_id=channel.camera_id,
                camera_slug=channel.camera_slug,
                stream_session_id=channel.active_stream_session_id,
                profile=profile,
            )
        except Exception:
            LOGGER.exception(
                "Failed to refresh realtime media for camera %s stream session %s",
                channel.camera_id,
                channel.active_stream_session_id,
            )
            status = "degraded"
        else:
            status = media_state.profiles[profile].status
```

Update `apps/api/realtime/media.py` so `RecordingSegmentHlsProvider` materializes only one requested profile and `resolve_asset_path(...)` uses the same scoped call.

```python
def materialize(
    self,
    db: Session,
    *,
    camera_id: int,
    camera_slug: str,
    stream_session_id: int | None,
    profile: str,
) -> RealtimeHlsSessionState:
    if profile not in HLS_MEDIA_PROFILES:
        raise ValueError(f"Unsupported realtime media profile: {profile}")
    if stream_session_id is None:
        return self._empty_state(
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=None,
            requested_profile=profile,
            status="unavailable",
            error="No active stream session is available for realtime media",
        )

    profile_root = stream_root / profile
    try:
        profile_state = self._materialize_profile(
            profile_root=profile_root,
            profile=profile,
            output_segments=output_segments,
        )
    except (OSError, RuntimeError) as error:
        LOGGER.exception(
            "Failed to materialize realtime %s HLS for camera %s stream session %s",
            profile,
            camera_id,
            stream_session_id,
        )
        profile_state = RealtimeHlsProfileState(
            profile=profile,
            status="degraded",
            playlist_path=profile_root / "index.m3u8",
            asset_names=(),
            error=str(error),
        )

    return RealtimeHlsSessionState(
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        stream_root=stream_root,
        profiles={profile: profile_state},
        latest_segment_end=latest_segment_end,
        error=profile_state.error,
    )
```

```python
def resolve_asset_path(
    self,
    db: Session,
    *,
    camera_id: int,
    camera_slug: str,
    stream_session_id: int | None,
    profile: str,
    asset_name: str,
) -> Path:
    media_state = self.materialize(
        db,
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        profile=profile,
    )
    profile_state = media_state.profiles.get(profile)
    if profile_state is None:
        raise ValueError(f"Realtime media is not ready for camera {camera_id} profile {profile}")
    if asset_name == "index.m3u8":
        candidate = profile_state.playlist_path
    else:
        if asset_name not in profile_state.asset_names:
            raise ValueError(f"Realtime media asset {asset_name} does not exist")
        candidate = profile_state.playlist_path.parent / asset_name
    if not candidate.exists() or not candidate.is_file():
        raise ValueError(f"Realtime media asset {asset_name} does not exist")
    return candidate
```

- [ ] **Step 4: Run the targeted tests and verify they pass**

Run:

```bash
uv run pytest tests/system/test_realtime_media.py::test_recording_segment_hls_provider_materializes_requested_profile_only -v
uv run pytest tests/system/test_realtime_runtime.py::test_realtime_dashboard_uses_media_provider_accessor -v
```

Expected:

```text
PASS tests/system/test_realtime_media.py::test_recording_segment_hls_provider_materializes_requested_profile_only
PASS tests/system/test_realtime_runtime.py::test_realtime_dashboard_uses_media_provider_accessor
```

- [ ] **Step 5: Commit the contract refactor**

```bash
git add apps/api/realtime/provider.py apps/api/realtime/media.py apps/api/realtime/service.py tests/system/test_realtime_media.py tests/system/test_realtime_runtime.py
git commit -m "refactor: scope realtime media materialization by profile"
```

### Task 2: Implement the Source-Backed Primary HLS Provider

**Files:**
- Create: `apps/api/realtime/direct_media.py`
- Modify: `tests/system/test_realtime_media.py`

- [ ] **Step 1: Write the failing direct-provider tests**

Add a local MP4 helper and two tests to `tests/system/test_realtime_media.py`.

```python
def _write_source_video(
    path: Path,
    *,
    fps: float,
    frame_count: int,
    size: tuple[int, int] = (64, 36),
) -> None:
    writer = cv2.VideoWriter(
        str(path),
        cv2.VideoWriter_fourcc(*"mp4v"),
        fps,
        size,
    )
    assert writer.isOpened(), f"Failed to open video writer for {path}"
    for frame_index in range(frame_count):
        frame = np.full((size[1], size[0], 3), 24 + frame_index, dtype=np.uint8)
        writer.write(frame)
    writer.release()
```

```python
def test_source_direct_primary_hls_provider_materializes_live_like_primary_playlist(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_SEGMENT_SECONDS", "1")
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_PLAYLIST_LENGTH", "3")
    build_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id, camera_slug = _seed_realtime_media_camera(tmp_path)

    source_path = tmp_path / "source-primary.mp4"
    _write_source_video(source_path, fps=12.0, frame_count=48)

    with SessionLocal() as session:
        stream_session = session.get(StreamSession, stream_session_id)
        assert stream_session is not None
        stream_session.normalized_source = {
            "source_type": "file",
            "resolved_uri": str(source_path),
        }
        stream_session.started_at = datetime.now(UTC) - timedelta(seconds=2)
        session.add(stream_session)
        session.commit()

        from apps.api.realtime.direct_media import SourceDirectPrimaryHlsProvider

        provider = SourceDirectPrimaryHlsProvider()
        media_state = provider.materialize(
            session,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile="primary",
        )

    profile_state = media_state.profiles["primary"]
    assert profile_state.status == "ready"
    assert profile_state.playlist_path.exists()
    assert "#EXTM3U" in profile_state.playlist_path.read_text(encoding="utf-8")
    assert "#EXT-X-ENDLIST" not in profile_state.playlist_path.read_text(encoding="utf-8")
    assert profile_state.asset_names
    assert all(name.endswith(".ts") for name in profile_state.asset_names)
```

```python
def test_source_direct_primary_hls_provider_reports_degraded_when_source_missing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    build_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id, camera_slug = _seed_realtime_media_camera(tmp_path)

    with SessionLocal() as session:
        stream_session = session.get(StreamSession, stream_session_id)
        assert stream_session is not None
        stream_session.normalized_source = {
            "source_type": "file",
            "resolved_uri": str(tmp_path / "does-not-exist.mp4"),
        }
        session.add(stream_session)
        session.commit()

        from apps.api.realtime.direct_media import SourceDirectPrimaryHlsProvider

        provider = SourceDirectPrimaryHlsProvider()
        media_state = provider.materialize(
            session,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile="primary",
        )

    assert media_state.profiles["primary"].status == "degraded"
    assert "does-not-exist.mp4" in (media_state.profiles["primary"].error or "")
```

- [ ] **Step 2: Run the new direct-provider tests and verify they fail because the file does not exist**

Run:

```bash
uv run pytest tests/system/test_realtime_media.py -k "source_direct_primary_hls_provider" -v
```

Expected:

```text
FAIL tests/system/test_realtime_media.py::test_source_direct_primary_hls_provider_materializes_live_like_primary_playlist - ModuleNotFoundError: No module named 'apps.api.realtime.direct_media'
FAIL tests/system/test_realtime_media.py::test_source_direct_primary_hls_provider_reports_degraded_when_source_missing - ModuleNotFoundError: No module named 'apps.api.realtime.direct_media'
```

- [ ] **Step 3: Implement `SourceDirectPrimaryHlsProvider` in a new module**

Create `apps/api/realtime/direct_media.py`.

```python
from __future__ import annotations

import math
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import cv2
from sqlalchemy.orm import Session

from apps.api.db.models import StreamSession
from apps.api.realtime.media import RealtimeHlsProfileState, RealtimeHlsSessionState
from apps.api.settings import get_settings


@dataclass(frozen=True)
class _SourceVideoProbe:
    path: Path
    fps: float
    frame_count: int
    duration_seconds: float


@dataclass(frozen=True)
class _LiveWindow:
    start_seconds: float
    duration_seconds: float
    media_sequence: int


class SourceDirectPrimaryHlsProvider:
    def __init__(self, *, hls_root: Path | None = None) -> None:
        settings = get_settings()
        self._hls_root = (hls_root or settings.realtime_hls_root).resolve()
        self._segment_seconds = settings.realtime_hls_segment_seconds
        self._playlist_length = settings.realtime_hls_playlist_length
        self._primary_width = settings.realtime_hls_primary_width
        self._primary_height = settings.realtime_hls_primary_height
        self._cache_ttl_seconds = max(float(self._segment_seconds), 1.0)

    def materialize(
        self,
        db: Session,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        profile: str,
    ) -> RealtimeHlsSessionState:
        if profile != "primary":
            raise ValueError(f"Unsupported direct realtime media profile: {profile}")
        if stream_session_id is None:
            return self._empty_state(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=None,
                status="unavailable",
                error="No active stream session is available for realtime media",
            )

        stream_session = db.get(StreamSession, stream_session_id)
        if stream_session is None:
            return self._empty_state(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                status="degraded",
                error=f"Stream session {stream_session_id} does not exist",
            )

        try:
            source_path = self._resolve_source_path(stream_session)
            probe = self._probe_source_video(source_path)
            window = self._compute_live_window(probe=probe, started_at=stream_session.started_at)
            profile_root = self._hls_root / "_direct" / camera_slug / str(stream_session_id) / "primary"
            playlist_path = self._materialize_playlist(profile_root=profile_root, probe=probe, window=window)
        except (OSError, RuntimeError, ValueError) as error:
            return self._empty_state(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                status="degraded",
                error=str(error),
            )

        asset_names = tuple(sorted(path.name for path in playlist_path.parent.glob("segment-*.ts")))
        latest_segment_end = self._normalize_utc(stream_session.started_at) + timedelta(seconds=window.start_seconds + window.duration_seconds)
        return RealtimeHlsSessionState(
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            stream_root=playlist_path.parent.parent,
            profiles={
                "primary": RealtimeHlsProfileState(
                    profile="primary",
                    status="ready",
                    playlist_path=playlist_path,
                    asset_names=asset_names,
                )
            },
            latest_segment_end=latest_segment_end,
            error=None,
        )

    def resolve_asset_path(
        self,
        db: Session,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        profile: str,
        asset_name: str,
    ) -> Path:
        media_state = self.materialize(
            db,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile=profile,
        )
        profile_state = media_state.profiles["primary"]
        if profile_state.status != "ready":
            raise RuntimeError(profile_state.error or f"Realtime media is degraded for camera {camera_id} profile {profile}")
        candidate = profile_state.playlist_path if asset_name == "index.m3u8" else profile_state.playlist_path.parent / asset_name
        if not candidate.exists() or not candidate.is_file():
            raise ValueError(f"Realtime media asset {asset_name} does not exist")
        return candidate

    def _resolve_source_path(self, stream_session: StreamSession) -> Path:
        normalized_source = dict(stream_session.normalized_source or {})
        source_type = str(normalized_source.get("source_type", ""))
        if source_type not in {"file", "simulated_edge"}:
            raise ValueError(f"Direct primary media does not support source type {source_type!r}")
        resolved_uri = normalized_source.get("resolved_uri")
        if not isinstance(resolved_uri, str) or not resolved_uri.strip():
            raise ValueError("Direct primary media requires a normalized source path")
        source_path = Path(resolved_uri).expanduser().resolve(strict=False)
        if not source_path.exists():
            raise OSError(f"Direct primary media source does not exist: {source_path}")
        return source_path

    def _probe_source_video(self, source_path: Path) -> _SourceVideoProbe:
        capture = cv2.VideoCapture(str(source_path))
        if not capture.isOpened():
            raise OSError(f"Direct primary media could not open source video: {source_path}")
        fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0)
        frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        capture.release()
        normalized_fps = fps if fps > 0 else 30.0
        normalized_frame_count = frame_count if frame_count > 0 else int(normalized_fps * self._playlist_length * self._segment_seconds)
        duration_seconds = max(normalized_frame_count / normalized_fps, float(self._segment_seconds))
        return _SourceVideoProbe(
            path=source_path,
            fps=normalized_fps,
            frame_count=normalized_frame_count,
            duration_seconds=duration_seconds,
        )

    def _compute_live_window(self, *, probe: _SourceVideoProbe, started_at: datetime) -> _LiveWindow:
        target_offset_seconds = max((self._utcnow() - self._normalize_utc(started_at)).total_seconds(), 0.0)
        clamped_offset_seconds = min(target_offset_seconds, max(probe.duration_seconds - 0.001, 0.0))
        window_duration = min(float(self._segment_seconds * self._playlist_length), probe.duration_seconds)
        start_seconds = max(0.0, clamped_offset_seconds - max(window_duration - self._segment_seconds, 0.0))
        media_sequence = max(int(math.floor(start_seconds / self._segment_seconds)), 0)
        return _LiveWindow(
            start_seconds=start_seconds,
            duration_seconds=max(window_duration, float(self._segment_seconds)),
            media_sequence=media_sequence,
        )

    def _materialize_playlist(
        self,
        *,
        profile_root: Path,
        probe: _SourceVideoProbe,
        window: _LiveWindow,
    ) -> Path:
        playlist_path = profile_root / "index.m3u8"
        if playlist_path.exists():
            age_seconds = self._utcnow().timestamp() - playlist_path.stat().st_mtime
            if age_seconds < self._cache_ttl_seconds:
                return playlist_path

        profile_root.mkdir(parents=True, exist_ok=True)
        command = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            f"{window.start_seconds:.6f}",
            "-i",
            str(probe.path),
            "-t",
            f"{window.duration_seconds:.6f}",
            "-vf",
            (
                f"scale={self._primary_width}:{self._primary_height}:force_original_aspect_ratio=decrease,"
                f"pad={self._primary_width}:{self._primary_height}:(ow-iw)/2:(oh-ih)/2:black"
            ),
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-start_number",
            str(window.media_sequence),
            "-hls_time",
            str(self._segment_seconds),
            "-hls_list_size",
            str(self._playlist_length),
            "-hls_flags",
            "delete_segments+omit_endlist",
            "-hls_segment_filename",
            str(profile_root / "segment-%06d.ts"),
            str(playlist_path),
        ]
        completed = subprocess.run(command, check=False, capture_output=True, text=True)
        if completed.returncode != 0:
            raise RuntimeError(completed.stderr.strip() or completed.stdout.strip() or "ffmpeg failed while building direct primary HLS")
        return playlist_path

    def _empty_state(
        self,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        status: str,
        error: str,
    ) -> RealtimeHlsSessionState:
        stream_root = None if stream_session_id is None else self._hls_root / "_direct" / camera_slug / str(stream_session_id)
        return RealtimeHlsSessionState(
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            stream_root=stream_root,
            profiles={
                "primary": RealtimeHlsProfileState(
                    profile="primary",
                    status=status,
                    playlist_path=(stream_root or self._hls_root / "_direct" / camera_slug / "missing-session") / "primary" / "index.m3u8",
                    asset_names=(),
                    error=error,
                )
            },
            latest_segment_end=None,
            error=error,
        )

    def _normalize_utc(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    def _utcnow(self) -> datetime:
        return datetime.now(UTC)
```

- [ ] **Step 4: Run the direct-provider tests and verify they pass**

Run:

```bash
uv run pytest tests/system/test_realtime_media.py -k "source_direct_primary_hls_provider" -v
```

Expected:

```text
PASS tests/system/test_realtime_media.py::test_source_direct_primary_hls_provider_materializes_live_like_primary_playlist
PASS tests/system/test_realtime_media.py::test_source_direct_primary_hls_provider_reports_degraded_when_source_missing
```

- [ ] **Step 5: Commit the direct-provider implementation**

```bash
git add apps/api/realtime/direct_media.py tests/system/test_realtime_media.py
git commit -m "feat: add source-backed primary realtime provider"
```

### Task 3: Add the Mixed Provider, Feature Flag, and Fallback Rules

**Files:**
- Modify: `apps/api/settings.py`
- Modify: `apps/api/realtime/provider.py`
- Modify: `tests/system/test_realtime_media.py`

- [ ] **Step 1: Write the failing mixed-provider routing and fallback tests**

Add two tests to `tests/system/test_realtime_media.py`.

```python
def test_mixed_realtime_media_provider_prefers_direct_primary_for_eligible_sources(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_PRIMARY_DIRECT_ENABLED", "true")
    build_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id, camera_slug = _seed_realtime_media_camera(tmp_path)

    calls: list[tuple[str, str]] = []

    from apps.api.realtime.media import RealtimeHlsProfileState, RealtimeHlsSessionState

    class StubRecordingProvider:
        def materialize(self, _db: object, *, camera_id: int, camera_slug: str, stream_session_id: int | None, profile: str) -> RealtimeHlsSessionState:
            calls.append(("recording", profile))
            return RealtimeHlsSessionState(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                stream_root=None,
                profiles={profile: RealtimeHlsProfileState(profile=profile, status="ready", playlist_path=tmp_path / "recording.m3u8", asset_names=())},
                latest_segment_end=None,
                error=None,
            )

    class StubDirectProvider:
        def materialize(self, _db: object, *, camera_id: int, camera_slug: str, stream_session_id: int | None, profile: str) -> RealtimeHlsSessionState:
            calls.append(("direct", profile))
            return RealtimeHlsSessionState(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                stream_root=None,
                profiles={profile: RealtimeHlsProfileState(profile=profile, status="ready", playlist_path=tmp_path / "direct.m3u8", asset_names=())},
                latest_segment_end=None,
                error=None,
            )

    from apps.api.realtime.provider import MixedRealtimeMediaProvider

    provider = MixedRealtimeMediaProvider(
        recording_provider=StubRecordingProvider(),
        direct_primary_provider=StubDirectProvider(),
    )
    with SessionLocal() as session:
        media_state = provider.materialize(
            session,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile="primary",
        )

    assert media_state.profiles["primary"].playlist_path == tmp_path / "direct.m3u8"
    assert calls == [("direct", "primary")]
```

```python
def test_mixed_realtime_media_provider_falls_back_to_recording_when_direct_primary_degrades(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_PRIMARY_DIRECT_ENABLED", "true")
    build_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id, camera_slug = _seed_realtime_media_camera(tmp_path)

    calls: list[tuple[str, str]] = []

    from apps.api.realtime.media import RealtimeHlsProfileState, RealtimeHlsSessionState

    class StubRecordingProvider:
        def materialize(self, _db: object, *, camera_id: int, camera_slug: str, stream_session_id: int | None, profile: str) -> RealtimeHlsSessionState:
            calls.append(("recording", profile))
            return RealtimeHlsSessionState(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                stream_root=None,
                profiles={profile: RealtimeHlsProfileState(profile=profile, status="ready", playlist_path=tmp_path / "recording.m3u8", asset_names=())},
                latest_segment_end=None,
                error=None,
            )

    class StubDirectProvider:
        def materialize(self, _db: object, *, camera_id: int, camera_slug: str, stream_session_id: int | None, profile: str) -> RealtimeHlsSessionState:
            calls.append(("direct", profile))
            return RealtimeHlsSessionState(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                stream_root=None,
                profiles={profile: RealtimeHlsProfileState(profile=profile, status="degraded", playlist_path=tmp_path / "direct.m3u8", asset_names=(), error="direct failed")},
                latest_segment_end=None,
                error="direct failed",
            )

    from apps.api.realtime.provider import MixedRealtimeMediaProvider

    provider = MixedRealtimeMediaProvider(
        recording_provider=StubRecordingProvider(),
        direct_primary_provider=StubDirectProvider(),
    )
    with SessionLocal() as session:
        media_state = provider.materialize(
            session,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile="primary",
        )

    assert media_state.profiles["primary"].playlist_path == tmp_path / "recording.m3u8"
    assert calls == [("direct", "primary"), ("recording", "primary")]
```

- [ ] **Step 2: Run the mixed-provider tests and verify they fail before the composition exists**

Run:

```bash
uv run pytest tests/system/test_realtime_media.py -k "mixed_realtime_media_provider" -v
```

Expected:

```text
FAIL tests/system/test_realtime_media.py::test_mixed_realtime_media_provider_prefers_direct_primary_for_eligible_sources - ImportError: cannot import name 'MixedRealtimeMediaProvider'
FAIL tests/system/test_realtime_media.py::test_mixed_realtime_media_provider_falls_back_to_recording_when_direct_primary_degrades - ImportError: cannot import name 'MixedRealtimeMediaProvider'
```

- [ ] **Step 3: Implement the feature flag and mixed provider accessor**

Add the settings flag in `apps/api/settings.py`.

```python
realtime_hls_root: Path = Field(default_factory=lambda: Path("runtime/hls"))
realtime_primary_direct_enabled: bool = True
realtime_ws_ticket_ttl_seconds: int = Field(default=DEFAULT_REALTIME_WS_TICKET_TTL_SECONDS, gt=0)
```

Implement `MixedRealtimeMediaProvider` in `apps/api/realtime/provider.py`.

```python
from apps.api.db.models import StreamSession
from apps.api.realtime.direct_media import SourceDirectPrimaryHlsProvider
from apps.api.realtime.media import RecordingSegmentHlsProvider, RealtimeHlsSessionState
from apps.api.settings import get_settings


class MixedRealtimeMediaProvider:
    def __init__(
        self,
        *,
        recording_provider: RealtimeMediaProvider | None = None,
        direct_primary_provider: RealtimeMediaProvider | None = None,
    ) -> None:
        self._recording_provider = recording_provider or RecordingSegmentHlsProvider()
        self._direct_primary_provider = direct_primary_provider or SourceDirectPrimaryHlsProvider()

    def materialize(
        self,
        db: Session,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        profile: str,
    ) -> RealtimeHlsSessionState:
        if self._should_use_direct_primary(db, stream_session_id=stream_session_id, profile=profile):
            direct_state = self._direct_primary_provider.materialize(
                db,
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                profile=profile,
            )
            direct_profile = direct_state.profiles.get(profile)
            if direct_profile is not None and direct_profile.status == "ready":
                return direct_state
        return self._recording_provider.materialize(
            db,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile=profile,
        )

    def resolve_asset_path(
        self,
        db: Session,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        profile: str,
        asset_name: str,
    ) -> Path:
        state = self.materialize(
            db,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile=profile,
        )
        profile_state = state.profiles[profile]
        candidate = profile_state.playlist_path if asset_name == "index.m3u8" else profile_state.playlist_path.parent / asset_name
        if not candidate.exists() or not candidate.is_file():
            raise ValueError(f"Realtime media asset {asset_name} does not exist")
        return candidate

    def _should_use_direct_primary(self, db: Session, *, stream_session_id: int | None, profile: str) -> bool:
        if profile != "primary":
            return False
        if stream_session_id is None:
            return False
        if not get_settings().realtime_primary_direct_enabled:
            return False
        stream_session = db.get(StreamSession, stream_session_id)
        if stream_session is None:
            return False
        normalized_source = dict(stream_session.normalized_source or {})
        return normalized_source.get("source_type") in {"file", "simulated_edge"}
```

Update the accessor to return the mixed provider.

```python
def get_realtime_media_provider() -> RealtimeMediaProvider:
    return MixedRealtimeMediaProvider()
```

- [ ] **Step 4: Run the mixed-provider tests and verify they pass**

Run:

```bash
uv run pytest tests/system/test_realtime_media.py -k "mixed_realtime_media_provider" -v
```

Expected:

```text
PASS tests/system/test_realtime_media.py::test_mixed_realtime_media_provider_prefers_direct_primary_for_eligible_sources
PASS tests/system/test_realtime_media.py::test_mixed_realtime_media_provider_falls_back_to_recording_when_direct_primary_degrades
```

- [ ] **Step 5: Commit the mixed-provider composition**

```bash
git add apps/api/settings.py apps/api/realtime/provider.py tests/system/test_realtime_media.py
git commit -m "feat: add mixed realtime media provider"
```

### Task 4: Verify Dashboard and Media-Route Integration End-to-End

**Files:**
- Modify: `tests/system/test_realtime_media.py`
- Modify: `tests/system/test_realtime_runtime.py`

- [ ] **Step 1: Add end-to-end integration tests for dashboard and asset resolution through the mixed provider**

Update `tests/system/test_realtime_runtime.py` so the dashboard accessor stub includes `profile`, and add one route-focused test in `tests/system/test_realtime_media.py` that asserts `resolve_asset_path(...)` follows the same provider path.

```python
def test_realtime_media_routes_resolve_primary_assets_through_mixed_provider(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    client, _headers = build_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id, camera_slug = _seed_realtime_media_camera(tmp_path)
    playlist_path = tmp_path / "provider" / "index.m3u8"
    segment_path = tmp_path / "provider" / "segment-000001.ts"
    playlist_path.parent.mkdir(parents=True, exist_ok=True)
    playlist_path.write_text("#EXTM3U\n#EXTINF:1.0,\nsegment-000001.ts\n", encoding="utf-8")
    segment_path.write_bytes(b"fake-segment")
    ticket = issue_media_ticket(
        user_id=1,
        camera_id=camera_id,
        profile="primary",
        stream_session_id=stream_session_id,
    )

    calls: list[tuple[int, str, int | None, str, str]] = []

    class StubProvider:
        def materialize(self, _db: object, *, camera_id: int, camera_slug: str, stream_session_id: int | None, profile: str):
            raise AssertionError("route resolution should use resolve_asset_path directly")

        def resolve_asset_path(
            self,
            _db: object,
            *,
            camera_id: int,
            camera_slug: str,
            stream_session_id: int | None,
            profile: str,
            asset_name: str,
        ) -> Path:
            calls.append((camera_id, camera_slug, stream_session_id, profile, asset_name))
            if asset_name == "index.m3u8":
                return playlist_path
            return segment_path

    monkeypatch.setattr(
        "apps.api.realtime.service.get_realtime_media_provider",
        lambda: StubProvider(),
    )

    playlist_response = client.get(
        f"/api/v1/realtime/media/cameras/{camera_id}/primary/index.m3u8",
        params={"ticket": ticket},
    )
    segment_response = client.get(
        f"/api/v1/realtime/media/cameras/{camera_id}/primary/{segment_path.name}",
        params={"ticket": ticket},
    )

    assert playlist_response.status_code == 200
    assert segment_response.status_code == 200
    assert calls == [
        (camera_id, camera_slug, stream_session_id, "primary", "index.m3u8"),
        (camera_id, camera_slug, stream_session_id, "primary", segment_path.name),
    ]
```

- [ ] **Step 2: Run the integration-focused realtime tests and verify the full slice passes**

Run:

```bash
uv run pytest tests/system/test_realtime_media.py -v
uv run pytest tests/system/test_realtime_runtime.py -v
uv run pytest tests/system/test_recording_runtime.py -v
```

Expected:

```text
PASS tests/system/test_realtime_media.py
PASS tests/system/test_realtime_runtime.py
PASS tests/system/test_recording_runtime.py
```

- [ ] **Step 3: Perform the manual `/realtime` smoke test with the local 14-camera demo**

Run:

```bash
uv run uvicorn apps.api.main:app --host 0.0.0.0 --port 8000
npm --prefix apps/web run dev -- --host 0.0.0.0 --port 5173
```

Then verify in a browser:

```text
1. Open http://localhost:5173/realtime
2. Focus demo-01 so it becomes the primary channel
3. Confirm the primary player keeps updating without the earlier 5-7 FPS feel
4. Confirm secondary tiles still render through the old path
5. Confirm swapping focus between eligible file-backed cameras keeps primary playback alive
```

In DevTools, measure actual frame delivery:

```js
const video = document.querySelector('[data-testid="realtime-primary-video"], .realtime-primary video, video');
let frames = 0;
let start;
function tick(now, metadata) {
  if (!start) start = now;
  frames += 1;
  if (now - start < 3000) {
    video.requestVideoFrameCallback(tick);
  } else {
    console.log({frames, seconds: (now - start) / 1000, approxFps: frames / ((now - start) / 1000)});
  }
}
video.requestVideoFrameCallback(tick);
```

Expected:

```text
The primary video is materially smoother than the old recording-backed path and no longer behaves like the earlier 5-7 FPS bottleneck.
```

- [ ] **Step 4: Commit the integration verification updates**

```bash
git add tests/system/test_realtime_media.py tests/system/test_realtime_runtime.py
git commit -m "fix: verify primary direct realtime media integration"
```
