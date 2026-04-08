from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urljoin

import cv2
import jwt
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from apps.api.db.models import Camera, RecordingSegment, StreamSession
from apps.api.db.session import SessionLocal
from apps.api.devices.runtime import reset_ingestion_runtime_manager
from apps.api.realtime.media import RealtimeHlsSessionState
from apps.api.realtime.tickets import issue_media_ticket
from apps.api.settings import get_settings
from tests.system.test_recordings_api import build_admin_client


@pytest.fixture(autouse=True)
def clear_settings_cache() -> None:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def restore_session_local_bind() -> None:
    original_bind = SessionLocal.kw.get("bind")
    yield
    SessionLocal.configure(bind=original_bind)


@pytest.fixture(autouse=True)
def reset_runtime_manager() -> None:
    reset_ingestion_runtime_manager()
    yield
    reset_ingestion_runtime_manager()


@pytest.fixture(autouse=True)
def clear_mixed_realtime_provider_pins() -> None:
    from apps.api.realtime.provider import MixedRealtimeMediaProvider

    pinned_state_cache = getattr(MixedRealtimeMediaProvider, "_pinned_state_cache", None)
    if pinned_state_cache is not None:
        pinned_state_cache.clear()
    yield
    pinned_state_cache = getattr(MixedRealtimeMediaProvider, "_pinned_state_cache", None)
    if pinned_state_cache is not None:
        pinned_state_cache.clear()


def _write_segment_frames(
    segment_dir: Path,
    *,
    camera_id: int,
    stream_session_id: int,
    segment_index: int = 0,
    start_timestamp: datetime,
    end_timestamp: datetime,
    status: str = "finalized",
    integrity_flag: str = "ok",
    frame_count: int = 4,
    fps: float = 2.0,
) -> None:
    segment_dir.mkdir(parents=True, exist_ok=True)
    for frame_index in range(frame_count):
        frame = np.full((36, 64, 3), 32 + (frame_index * 24), dtype=np.uint8)
        written = cv2.imwrite(str(segment_dir / f"frame-{frame_index:06d}.jpg"), frame)
        assert written is True

    metadata = {
        "camera_id": camera_id,
        "stream_session_id": stream_session_id,
        "segment_index": segment_index,
        "start_timestamp": start_timestamp.isoformat(),
        "end_timestamp": end_timestamp.isoformat(),
        "frame_count": frame_count,
        "fps": fps,
        "status": status,
        "integrity_flag": integrity_flag,
    }
    (segment_dir / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")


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


def _seed_realtime_media_camera(
    tmp_path: Path,
    *,
    status: str = "finalized",
    integrity_flag: str = "ok",
    frame_count: int = 4,
    fps: float = 2.0,
    duration_seconds: float = 2.0,
) -> tuple[int, int, str]:
    start_timestamp = datetime(2026, 3, 30, 8, 30, tzinfo=UTC)
    end_timestamp = start_timestamp + timedelta(seconds=duration_seconds)

    with SessionLocal() as session:
        camera = Camera(
            slug="hls-cam-01",
            name="HLS Camera 01",
            source_type="file",
            source_uri=str(tmp_path / "hls-cam-01.mp4"),
            status="running",
        )
        stream_session = StreamSession(
            camera=camera,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"source_type": "file", "resolved_uri": str(tmp_path / "hls-cam-01.mp4")},
            started_at=start_timestamp,
            last_heartbeat_at=start_timestamp + timedelta(seconds=1),
        )
        session.add_all([camera, stream_session])
        session.flush()

        segment_dir = (
            tmp_path
            / "recordings"
            / camera.slug
            / "2026/03/30/08"
            / str(stream_session.id)
            / "segment-000000"
        )
        _write_segment_frames(
            segment_dir,
            camera_id=camera.id,
            stream_session_id=stream_session.id,
            segment_index=0,
            start_timestamp=start_timestamp,
            end_timestamp=end_timestamp,
            status=status,
            integrity_flag=integrity_flag,
            frame_count=frame_count,
            fps=fps,
        )
        session.add(
            RecordingSegment(
                camera_id=camera.id,
                stream_session_id=stream_session.id,
                segment_index=0,
                start_timestamp=start_timestamp,
                end_timestamp=end_timestamp,
                local_path=str(segment_dir),
                container="jpeg_sequence",
                codec="jpeg",
                fps=fps,
                frame_count=frame_count,
                duration_seconds=duration_seconds,
                status=status,
                integrity_flag=integrity_flag,
            )
        )
        session.commit()
        return camera.id, stream_session.id, camera.slug


