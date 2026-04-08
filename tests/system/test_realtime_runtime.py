from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import cv2
import numpy as np
import pytest
from sqlalchemy import select

from apps.api.db.models import PlatformRuntimeEvent, RecordingSegment, StreamSession
from apps.api.db.session import SessionLocal
from apps.api.devices.runtime import reset_ingestion_runtime_manager
from apps.api.settings import get_settings
from tests.system.test_realtime_api import (
    build_operator_client,
    insert_platform_runtime_event,
    lookup_active_stream_session_id,
    seed_realtime_channels,
)
from tests.system.test_results_api import EDGE_HEADERS, build_ingest_payload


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


def _write_real_segment_artifacts(segment: RecordingSegment, *, camera_slug: str) -> None:
    segment_dir = Path(segment.local_path)
    segment_dir.mkdir(parents=True, exist_ok=True)
    for frame_index in range(4):
        frame = np.full((48, 72, 3), 48 + (frame_index * 20), dtype=np.uint8)
        written = cv2.imwrite(str(segment_dir / f"frame-{frame_index:06d}.jpg"), frame)
        assert written is True

    metadata = {
        "camera_id": segment.camera_id,
        "stream_session_id": segment.stream_session_id,
        "segment_index": segment.segment_index,
        "start_timestamp": segment.start_timestamp.isoformat(),
        "end_timestamp": segment.end_timestamp.isoformat(),
        "frame_count": segment.frame_count,
        "fps": segment.fps,
        "status": segment.status,
        "integrity_flag": segment.integrity_flag,
        "camera_slug": camera_slug,
    }
    (segment_dir / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")


def _write_source_video(
    path: Path,
    *,
    fps: float,
    frame_count: int,
    size: tuple[int, int] = (72, 48),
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


def test_realtime_dashboard_snapshot_exposes_usable_primary_hls_for_simulated_edge_sources(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    source_path = tmp_path / "demo-01-source.mp4"
    _write_source_video(source_path, fps=12.0, frame_count=48)

    with SessionLocal() as session:
        stream_session = session.get(StreamSession, stream_session_id)
        assert stream_session is not None
        stream_session.normalized_source = {
            "source_type": "simulated_edge",
            "resolved_uri": str(source_path),
            "health_state": "healthy",
            "last_error": None,
        }
        session.add(stream_session)

        segment = session.scalar(
            select(RecordingSegment).where(
                RecordingSegment.camera_id == camera_id,
                RecordingSegment.stream_session_id == stream_session_id,
            )
        )
        assert segment is not None
        segment.local_path = str(
            tmp_path
            / "recordings"
            / "demo-01"
            / "2026/03/30/08"
            / str(stream_session_id)
            / "segment-000000"
        )
        session.add(segment)
        session.commit()
        session.refresh(segment)
        _write_real_segment_artifacts(segment, camera_slug="demo-01")

    payload = build_ingest_payload(camera_id, stream_session_id)
    payload["frames"][0]["events"] = [
        {
            "event_type": "intrusion_detected",
            "severity": "critical",
            "title": "Intrusion detected",
            "detail": "Main camera should take focus and expose a stable primary playlist",
            "focus_recommended": True,
            "focus_reason": "result:intrusion_detected",
        }
    ]
    ingest_response = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=payload,
    )
    assert ingest_response.status_code == 202

    snapshot_response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert snapshot_response.status_code == 200
    body = snapshot_response.json()
    primary_media = next(item for item in body["media"] if item["camera_id"] == camera_id and item["profile"] == "primary")
    assert primary_media["status"] == "ready"

    playlist_response = client.get(primary_media["playlist_url"])
    assert playlist_response.status_code == 200
    assert "#EXTM3U" in playlist_response.text

    direct_playlist_path = tmp_path / "hls" / "_direct" / "demo-01" / str(stream_session_id) / "primary" / "index.m3u8"
    recording_playlist_path = tmp_path / "hls" / "demo-01" / str(stream_session_id) / "primary" / "index.m3u8"
    assert recording_playlist_path.exists() or direct_playlist_path.exists()

    focused_channel = next(item for item in body["channels"] if item["camera_id"] == camera_id)
    history_query = parse_qs(urlparse(focused_channel["history_handoff_url"]).query)
    assert history_query["camera_id"] == [str(camera_id)]
    assert history_query["anchor_at"] and history_query["anchor_at"][0].endswith("Z")

    media_event = next(
        event
        for event in body["events"]
        if event["source_kind"] == "platform" and event["event_type"] == "realtime_media_unavailable"
    )
    assert media_event["camera_id"] != camera_id
    assert "media" in media_event["detail"].lower()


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
            provider_kind: str | None = None,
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
                    ),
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
    body = response.json()
    assert body["publication_policy"] == "full_grid"
    assert {camera_id for camera_id, _camera_slug, _stream_session_id, _profile in calls} == set(camera_ids)
    assert {(camera_id, profile) for camera_id, _camera_slug, _stream_session_id, profile in calls} == {
        (item["camera_id"], item["profile"]) for item in body["media"]
    }
    assert all(item["status"] == "ready" for item in body["media"])


def test_realtime_dashboard_prefers_non_materializing_media_description_accessor_when_available(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)

    from apps.api.realtime.media import RealtimeHlsProfileState, RealtimeHlsSessionState

    describe_calls: list[tuple[int, str, int | None, str]] = []

    class StubProvider:
        def describe(
            self,
            _db: object,
            *,
            camera_id: int,
            camera_slug: str,
            stream_session_id: int | None,
            profile: str,
            provider_kind: str | None = None,
        ) -> RealtimeHlsSessionState:
            describe_calls.append((camera_id, camera_slug, stream_session_id, profile))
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
                    ),
                },
                latest_segment_end=None,
                error=None,
            )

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
            raise AssertionError("dashboard reads should not materialize realtime media")

    monkeypatch.setattr(
        "apps.api.realtime.service.get_realtime_media_provider",
        lambda: StubProvider(),
    )

    response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert {camera_id for camera_id, _camera_slug, _stream_session_id, _profile in describe_calls} == {
        item["camera_id"] for item in body["media"]
    }
    assert {(camera_id, profile) for camera_id, _camera_slug, _stream_session_id, profile in describe_calls} == {
        (item["camera_id"], item["profile"]) for item in body["media"]
    }
    assert all(item["status"] == "ready" for item in body["media"])


