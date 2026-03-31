from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urljoin

import cv2
import numpy as np
import pytest
from sqlalchemy import select

from apps.api.db.models import Camera, RecordingSegment, StreamSession
from apps.api.db.session import SessionLocal
from apps.api.devices.runtime import reset_ingestion_runtime_manager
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


def test_recording_segment_hls_provider_materializes_tile_and_primary_playlists(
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
        )

    stream_root = tmp_path / "hls" / camera_slug / str(stream_session_id)
    assert media_state.stream_root == stream_root
    assert media_state.profiles["tile"].status == "ready"
    assert media_state.profiles["primary"].status == "ready"
    assert (stream_root / "tile" / "index.m3u8").exists()
    assert (stream_root / "primary" / "index.m3u8").exists()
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
        )

    stream_root = tmp_path / "hls" / camera_slug / str(stream_session_id)
    assert media_state.stream_root == stream_root
    assert media_state.profiles["tile"].status == "unavailable"
    assert media_state.profiles["primary"].status == "unavailable"
    assert media_state.profiles["primary"].asset_names == ()
    assert not (stream_root / "primary" / "index.m3u8").exists()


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