def _add_realtime_media_segment(
    tmp_path: Path,
    *,
    camera_id: int,
    stream_session_id: int,
    camera_slug: str,
    segment_index: int,
    start_timestamp: datetime,
    duration_seconds: float = 1.0,
    frame_count: int = 2,
    fps: float = 2.0,
    status: str = "finalized",
    integrity_flag: str = "ok",
) -> None:
    end_timestamp = start_timestamp + timedelta(seconds=duration_seconds)
    segment_dir = (
        tmp_path
        / "recordings"
        / camera_slug
        / start_timestamp.strftime("%Y/%m/%d/%H")
        / str(stream_session_id)
        / f"segment-{segment_index:06d}"
    )
    _write_segment_frames(
        segment_dir,
        camera_id=camera_id,
        stream_session_id=stream_session_id,
        segment_index=segment_index,
        start_timestamp=start_timestamp,
        end_timestamp=end_timestamp,
        status=status,
        integrity_flag=integrity_flag,
        frame_count=frame_count,
        fps=fps,
    )
    with SessionLocal() as session:
        session.add(
            RecordingSegment(
                camera_id=camera_id,
                stream_session_id=stream_session_id,
                segment_index=segment_index,
                start_timestamp=start_timestamp,
                end_timestamp=end_timestamp,
                local_path=str(segment_dir),
                container="jpeg_sequence",
                codec="jpeg",
                fps=fps,
                frame_count=frame_count,
                duration_seconds=duration_seconds,
                status=status,
                integrity_flag=integrity_flag,
            )
        )
        session.commit()


def _playlist_media_sequence(playlist_path: Path) -> int:
    for line in playlist_path.read_text(encoding="utf-8").splitlines():
        if line.startswith("#EXT-X-MEDIA-SEQUENCE:"):
            return int(line.split(":", 1)[1])
    raise AssertionError("playlist missing #EXT-X-MEDIA-SEQUENCE")


def _playlist_assets_from_response(response_text: str) -> list[str]:
    return [line for line in response_text.splitlines() if line and not line.startswith("#")]


def _playlist_target_duration(playlist_text: str) -> int:
    for line in playlist_text.splitlines():
        if line.startswith("#EXT-X-TARGETDURATION:"):
            return int(line.split(":", 1)[1])
    raise AssertionError("playlist missing #EXT-X-TARGETDURATION")


def _build_stub_media_state(
    tmp_path: Path,
    *,
    provider_name: str,
    camera_id: int,
    camera_slug: str,
    stream_session_id: int | None,
    profile: str,
    status: str = "ready",
    asset_names: tuple[str, ...] = ("segment-000001.ts",),
    provider_kind: str | None = None,
    error: str | None = None,
) -> RealtimeHlsSessionState:
    from apps.api.realtime.media import RealtimeHlsProfileState

    stream_session_fragment = "none" if stream_session_id is None else str(stream_session_id)
    stream_root = tmp_path / provider_name / camera_slug / stream_session_fragment
    playlist_path = stream_root / profile / "index.m3u8"
    profile_asset_names = asset_names if status == "ready" else ()

    if status == "ready":
        playlist_path.parent.mkdir(parents=True, exist_ok=True)
        playlist_lines = ["#EXTM3U"]
        for asset_name in asset_names:
            asset_path = playlist_path.parent / asset_name
            asset_path.write_bytes(f"{provider_name}:{asset_name}".encode("utf-8"))
            playlist_lines.extend(["#EXTINF:1.0,", asset_name])
        playlist_path.write_text("\n".join(playlist_lines) + "\n", encoding="utf-8")

    return RealtimeHlsSessionState(
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        stream_root=stream_root,
        profiles={
            profile: RealtimeHlsProfileState(
                profile=profile,
                status=status,
                playlist_path=playlist_path,
                asset_names=profile_asset_names,
                provider_kind=provider_kind,
                error=error,
            )
        },
        latest_segment_end=None,
        error=error,
    )


class _StubRealtimeProvider:
    def __init__(
        self,
        *,
        name: str,
        state: RealtimeHlsSessionState,
        calls: list[tuple[str, str, str]],
    ) -> None:
        self._name = name
        self._state = state
        self._calls = calls

    def materialize(
        self,
        _db: object,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        profile: str,
        provider_kind: str | None = None,
    ) -> RealtimeHlsSessionState:
        assert camera_id == self._state.camera_id
        assert camera_slug == self._state.camera_slug
        assert stream_session_id == self._state.stream_session_id
        self._calls.append(("materialize", self._name, profile))
        return self._state

    def resolve_asset_path(
        self,
        _db: object,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        profile: str,
        asset_name: str,
        provider_kind: str | None = None,
    ) -> Path:
        assert camera_id == self._state.camera_id
        assert camera_slug == self._state.camera_slug
        assert stream_session_id == self._state.stream_session_id
        self._calls.append(("resolve_asset_path", self._name, asset_name))
        profile_state = self._state.profiles[profile]
        if asset_name == "index.m3u8":
            return profile_state.playlist_path
        return profile_state.playlist_path.parent / asset_name