def test_realtime_dashboard_snapshot_exposes_latest_segment_end_from_media_provider(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)

    from apps.api.realtime.media import RealtimeHlsProfileState, RealtimeHlsSessionState

    latest_segment_end = datetime(2026, 3, 30, 8, 30, 12, tzinfo=UTC)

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
                    ),
                },
                latest_segment_end=latest_segment_end,
                error=None,
            )

    monkeypatch.setattr(
        "apps.api.realtime.service.get_realtime_media_provider",
        lambda: StubProvider(),
    )

    response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["publication_policy"] == "full_grid"
    assert all(item["latest_segment_end"] == "2026-03-30T08:30:12Z" for item in body["media"])


def test_realtime_dashboard_materializes_media_only_for_focus_and_bounded_secondary_set_when_policy_is_bounded_grid(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_PUBLICATION_POLICY", "bounded_grid")
    monkeypatch.setenv("CITYMOT_REALTIME_DASHBOARD_EAGER_SECONDARY_LIMIT", "2")
    client, headers, _camera_id, _stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    camera_ids.extend(seed_realtime_channels([4, 5, 6, 7]))

    from apps.api.realtime.media import RealtimeHlsProfileState, RealtimeHlsSessionState

    calls: list[tuple[int, str]] = []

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
            calls.append((camera_id, profile))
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
                    ),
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
    body = response.json()
    assert body["publication_policy"] == "bounded_grid"
    focus_camera_id = body["focus"]["camera_id"]
    assert focus_camera_id is not None

    secondary_camera_ids = [
        channel["camera_id"] for channel in body["channels"] if channel["camera_id"] != focus_camera_id
    ]
    eager_camera_ids = {focus_camera_id, *secondary_camera_ids[:2]}
    assert set(calls) == {
        (focus_camera_id, "primary"),
        *[(camera_id, "tile") for camera_id in secondary_camera_ids[:2]],
    }

    standby_descriptors = [
        item
        for item in body["media"]
        if item["camera_id"] not in eager_camera_ids and item["profile"] == "tile"
    ]
    assert standby_descriptors
    assert all(item["status"] == "standby" for item in standby_descriptors)


def test_realtime_dashboard_materializes_media_only_for_focus_when_policy_is_focus_only(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_PUBLICATION_POLICY", "focus_only")
    monkeypatch.setenv("CITYMOT_REALTIME_DASHBOARD_EAGER_SECONDARY_LIMIT", "2")
    client, headers, _camera_id, _stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    camera_ids.extend(seed_realtime_channels([4, 5, 6, 7]))

    from apps.api.realtime.media import RealtimeHlsProfileState, RealtimeHlsSessionState

    calls: list[tuple[int, str]] = []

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
            calls.append((camera_id, profile))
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
                    ),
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
    body = response.json()
    assert body["publication_policy"] == "focus_only"
    focus_camera_id = body["focus"]["camera_id"]
    assert focus_camera_id is not None
    assert calls == [(focus_camera_id, "primary")]

    standby_descriptors = [
        item
        for item in body["media"]
        if item["camera_id"] != focus_camera_id and item["profile"] == "tile"
    ]
    assert standby_descriptors
    assert all(item["status"] == "standby" for item in standby_descriptors)