class _SequencedStubRealtimeProvider:
    def __init__(
        self,
        *,
        name: str,
        states: list[RealtimeHlsSessionState],
        calls: list[tuple[str, str, str]],
    ) -> None:
        self._name = name
        self._states = states
        self._calls = calls
        self._materialize_calls = 0

    def materialize(
        self,
        _db: object,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        profile: str,
        provider_kind: str | None = None,
    ) -> RealtimeHlsSessionState:
        state_index = min(self._materialize_calls, len(self._states) - 1)
        state = self._states[state_index]
        assert camera_id == state.camera_id
        assert camera_slug == state.camera_slug
        assert stream_session_id == state.stream_session_id
        self._calls.append(("materialize", self._name, profile))
        self._materialize_calls += 1
        return state

    def resolve_asset_path(
        self,
        _db: object,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        profile: str,
        asset_name: str,
        provider_kind: str | None = None,
    ) -> Path:
        state = self._states[min(max(self._materialize_calls - 1, 0), len(self._states) - 1)]
        assert camera_id == state.camera_id
        assert camera_slug == state.camera_slug
        assert stream_session_id == state.stream_session_id
        self._calls.append(("resolve_asset_path", self._name, asset_name))
        profile_state = state.profiles[profile]
        if asset_name == "index.m3u8":
            return profile_state.playlist_path
        return profile_state.playlist_path.parent / asset_name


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
    assert media_state.stream_root == stream_root
    assert set(media_state.profiles) == {"primary"}
    assert media_state.profiles["primary"].status == "ready"
    assert (stream_root / "primary" / "index.m3u8").exists()
    assert not (stream_root / "tile" / "index.m3u8").exists()
    assert "#EXTM3U" in (stream_root / "primary" / "index.m3u8").read_text(encoding="utf-8")


def test_recording_segment_hls_provider_writes_live_refreshable_window(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_SEGMENT_SECONDS", "1")
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_PLAYLIST_LENGTH", "3")
    build_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id, camera_slug = _seed_realtime_media_camera(
        tmp_path,
        frame_count=8,
        fps=2.0,
        duration_seconds=4.0,
    )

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

    playlist_path = tmp_path / "hls" / camera_slug / str(stream_session_id) / "primary" / "index.m3u8"
    playlist_lines = [
        line.strip()
        for line in playlist_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    asset_lines = [line for line in playlist_lines if not line.startswith("#")]

    assert media_state.profiles["primary"].status == "ready"
    assert "#EXT-X-TARGETDURATION:1" in playlist_lines
    assert "#EXT-X-MEDIA-SEQUENCE:1" in playlist_lines
    assert "#EXT-X-ENDLIST" not in playlist_lines
    assert len(asset_lines) == 3


def test_recording_segment_hls_provider_advances_media_sequence_when_source_window_slides(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_SEGMENT_SECONDS", "1")
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_PLAYLIST_LENGTH", "2")
    build_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id, camera_slug = _seed_realtime_media_camera(
        tmp_path,
        frame_count=2,
        fps=2.0,
        duration_seconds=1.0,
    )
    _add_realtime_media_segment(
        tmp_path,
        camera_id=camera_id,
        stream_session_id=stream_session_id,
        camera_slug=camera_slug,
        segment_index=1,
        start_timestamp=datetime(2026, 3, 30, 8, 30, 1, tzinfo=UTC),
    )

    from apps.api.realtime.media import RecordingSegmentHlsProvider

    provider = RecordingSegmentHlsProvider()
    playlist_path = tmp_path / "hls" / camera_slug / str(stream_session_id) / "primary" / "index.m3u8"
    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        assert camera is not None
        provider.materialize(
            session,
            camera_id=camera.id,
            camera_slug=camera.slug,
            stream_session_id=stream_session_id,
            profile="primary",
        )

    first_sequence = _playlist_media_sequence(playlist_path)

    _add_realtime_media_segment(
        tmp_path,
        camera_id=camera_id,
        stream_session_id=stream_session_id,
        camera_slug=camera_slug,
        segment_index=2,
        start_timestamp=datetime(2026, 3, 30, 8, 30, 2, tzinfo=UTC),
    )
    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        assert camera is not None
        provider.materialize(
            session,
            camera_id=camera.id,
            camera_slug=camera.slug,
            stream_session_id=stream_session_id,
            profile="primary",
        )

    second_sequence = _playlist_media_sequence(playlist_path)

    assert second_sequence > first_sequence


def test_recording_segment_hls_provider_reuses_existing_transport_segments_without_rescanning_finalized_frames(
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
        first_state = provider.materialize(
            session,
            camera_id=camera.id,
            camera_slug=camera.slug,
            stream_session_id=stream_session_id,
            profile="primary",
        )

    assert first_state.profiles["primary"].status == "ready"

    RecordingSegmentHlsProvider._state_cache.clear()
    monkeypatch.setattr(
        RecordingSegmentHlsProvider,
        "_source_mtime",
        lambda self, source_segment: (_ for _ in ()).throw(
            AssertionError("finalized transport segments should not rescan source frame mtimes")
        ),
    )

    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        assert camera is not None
        second_state = provider.materialize(
            session,
            camera_id=camera.id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile="primary",
        )

    assert second_state.profiles["primary"].status == "ready"


def test_recording_segment_hls_provider_rejects_failed_or_corrupt_segments(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    build_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id, camera_slug = _seed_realtime_media_camera(
        tmp_path,
        status="failed",
        integrity_flag="corrupt",
    )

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
    assert media_state.stream_root == stream_root
    assert set(media_state.profiles) == {"primary"}
    assert media_state.profiles["primary"].status == "unavailable"
    assert media_state.profiles["primary"].asset_names == ()
    assert not (stream_root / "primary" / "index.m3u8").exists()


def test_source_direct_primary_hls_provider_materializes_live_like_primary_playlist(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_SEGMENT_SECONDS", "1")
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_PLAYLIST_LENGTH", "3")
    build_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id, camera_slug = _seed_realtime_media_camera(tmp_path)
    fixed_now = datetime(2026, 3, 30, 8, 30, 0, 250000, tzinfo=UTC)

    source_path = tmp_path / "source-primary.mp4"
    _write_source_video(source_path, fps=12.0, frame_count=48)

    with SessionLocal() as session:
        stream_session = session.get(StreamSession, stream_session_id)
        assert stream_session is not None
        stream_session.normalized_source = {
            "source_type": "file",
            "resolved_uri": str(source_path),
        }
        stream_session.started_at = fixed_now - timedelta(milliseconds=250)
        session.add(stream_session)
        session.commit()

        from apps.api.realtime.direct_media import SourceDirectPrimaryHlsProvider

        provider = SourceDirectPrimaryHlsProvider()
        monkeypatch.setattr(provider, "_utcnow", lambda: fixed_now)
        media_state = provider.materialize(
            session,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile="primary",
        )

    profile_state = media_state.profiles["primary"]
    assert media_state.stream_root == tmp_path / "hls" / "_direct" / camera_slug / str(stream_session_id)
    assert profile_state.status == "ready"
    assert media_state.latest_segment_end == fixed_now
    assert profile_state.playlist_path.exists()
    playlist_text = profile_state.playlist_path.read_text(encoding="utf-8")
    assert "#EXTM3U" in playlist_text
    assert _playlist_target_duration(playlist_text) >= 1
    assert "#EXT-X-ENDLIST" not in playlist_text
    assert profile_state.asset_names
    assert all(name.endswith(".ts") for name in profile_state.asset_names)


def test_source_direct_primary_hls_provider_reports_degraded_when_normalized_source_path_missing(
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

    assert media_state.stream_root == tmp_path / "hls" / "_direct" / camera_slug / str(stream_session_id)
    assert media_state.profiles["primary"].status == "degraded"
    assert "normalized source path" in (media_state.profiles["primary"].error or "")


def test_source_direct_primary_hls_provider_reports_degraded_when_source_type_unsupported(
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
            "source_type": "rtsp",
            "resolved_uri": "rtsp://example.invalid/live",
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

    assert media_state.stream_root == tmp_path / "hls" / "_direct" / camera_slug / str(stream_session_id)
    assert media_state.profiles["primary"].status == "degraded"
    assert "does not support source type" in (media_state.profiles["primary"].error or "")


def test_mixed_realtime_media_provider_prefers_direct_primary_for_eligible_requests(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    build_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id, camera_slug = _seed_realtime_media_camera(tmp_path)

    from apps.api.realtime.provider import MixedRealtimeMediaProvider

    calls: list[tuple[str, str, str]] = []
    direct_state = _build_stub_media_state(
        tmp_path,
        provider_name="direct",
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        profile="primary",
    )
    recording_state = _build_stub_media_state(
        tmp_path,
        provider_name="recording",
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        profile="primary",
    )
    provider = MixedRealtimeMediaProvider(
        recording_provider=_StubRealtimeProvider(name="recording", state=recording_state, calls=calls),
        direct_primary_provider=_StubRealtimeProvider(name="direct", state=direct_state, calls=calls),
    )

    with SessionLocal() as session:
        media_state = provider.materialize(
            session,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile="primary",
        )
        asset_path = provider.resolve_asset_path(
            session,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile="primary",
            asset_name="index.m3u8",
        )

    assert media_state == direct_state
    assert asset_path == direct_state.profiles["primary"].playlist_path
    assert calls == [
        ("materialize", "direct", "primary"),
        ("materialize", "direct", "primary"),
    ]


def test_mixed_realtime_media_provider_falls_back_to_recording_when_direct_primary_degraded(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    build_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id, camera_slug = _seed_realtime_media_camera(tmp_path)

    from apps.api.realtime.provider import MixedRealtimeMediaProvider

    calls: list[tuple[str, str, str]] = []
    direct_state = _build_stub_media_state(
        tmp_path,
        provider_name="direct",
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        profile="primary",
        status="degraded",
        error="ffmpeg failed",
    )
    recording_state = _build_stub_media_state(
        tmp_path,
        provider_name="recording",
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        profile="primary",
    )
    provider = MixedRealtimeMediaProvider(
        recording_provider=_StubRealtimeProvider(name="recording", state=recording_state, calls=calls),
        direct_primary_provider=_StubRealtimeProvider(name="direct", state=direct_state, calls=calls),
    )

    with SessionLocal() as session:
        media_state = provider.materialize(
            session,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile="primary",
        )
        asset_path = provider.resolve_asset_path(
            session,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile="primary",
            asset_name="segment-000001.ts",
            provider_kind="recording",
        )

    assert media_state == recording_state
    assert asset_path == recording_state.profiles["primary"].playlist_path.parent / "segment-000001.ts"
    assert calls == [
        ("materialize", "direct", "primary"),
        ("materialize", "recording", "primary"),
        ("resolve_asset_path", "recording", "segment-000001.ts"),
    ]


def test_mixed_realtime_media_provider_skips_direct_primary_when_feature_flag_disabled(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    monkeypatch.setenv("CITYMOT_REALTIME_PRIMARY_DIRECT_ENABLED", "false")
    build_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id, camera_slug = _seed_realtime_media_camera(tmp_path)

    from apps.api.realtime.provider import MixedRealtimeMediaProvider

    calls: list[tuple[str, str, str]] = []
    direct_state = _build_stub_media_state(
        tmp_path,
        provider_name="direct",
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        profile="primary",
    )
    recording_state = _build_stub_media_state(
        tmp_path,
        provider_name="recording",
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        profile="primary",
    )
    provider = MixedRealtimeMediaProvider(
        recording_provider=_StubRealtimeProvider(name="recording", state=recording_state, calls=calls),
        direct_primary_provider=_StubRealtimeProvider(name="direct", state=direct_state, calls=calls),
    )

    with SessionLocal() as session:
        media_state = provider.materialize(
            session,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile="primary",
        )

    assert media_state == recording_state
    assert calls == [("materialize", "recording", "primary")]


def test_mixed_realtime_media_provider_skips_direct_primary_for_unsupported_source_type(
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
            "source_type": "rtsp",
            "resolved_uri": "rtsp://example.invalid/live",
        }
        session.add(stream_session)
        session.commit()

    from apps.api.realtime.provider import MixedRealtimeMediaProvider

    calls: list[tuple[str, str, str]] = []
    direct_state = _build_stub_media_state(
        tmp_path,
        provider_name="direct",
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        profile="primary",
    )
    recording_state = _build_stub_media_state(
        tmp_path,
        provider_name="recording",
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        profile="primary",
    )
    provider = MixedRealtimeMediaProvider(
        recording_provider=_StubRealtimeProvider(name="recording", state=recording_state, calls=calls),
        direct_primary_provider=_StubRealtimeProvider(name="direct", state=direct_state, calls=calls),
    )

    with SessionLocal() as session:
        media_state = provider.materialize(
            session,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile="primary",
        )

    assert media_state == recording_state
    assert calls == [("materialize", "recording", "primary")]


def test_mixed_realtime_media_provider_prefers_recording_for_simulated_edge_source_when_ready(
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
            "source_type": "simulated_edge",
            "resolved_uri": str(tmp_path / "simulated-edge-source.mp4"),
        }
        session.add(stream_session)
        session.commit()

    from apps.api.realtime.provider import MixedRealtimeMediaProvider

    calls: list[tuple[str, str, str]] = []
    direct_state = _build_stub_media_state(
        tmp_path,
        provider_name="direct",
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        profile="primary",
    )
    recording_state = _build_stub_media_state(
        tmp_path,
        provider_name="recording",
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        profile="primary",
    )
    provider = MixedRealtimeMediaProvider(
        recording_provider=_StubRealtimeProvider(name="recording", state=recording_state, calls=calls),
        direct_primary_provider=_StubRealtimeProvider(name="direct", state=direct_state, calls=calls),
    )

    with SessionLocal() as session:
        media_state = provider.materialize(
            session,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile="primary",
        )

    assert media_state == recording_state
    assert calls == [("materialize", "recording", "primary")]


def test_mixed_realtime_media_provider_falls_back_to_direct_primary_for_simulated_edge_source_when_recording_unavailable(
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
            "source_type": "simulated_edge",
            "resolved_uri": str(tmp_path / "simulated-edge-source.mp4"),
        }
        session.add(stream_session)
        session.commit()

    from apps.api.realtime.provider import MixedRealtimeMediaProvider

    calls: list[tuple[str, str, str]] = []
    direct_state = _build_stub_media_state(
        tmp_path,
        provider_name="direct",
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        profile="primary",
        provider_kind="direct_primary",
    )
    recording_state = _build_stub_media_state(
        tmp_path,
        provider_name="recording",
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        profile="primary",
        status="unavailable",
        provider_kind="recording",
        error="No recording segments are available for realtime media",
    )
    provider = MixedRealtimeMediaProvider(
        recording_provider=_StubRealtimeProvider(name="recording", state=recording_state, calls=calls),
        direct_primary_provider=_StubRealtimeProvider(name="direct", state=direct_state, calls=calls),
    )

    with SessionLocal() as session:
        media_state = provider.materialize(
            session,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile="primary",
        )

    assert media_state == direct_state
    assert calls == [
        ("materialize", "recording", "primary"),
        ("materialize", "direct", "primary"),
    ]


def test_mixed_realtime_media_provider_keeps_tile_recording_only_for_simulated_edge_source(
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
            "source_type": "simulated_edge",
            "resolved_uri": str(tmp_path / "simulated-edge-source.mp4"),
        }
        session.add(stream_session)
        session.commit()

    from apps.api.realtime.provider import MixedRealtimeMediaProvider

    calls: list[tuple[str, str, str]] = []
    direct_state = _build_stub_media_state(
        tmp_path,
        provider_name="direct",
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        profile="tile",
        provider_kind="direct_primary",
    )
    recording_state = _build_stub_media_state(
        tmp_path,
        provider_name="recording",
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        profile="tile",
        status="unavailable",
        provider_kind="recording",
        error="No recording segments are available for realtime media",
    )
    provider = MixedRealtimeMediaProvider(
        recording_provider=_StubRealtimeProvider(name="recording", state=recording_state, calls=calls),
        direct_primary_provider=_StubRealtimeProvider(name="direct", state=direct_state, calls=calls),
    )

    with SessionLocal() as session:
        media_state = provider.materialize(
            session,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile="tile",
        )

    assert media_state == recording_state
    assert calls == [("materialize", "recording", "tile")]


def test_mixed_realtime_media_provider_resolves_segment_with_explicit_provider_kind(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    build_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id, camera_slug = _seed_realtime_media_camera(tmp_path)

    from apps.api.realtime.provider import MixedRealtimeMediaProvider

    calls: list[tuple[str, str, str]] = []
    degraded_direct_state = _build_stub_media_state(
        tmp_path,
        provider_name="direct-degraded",
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        profile="primary",
        status="degraded",
        provider_kind="direct_primary",
        error="warming up",
    )
    ready_direct_state = _build_stub_media_state(
        tmp_path,
        provider_name="direct-ready",
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        profile="primary",
        provider_kind="direct_primary",
    )
    recording_state = _build_stub_media_state(
        tmp_path,
        provider_name="recording",
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        profile="primary",
        provider_kind="recording",
    )
    provider = MixedRealtimeMediaProvider(
        recording_provider=_StubRealtimeProvider(name="recording", state=recording_state, calls=calls),
        direct_primary_provider=_SequencedStubRealtimeProvider(
            name="direct",
            states=[degraded_direct_state, ready_direct_state],
            calls=calls,
        ),
    )

    with SessionLocal() as session:
        playlist_path = provider.resolve_asset_path(
            session,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile="primary",
            asset_name="index.m3u8",
        )
        segment_path = provider.resolve_asset_path(
            session,
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            profile="primary",
            asset_name="segment-000001.ts",
            provider_kind="recording",
        )

    assert playlist_path == recording_state.profiles["primary"].playlist_path
    assert segment_path == recording_state.profiles["primary"].playlist_path.parent / "segment-000001.ts"
    assert calls == [
        ("materialize", "direct", "primary"),
        ("materialize", "recording", "primary"),
        ("resolve_asset_path", "recording", "segment-000001.ts"),
    ]


def test_realtime_media_routes_keep_prior_playlist_segments_resolvable_when_provider_switches(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    client, _headers = build_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id, camera_slug = _seed_realtime_media_camera(tmp_path)

    from apps.api.realtime.provider import MixedRealtimeMediaProvider

    calls: list[tuple[str, str, str]] = []
    degraded_direct_state = _build_stub_media_state(
        tmp_path,
        provider_name="direct-degraded",
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        profile="primary",
        status="degraded",
        error="warming up",
    )
    ready_direct_state = _build_stub_media_state(
        tmp_path,
        provider_name="direct-ready",
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        profile="primary",
        asset_names=("segment-direct.ts",),
        provider_kind="direct_primary",
    )
    recording_state = _build_stub_media_state(
        tmp_path,
        provider_name="recording",
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        profile="primary",
        asset_names=("segment-recording.ts",),
        provider_kind="recording",
    )
    provider = MixedRealtimeMediaProvider(
        recording_provider=_StubRealtimeProvider(name="recording", state=recording_state, calls=calls),
        direct_primary_provider=_SequencedStubRealtimeProvider(
            name="direct",
            states=[degraded_direct_state, ready_direct_state],
            calls=calls,
        ),
    )
    monkeypatch.setattr(
        "apps.api.realtime.service.get_realtime_media_provider",
        lambda: provider,
    )

    ticket = issue_media_ticket(
        user_id=1,
        camera_id=camera_id,
        profile="primary",
        stream_session_id=stream_session_id,
    )

    first_playlist_response = client.get(
        f"/api/v1/realtime/media/cameras/{camera_id}/primary/index.m3u8",
        params={"ticket": ticket},
    )
    assert first_playlist_response.status_code == 200
    first_asset_reference = next(
        line for line in first_playlist_response.text.splitlines() if line and not line.startswith("#")
    )
    assert "segment-recording.ts" in first_asset_reference

    second_playlist_response = client.get(
        f"/api/v1/realtime/media/cameras/{camera_id}/primary/index.m3u8",
        params={"ticket": ticket},
    )
    assert second_playlist_response.status_code == 200
    second_asset_reference = next(
        line for line in second_playlist_response.text.splitlines() if line and not line.startswith("#")
    )
    assert "segment-direct.ts" in second_asset_reference

    stale_asset_response = client.get(urljoin(str(first_playlist_response.request.url), first_asset_reference))

    assert stale_asset_response.status_code == 200
    assert stale_asset_response.content == b"recording:segment-recording.ts"


def test_realtime_media_routes_serve_ticket_scoped_playlist_and_assets(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    client, _headers = build_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id, _camera_slug = _seed_realtime_media_camera(tmp_path)
    ticket = issue_media_ticket(
        user_id=1,
        camera_id=camera_id,
        profile="primary",
        stream_session_id=stream_session_id,
    )

    playlist_response = client.get(
        f"/api/v1/realtime/media/cameras/{camera_id}/primary/index.m3u8",
        params={"ticket": ticket},
    )

    assert playlist_response.status_code == 200
    assert playlist_response.headers["content-type"].startswith("application/vnd.apple.mpegurl")
    asset_reference = next(
        line for line in playlist_response.text.splitlines() if line and not line.startswith("#")
    )
    assert "ticket=" in asset_reference

    asset_response = client.get(urljoin(str(playlist_response.request.url), asset_reference))

    assert asset_response.status_code == 200
    assert asset_response.headers["content-type"].startswith("video/mp2t")
    assert asset_response.content


def test_realtime_media_routes_reuse_materialized_state_for_unchanged_source_window(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    client, _headers = build_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id, _camera_slug = _seed_realtime_media_camera(tmp_path)

    from apps.api.realtime.media import RecordingSegmentHlsProvider

    materialize_source_calls = 0
    original_list_source_segments = RecordingSegmentHlsProvider._list_source_segments

    def spy_list_source_segments(
        self: RecordingSegmentHlsProvider,
        rows: list[object],
    ) -> list[object]:
        nonlocal materialize_source_calls
        materialize_source_calls += 1
        return original_list_source_segments(self, rows)

    monkeypatch.setattr(RecordingSegmentHlsProvider, "_list_source_segments", spy_list_source_segments)

    ticket = issue_media_ticket(
        user_id=1,
        camera_id=camera_id,
        profile="primary",
        stream_session_id=stream_session_id,
    )
    first_playlist_response = client.get(
        f"/api/v1/realtime/media/cameras/{camera_id}/primary/index.m3u8",
        params={"ticket": ticket},
    )
    assert first_playlist_response.status_code == 200
    asset_reference = next(
        line for line in first_playlist_response.text.splitlines() if line and not line.startswith("#")
    )

    first_asset_response = client.get(urljoin(str(first_playlist_response.request.url), asset_reference))
    assert first_asset_response.status_code == 200

    second_playlist_response = client.get(
        f"/api/v1/realtime/media/cameras/{camera_id}/primary/index.m3u8",
        params={"ticket": ticket},
    )

    assert second_playlist_response.status_code == 200
    assert materialize_source_calls == 1


def test_realtime_media_routes_resolve_primary_assets_through_mixed_provider_direct_primary(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    client, _headers = build_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id, camera_slug = _seed_realtime_media_camera(tmp_path)
    _write_source_video(tmp_path / "hls-cam-01.mp4", fps=12.0, frame_count=36)
    ticket = issue_media_ticket(
        user_id=1,
        camera_id=camera_id,
        profile="primary",
        stream_session_id=stream_session_id,
    )

    playlist_response = client.get(
        f"/api/v1/realtime/media/cameras/{camera_id}/primary/index.m3u8",
        params={"ticket": ticket},
    )

    assert playlist_response.status_code == 200
    asset_reference = next(
        line for line in playlist_response.text.splitlines() if line and not line.startswith("#")
    )
    assert asset_reference.startswith("segment-")
    assert "ticket=" in asset_reference

    asset_response = client.get(urljoin(str(playlist_response.request.url), asset_reference))

    direct_playlist_path = tmp_path / "hls" / "_direct" / camera_slug / str(stream_session_id) / "primary" / "index.m3u8"
    recording_playlist_path = tmp_path / "hls" / camera_slug / str(stream_session_id) / "primary" / "index.m3u8"

    assert asset_response.status_code == 200
    assert direct_playlist_path.exists()
    assert not recording_playlist_path.exists()


def test_realtime_media_routes_reject_rolled_off_transport_segments(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_SEGMENT_SECONDS", "1")
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_PLAYLIST_LENGTH", "2")
    client, _headers = build_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id, camera_slug = _seed_realtime_media_camera(
        tmp_path,
        frame_count=2,
        fps=2.0,
        duration_seconds=1.0,
    )
    _add_realtime_media_segment(
        tmp_path,
        camera_id=camera_id,
        stream_session_id=stream_session_id,
        camera_slug=camera_slug,
        segment_index=1,
        start_timestamp=datetime(2026, 3, 30, 8, 30, 1, tzinfo=UTC),
    )

    ticket = issue_media_ticket(
        user_id=1,
        camera_id=camera_id,
        profile="primary",
        stream_session_id=stream_session_id,
    )
    first_playlist_response = client.get(
        f"/api/v1/realtime/media/cameras/{camera_id}/primary/index.m3u8",
        params={"ticket": ticket},
    )
    assert first_playlist_response.status_code == 200
    first_assets = _playlist_assets_from_response(first_playlist_response.text)
    rolled_off_asset = first_assets[0]

    _add_realtime_media_segment(
        tmp_path,
        camera_id=camera_id,
        stream_session_id=stream_session_id,
        camera_slug=camera_slug,
        segment_index=2,
        start_timestamp=datetime(2026, 3, 30, 8, 30, 2, tzinfo=UTC),
    )
    second_playlist_response = client.get(
        f"/api/v1/realtime/media/cameras/{camera_id}/primary/index.m3u8",
        params={"ticket": ticket},
    )
    assert second_playlist_response.status_code == 200
    second_assets = _playlist_assets_from_response(second_playlist_response.text)
    assert rolled_off_asset not in second_assets

    stale_asset_response = client.get(
        f"/api/v1/realtime/media/cameras/{camera_id}/primary/{rolled_off_asset}",
        params={"ticket": ticket},
    )

    assert stale_asset_response.status_code == 404


def test_realtime_media_routes_map_storage_resolution_failures_to_service_unavailable(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    client, _headers = build_admin_client(monkeypatch, tmp_path)
    safe_client = TestClient(client.app, raise_server_exceptions=False)
    camera_id, stream_session_id, _camera_slug = _seed_realtime_media_camera(tmp_path)
    ticket = issue_media_ticket(
        user_id=1,
        camera_id=camera_id,
        profile="primary",
        stream_session_id=stream_session_id,
    )

    def fail_materialize(*args: object, **kwargs: object) -> Path:
        raise OSError("simulated storage failure")

    monkeypatch.setattr("apps.api.routes.realtime.materialize_realtime_media_profile", fail_materialize)

    response = safe_client.get(
        f"/api/v1/realtime/media/cameras/{camera_id}/primary/index.m3u8",
        params={"ticket": ticket},
    )

    assert response.status_code == 503
    assert response.json()["detail"] == "simulated storage failure"


def test_realtime_media_routes_use_media_provider_accessor(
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
        def materialize(
            self,
            _db: object,
            *,
            camera_id: int,
            camera_slug: str,
            stream_session_id: int | None,
            profile: str,
            provider_kind: str | None = None,
        ) -> RealtimeHlsSessionState:
            calls.append((camera_id, camera_slug, stream_session_id, profile, "index.m3u8"))
            return _build_stub_media_state(
                tmp_path,
                provider_name="stub-provider",
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                profile=profile,
                asset_names=(segment_path.name,),
                provider_kind="recording",
            )

        def resolve_asset_path(
            self,
            _db: object,
            *,
            camera_id: int,
            camera_slug: str,
            stream_session_id: int | None,
            profile: str,
            asset_name: str,
            provider_kind: str | None = None,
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
    asset_reference = next(line for line in playlist_response.text.splitlines() if line and not line.startswith("#"))
    segment_response = client.get(urljoin(str(playlist_response.request.url), asset_reference))

    assert playlist_response.status_code == 200
    assert "#EXTM3U" in playlist_response.text
    assert segment_response.status_code == 200
    assert calls == [
        (camera_id, camera_slug, stream_session_id, "primary", "index.m3u8"),
        (camera_id, camera_slug, stream_session_id, "primary", segment_path.name),
    ]


def test_realtime_media_routes_reject_ticket_scope_mismatches(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    client, _headers = build_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id, _camera_slug = _seed_realtime_media_camera(tmp_path)
    wrong_scope_ticket = issue_media_ticket(
        user_id=1,
        camera_id=camera_id,
        profile="tile",
        stream_session_id=stream_session_id,
    )

    response = client.get(
        f"/api/v1/realtime/media/cameras/{camera_id}/primary/index.m3u8",
        params={"ticket": wrong_scope_ticket},
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "Realtime media ticket scope does not match requested asset"


def test_realtime_media_routes_reject_tickets_with_invalid_provider_kind(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    client, _headers = build_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id, _camera_slug = _seed_realtime_media_camera(tmp_path)
    settings = get_settings()
    secret = settings.auth_secret_key
    assert secret is not None
    now = datetime.now(UTC)
    invalid_ticket = jwt.encode(
        {
            "sub": "1",
            "aud": "realtime-media",
            "camera_id": camera_id,
            "profile": "primary",
            "stream_session_id": stream_session_id,
            "provider_kind": "bogus-provider",
            "iat": now,
            "exp": now + timedelta(seconds=settings.realtime_media_ticket_ttl_seconds),
        },
        secret.get_secret_value(),
        algorithm=settings.auth_algorithm,
    )

    response = client.get(
        f"/api/v1/realtime/media/cameras/{camera_id}/primary/index.m3u8",
        params={"ticket": invalid_ticket},
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "Invalid realtime media ticket"