def test_realtime_dashboard_requires_requested_profile_from_media_provider(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)

    from apps.api.realtime.media import RealtimeHlsProfileState, RealtimeHlsSessionState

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
            wrong_profile = "tile" if profile == "primary" else "primary"
            return RealtimeHlsSessionState(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                stream_root=None,
                profiles={
                    wrong_profile: RealtimeHlsProfileState(
                        profile=wrong_profile,
                        status="ready",
                        playlist_path=tmp_path / f"{camera_slug}-{wrong_profile}.m3u8",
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

    with pytest.raises(KeyError):
        client.get("/api/v1/realtime/dashboard", headers=headers)


def test_realtime_dashboard_snapshot_marks_unusable_primary_media_unavailable_and_emits_platform_event(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)

    with SessionLocal() as session:
        segment = session.scalar(
            select(RecordingSegment).where(
                RecordingSegment.camera_id == camera_id,
                RecordingSegment.stream_session_id == stream_session_id,
            )
        )
        assert segment is not None
        segment.local_path = str(
            tmp_path
            / "recordings"
            / "demo-01"
            / "2026/03/30/08"
            / str(stream_session_id)
            / "segment-000000"
        )
        segment.status = "failed"
        segment.integrity_flag = "corrupt"
        session.add(segment)
        session.commit()
        session.refresh(segment)
        _write_real_segment_artifacts(segment, camera_slug="demo-01")

    payload = build_ingest_payload(camera_id, stream_session_id)
    payload["frames"][0]["events"] = [
        {
            "event_type": "intrusion_detected",
            "severity": "critical",
            "title": "Intrusion detected",
            "detail": "Main camera has unusable recorded media and should degrade locally",
            "focus_recommended": True,
            "focus_reason": "result:intrusion_detected",
        }
    ]
    ingest_response = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=payload,
    )
    assert ingest_response.status_code == 202

    snapshot_response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert snapshot_response.status_code == 200
    body = snapshot_response.json()
    primary_media = next(item for item in body["media"] if item["camera_id"] == camera_id and item["profile"] == "primary")
    assert primary_media["status"] == "unavailable"

    playlist_response = client.get(primary_media["playlist_url"])
    assert playlist_response.status_code == 404

    media_event = next(
        event
        for event in body["events"]
        if event["source_kind"] == "platform"
        and event["event_type"] == "realtime_media_unavailable"
        and event["camera_id"] == camera_id
    )
    assert media_event["severity"] == "warning"
    assert "primary media is unavailable" in media_event["detail"].lower()

    with SessionLocal() as session:
        persisted_media_event = session.scalar(
            select(PlatformRuntimeEvent)
            .where(
                PlatformRuntimeEvent.camera_id == camera_id,
                PlatformRuntimeEvent.stream_session_id == stream_session_id,
                PlatformRuntimeEvent.event_type == "realtime_media_unavailable",
            )
            .order_by(PlatformRuntimeEvent.occurred_at.desc(), PlatformRuntimeEvent.id.desc())
        )

    assert persisted_media_event is not None
    assert persisted_media_event.source_kind == "platform"
    assert persisted_media_event.severity == "warning"


def test_realtime_dashboard_snapshot_keeps_real_events_visible_when_media_failures_fill_event_window(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_EVENT_LIMIT", "3")
    client, headers, camera_id, stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)

    payload = build_ingest_payload(camera_id, stream_session_id)
    payload["frames"][0]["events"] = [
        {
            "event_type": "intrusion_detected",
            "severity": "critical",
            "title": "Intrusion detected",
            "detail": "Result event that must remain visible despite synthetic media failures",
            "focus_recommended": True,
            "focus_reason": "result:intrusion_detected",
        }
    ]
    ingest_response = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=payload,
    )
    assert ingest_response.status_code == 202

    insert_platform_runtime_event(
        camera_id=camera_ids[1],
        stream_session_id=lookup_active_stream_session_id(camera_ids[1]),
        event_type="system_warning",
        severity="warning",
        title="Shared platform warning",
        detail="Platform event that must remain visible despite synthetic media failures",
        focus_recommended=False,
        focus_reason=None,
        occurred_at=datetime(2026, 3, 30, 8, 30, 6, tzinfo=UTC),
    )

    snapshot_response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert snapshot_response.status_code == 200
    body = snapshot_response.json()
    assert len(body["events"]) == 3
    assert any(
        event["source_kind"] == "result"
        and event["detail"] == "Result event that must remain visible despite synthetic media failures"
        for event in body["events"]
    )
    assert any(
        event["source_kind"] == "platform"
        and event["event_type"] == "system_warning"
        and event["detail"] == "Platform event that must remain visible despite synthetic media failures"
        for event in body["events"]
    )
    assert any(
        event["source_kind"] == "platform" and event["event_type"] == "realtime_media_unavailable"
        for event in body["events"]
    )
