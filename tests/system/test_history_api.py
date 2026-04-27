from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlparse

import cv2
import jwt
import numpy as np
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, inspect, select

from apps.api.analysis.binding_service import sync_stream_session_analysis_binding
from apps.api.db.models import AnalysisJob, AnalysisResultVersion, Camera, HistoryExportAsset, HistoryExportJob, RecordingSegment, StreamSession, User
from apps.api.db.session import SessionLocal
from apps.api.history import HISTORY_MEDIA_PROFILES
from apps.api.history import export_service as history_export_service
from apps.api.history import service as history_service
from apps.api.history.media import HistorySegmentHlsProvider
from apps.api.realtime.media import RecordingSegmentHlsProvider
from apps.api.history.tickets import decode_history_media_ticket, history_media_ticket_expires_at
from apps.api.results import service as results_service
from apps.api.settings import get_settings
from tests.system.test_auth_api import (
    bearer_headers,
    build_client_with_seeded_canonical_roles,
    seed_canonical_role_user,
    seed_readonly_user,
    seed_user,
)
from tests.system.test_realtime_api import (
    build_operator_client,
    lookup_active_stream_session_id,
    seed_additional_realtime_channels,
    seed_result_targets,
)
from tests.system.test_results_api import EDGE_HEADERS, build_ingest_payload

HISTORY_BASE = datetime(2026, 3, 30, 8, 30, tzinfo=UTC)
HISTORY_ANCHOR_AT = HISTORY_BASE + timedelta(seconds=12)
HISTORY_CLIP_READY_START = HISTORY_BASE + timedelta(seconds=10)
HISTORY_CLIP_READY_END = HISTORY_BASE + timedelta(seconds=14)
HISTORY_GAP_FAILURE_START = HISTORY_BASE + timedelta(seconds=7)
HISTORY_GAP_FAILURE_END = HISTORY_BASE + timedelta(seconds=17)


@pytest.fixture(autouse=True)
def clear_settings_cache() -> None:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def build_alembic_config() -> Config:
    return Config("alembic.ini")


@pytest.fixture(autouse=True)
def restore_session_local_bind() -> None:
    original_bind = SessionLocal.kw.get("bind")
    yield
    SessionLocal.configure(bind=original_bind)


def _format_api_datetime(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def _set_analysis_binding_state(
    session,
    *,
    stream_session: StreamSession,
    analysis_state: str,
    analysis_origin: str | None,
    active_result_version_id: int | None,
    active_analysis_job_id: int | None,
    analysis_failure_stage: str | None,
    analysis_failure_reason: str | None,
) -> None:
    sync_stream_session_analysis_binding(
        session,
        stream_session=stream_session,
        active_result_version_id=active_result_version_id,
        active_analysis_job_id=active_analysis_job_id,
        binding_source=analysis_origin,
        binding_status=analysis_state,
        failure_stage=analysis_failure_stage,
        failure_reason=analysis_failure_reason,
    )


def _issue_history_media_ticket(
    *,
    user_id: int = 1,
    camera_id: int,
    profile: str,
    window_start: datetime,
    window_end: datetime,
    expires_at: datetime,
) -> str:
    settings = get_settings()
    assert settings.auth_secret_key is not None
    return jwt.encode(
        {
            "sub": str(user_id),
            "aud": "history-media",
            "camera_id": camera_id,
            "profile": profile,
            "window_start": window_start.isoformat(),
            "window_end": window_end.isoformat(),
            "iat": expires_at - timedelta(seconds=30),
            "exp": expires_at,
        },
        settings.auth_secret_key.get_secret_value(),
        algorithm=settings.auth_algorithm,
    )


def _write_segment_frames(
    segment_dir: Path,
    *,
    camera_id: int,
    stream_session_id: int,
    segment_index: int,
    start_timestamp: datetime,
    end_timestamp: datetime,
    frame_count: int,
    fps: float,
) -> None:
    segment_dir.mkdir(parents=True, exist_ok=True)
    for frame_index in range(frame_count):
        frame = np.full((48, 72, 3), 24 + (frame_index * 18), dtype=np.uint8)
        cv2.putText(
            frame,
            f"C{camera_id}F{frame_index}",
            (4, 24),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.35,
            (255, 255, 255),
            1,
            cv2.LINE_AA,
        )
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
        "status": "finalized",
        "integrity_flag": "ok",
    }
    (segment_dir / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")


def _read_video_duration_seconds(video_path: Path) -> float:
    capture = cv2.VideoCapture(str(video_path))
    try:
        assert capture.isOpened()
        frame_count = int(round(capture.get(cv2.CAP_PROP_FRAME_COUNT)))
        fps = float(capture.get(cv2.CAP_PROP_FPS))
    finally:
        capture.release()

    assert frame_count > 0
    assert fps > 0
    return frame_count / fps


def _replace_camera_recordings(
    tmp_path: Path,
    *,
    camera_id: int,
    stream_session_id: int,
) -> None:
    _replace_camera_recordings_with_specs(
        tmp_path,
        camera_id=camera_id,
        segment_specs=[
            (
                stream_session_id,
                0,
                HISTORY_BASE + timedelta(seconds=7),
                HISTORY_BASE + timedelta(seconds=14),
                7,
            ),
            (
                stream_session_id,
                1,
                HISTORY_BASE + timedelta(seconds=16),
                HISTORY_BASE + timedelta(seconds=17),
                2,
            ),
        ],
    )


def _replace_camera_recordings_with_specs(
    tmp_path: Path,
    *,
    camera_id: int,
    segment_specs: list[tuple[int, int, datetime, datetime, int]],
) -> None:
    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        assert camera is not None

        existing_segments = session.scalars(
            select(RecordingSegment).where(RecordingSegment.camera_id == camera_id)
        ).all()
        for segment in existing_segments:
            session.delete(segment)
        session.flush()

        for stream_session_id, segment_index, start_timestamp, end_timestamp, frame_count in segment_specs:
            segment_dir = (
                tmp_path
                / "history-recordings"
                / camera.slug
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
                frame_count=frame_count,
                fps=1.0,
            )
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
                    fps=1.0,
                    frame_count=frame_count,
                    duration_seconds=max((end_timestamp - start_timestamp).total_seconds(), 1.0),
                    status="finalized",
                    integrity_flag="ok",
                )
            )

        session.commit()


def _replace_camera_recordings_with_render_specs(
    tmp_path: Path,
    *,
    camera_id: int,
    segment_specs: list[tuple[int, int, datetime, datetime, int, float]],
) -> None:
    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        assert camera is not None

        existing_segments = session.scalars(
            select(RecordingSegment).where(RecordingSegment.camera_id == camera_id)
        ).all()
        for segment in existing_segments:
            session.delete(segment)
        session.flush()

        for stream_session_id, segment_index, start_timestamp, end_timestamp, frame_count, fps in segment_specs:
            segment_dir = (
                tmp_path
                / "history-recordings"
                / camera.slug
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
                frame_count=frame_count,
                fps=fps,
            )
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
                    duration_seconds=max((end_timestamp - start_timestamp).total_seconds(), 0.001),
                    status="finalized",
                    integrity_flag="ok",
                )
            )

        session.commit()


def _replace_camera_recordings_across_stream_restart(
    tmp_path: Path,
    *,
    camera_id: int,
    active_stream_session_id: int,
) -> None:
    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        assert camera is not None

        existing_segments = session.scalars(
            select(RecordingSegment).where(RecordingSegment.camera_id == camera_id)
        ).all()
        for segment in existing_segments:
            session.delete(segment)
        session.flush()

        active_stream_session = session.get(StreamSession, active_stream_session_id)
        assert active_stream_session is not None

        restarted_stream_session = StreamSession(
            camera_id=camera_id,
            status="stopped",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source=dict(active_stream_session.normalized_source),
            started_at=HISTORY_BASE + timedelta(seconds=8),
            last_heartbeat_at=HISTORY_BASE + timedelta(seconds=12),
            stopped_at=HISTORY_BASE + timedelta(seconds=13),
        )
        session.add(restarted_stream_session)
        session.flush()

        active_stream_session.started_at = HISTORY_BASE + timedelta(seconds=13)
        active_stream_session.last_heartbeat_at = HISTORY_BASE + timedelta(seconds=16)
        session.add(active_stream_session)

        segment_specs = [
            (
                restarted_stream_session.id,
                0,
                HISTORY_BASE + timedelta(seconds=10),
                HISTORY_BASE + timedelta(seconds=13),
                3,
            ),
            (
                active_stream_session_id,
                0,
                HISTORY_BASE + timedelta(seconds=13),
                HISTORY_BASE + timedelta(seconds=16),
                3,
            ),
        ]
        for stream_session_id, segment_index, start_timestamp, end_timestamp, frame_count in segment_specs:
            segment_dir = (
                tmp_path
                / "history-recordings"
                / camera.slug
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
                frame_count=frame_count,
                fps=1.0,
            )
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
                    fps=1.0,
                    frame_count=frame_count,
                    duration_seconds=max((end_timestamp - start_timestamp).total_seconds(), 1.0),
                    status="finalized",
                    integrity_flag="ok",
                )
            )

        session.commit()


def _playlist_asset_names(playlist_body: str) -> list[str]:
    asset_names: list[str] = []
    for line in playlist_body.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        asset_names.append(Path(urlparse(stripped).path).name)
    return asset_names


def _playlist_total_duration_seconds(playlist_body: str) -> float:
    total_duration = 0.0
    for line in playlist_body.splitlines():
        stripped = line.strip()
        if not stripped.startswith("#EXTINF:"):
            continue
        total_duration += float(stripped.removeprefix("#EXTINF:").removesuffix(","))
    return total_duration


def _history_frame(
    *,
    frame_index: int,
    frame_timestamp_ms: int,
    track_id: int,
) -> dict[str, object]:
    return {
        "frame_index": frame_index,
        "frame_timestamp_ms": frame_timestamp_ms,
        "detections": [{"bbox": [10, 12, 44, 42], "score": 0.94, "class_id": 0}],
        "tracks": [{"track_id": track_id, "bbox": [10, 12, 44, 42], "score": 0.91, "class_id": 0}],
        "track_points": [{"track_id": track_id, "anchor_x": 28.0, "anchor_y": 42.0}],
        "events": [],
    }


def _ingest_history_results(
    client: TestClient,
    *,
    camera_id: int,
    stream_session_id: int,
    camera_slug: str,
    batch_sequence: int,
    result_source_type: str = "realtime",
    result_version_slug: str | None = None,
    frame_timestamps_ms: tuple[int, int] = (10000, 12000),
) -> int:
    payload = build_ingest_payload(
        camera_id,
        stream_session_id,
        result_source_type=result_source_type,
        result_version_slug=result_version_slug,
        batch_sequence=batch_sequence,
        track_id=100 + batch_sequence,
    )
    payload["camera_slug"] = camera_slug
    payload["dataset_started_at"] = _format_api_datetime(HISTORY_BASE)
    payload["frames"] = [
        _history_frame(
            frame_index=batch_sequence * 10,
            frame_timestamp_ms=frame_timestamps_ms[0],
            track_id=100 + batch_sequence,
        ),
        _history_frame(
            frame_index=(batch_sequence * 10) + 1,
            frame_timestamp_ms=frame_timestamps_ms[1],
            track_id=101 + batch_sequence,
        ),
    ]
    response = client.post(f"{get_settings().api_prefix}/results/ingest/batches", headers=EDGE_HEADERS, json=payload)
    assert response.status_code == 202
    return int(response.json()["result_version_id"])


def seed_history_window(
    client: TestClient,
    tmp_path: Path,
    *,
    camera_id: int,
    stream_session_id: int,
    include_secondary_camera: bool = False,
    secondary_camera_id: int | None = None,
    secondary_overlay_state: str = "ready",
) -> int:
    with SessionLocal() as session:
        primary_camera = session.get(Camera, camera_id)
        assert primary_camera is not None
        primary_slug = primary_camera.slug

    _replace_camera_recordings(
        tmp_path,
        camera_id=camera_id,
        stream_session_id=stream_session_id,
    )
    result_version_id = _ingest_history_results(
        client,
        camera_id=camera_id,
        stream_session_id=stream_session_id,
        camera_slug=primary_slug,
        batch_sequence=1,
    )

    if include_secondary_camera:
        assert secondary_camera_id is not None
        secondary_stream_session_id = lookup_active_stream_session_id(secondary_camera_id)
        with SessionLocal() as session:
            secondary_camera = session.get(Camera, secondary_camera_id)
            assert secondary_camera is not None
            secondary_slug = secondary_camera.slug
        _replace_camera_recordings(
            tmp_path,
            camera_id=secondary_camera_id,
            stream_session_id=secondary_stream_session_id,
        )
        if secondary_overlay_state == "ready":
            _ingest_history_results(
                client,
                camera_id=secondary_camera_id,
                stream_session_id=secondary_stream_session_id,
                camera_slug=secondary_slug,
                batch_sequence=2,
            )

    return result_version_id


def build_second_history_headers(client: TestClient) -> dict[str, str]:
    with SessionLocal() as session:
        seed_user(
            session,
            email="history-peer@citymot.io",
            password="history-peer-pass",
            display_name="History Peer",
            permission_slugs=["overview:view", "history:view"],
            role_slug="history_peer",
            role_name="History Peer",
        )

    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": "history-peer@citymot.io", "password": "history-peer-pass"},
    )
    assert login_response.status_code == 200
    return bearer_headers(str(login_response.json()["access_token"]))


def build_no_history_permission_headers(client: TestClient) -> dict[str, str]:
    with SessionLocal() as session:
        seed_readonly_user(session)

    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": "viewer@citymot.io", "password": "viewer-pass"},
    )
    assert login_response.status_code == 200
    return bearer_headers(str(login_response.json()["access_token"]))


def test_history_export_models_are_registered() -> None:
    assert HistoryExportJob.__tablename__ == "history_export_jobs"
    assert HistoryExportAsset.__tablename__ == "history_export_assets"
    assert HistoryExportAsset.__table__.c.export_job_id.unique is True


def test_phase_seven_migration_creates_history_export_constraints_and_indexes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase7_history.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)

    command.upgrade(build_alembic_config(), "head")

    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        job_check_constraints = {
            constraint["name"]
            for constraint in inspector.get_check_constraints("history_export_jobs")
            if constraint["name"] is not None
        }
        job_indexes = {
            tuple(index["column_names"])
            for index in inspector.get_indexes("history_export_jobs")
        }
        asset_indexes = {
            tuple(index["column_names"]): bool(index["unique"])
            for index in inspector.get_indexes("history_export_assets")
        }
    finally:
        engine.dispose()

    assert "ck_history_export_jobs_history_export_kind" in job_check_constraints
    assert "ck_history_export_jobs_history_export_status" in job_check_constraints
    assert ("requested_by_user_id",) in job_indexes
    assert ("export_kind",) in job_indexes
    assert ("primary_camera_id",) in job_indexes
    assert ("anchor_at",) in job_indexes
    assert ("result_version_id",) in job_indexes
    assert ("status",) in job_indexes
    assert ("export_job_id",) in asset_indexes
    assert asset_indexes[("export_job_id",)] is True


def test_history_workspace_returns_primary_secondary_timelines_and_anchor_marker(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    result_version_id = seed_history_window(
        client,
        tmp_path,
        camera_id=camera_id,
        stream_session_id=stream_session_id,
        include_secondary_camera=True,
        secondary_camera_id=camera_ids[1],
        secondary_overlay_state="no_overlay",
    )

    response = client.get(
        "/api/v1/history/workspace",
        headers=headers,
        params=[
            ("camera_ids", str(camera_id)),
            ("camera_ids", str(camera_ids[1])),
            ("anchor_at", _format_api_datetime(HISTORY_ANCHOR_AT)),
            ("result_version_id", str(result_version_id)),
        ],
    )

    assert response.status_code == 200
    body = response.json()
    assert body["selection"]["primary_camera_id"] == camera_id
    assert body["selection"]["camera_ids"] == [camera_id, camera_ids[1]]
    assert body["selection"]["result_version_id"] == result_version_id
    assert body["primary_channel"]["camera_id"] == camera_id
    assert body["secondary_channels"][0]["camera_id"] == camera_ids[1]
    assert body["timelines"][0]["anchor_at"] == _format_api_datetime(HISTORY_ANCHOR_AT)
    assert any(item["kind"] == "recording_segment" for item in body["timelines"][0]["items"])
    assert any(item["kind"] == "playback_gap" for item in body["timelines"][0]["items"])
    assert any(item["kind"] == "result_coverage" for item in body["timelines"][0]["items"])
    assert body["secondary_channels"][0]["channel_state"] == "no_overlay"
    assert body["detail_summary"]["primary_camera_id"] == camera_id
    assert body["selected_result_version"]["id"] == result_version_id
    assert body["selected_result_version"]["availability_state"] == "covered"
    assert any(version["slug"] == "realtime" for version in body["available_result_versions"])
    assert body["recent_analysis_jobs"] == []
    assert body["analysis_job_capabilities"] == {"create": True, "poll": True}
    assert body["track_search_capabilities"] == {"search": True, "detail": True}
    assert any(media["playlist_url"].startswith("/api/v1/history/media/cameras/") for media in body["media"])


def test_history_workspace_filters_overlay_to_recording_stream_session(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    result_version_id = seed_history_window(
        client,
        tmp_path,
        camera_id=camera_id,
        stream_session_id=stream_session_id,
    )

    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        assert camera is not None
        duplicate_stream_session = StreamSession(
            camera_id=camera_id,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={
                "source_type": "simulated_edge",
                "resolved_uri": f"videos/{camera.slug}.mp4",
                "health_state": "healthy",
                "last_error": None,
            },
            started_at=HISTORY_BASE + timedelta(minutes=1),
            last_heartbeat_at=HISTORY_BASE + timedelta(minutes=1, seconds=5),
        )
        session.add(duplicate_stream_session)
        session.commit()
        duplicate_stream_session_id = duplicate_stream_session.id
        camera_slug = camera.slug

    _ingest_history_results(
        client,
        camera_id=camera_id,
        stream_session_id=duplicate_stream_session_id,
        camera_slug=camera_slug,
        batch_sequence=9,
    )

    response = client.get(
        "/api/v1/history/workspace",
        headers=headers,
        params={
            "camera_ids": camera_id,
            "anchor_at": _format_api_datetime(HISTORY_CLIP_READY_START),
            "result_version_id": str(result_version_id),
        },
    )

    assert response.status_code == 200
    body = response.json()
    primary_overlay = next(overlay for overlay in body["overlays"] if overlay["camera_id"] == camera_id)
    track_ids = {
        track["track_id"]
        for frame in primary_overlay["frames"]
        for track in frame["tracks"]
    }

    assert track_ids == {101, 102}
    assert len(primary_overlay["frames"]) == 2


def test_history_workspace_recent_analysis_jobs_use_real_updated_at(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(
        client,
        tmp_path,
        camera_id=camera_id,
        stream_session_id=stream_session_id,
    )

    with SessionLocal() as session:
        operator_user_id = session.scalar(select(User.id).where(User.email == "operator@citymot.io"))
        assert operator_user_id is not None
        target_version = AnalysisResultVersion(
            slug="offline-history-recent-v1",
            source_type="offline_reanalysis",
            display_name="Offline History Recent V1",
            is_active=False,
        )
        session.add(target_version)
        session.flush()
        created_at = HISTORY_BASE - timedelta(minutes=5)
        started_at = HISTORY_BASE - timedelta(minutes=4)
        finished_at = HISTORY_BASE - timedelta(minutes=3)
        updated_at = HISTORY_BASE - timedelta(minutes=1)
        session.add(
            AnalysisJob(
                requested_by_user_id=operator_user_id,
                job_type="offline_reanalysis",
                status="failed",
                primary_camera_id=camera_id,
                requested_camera_ids=[camera_id],
                requested_anchor_at=HISTORY_ANCHOR_AT,
                window_start=HISTORY_ANCHOR_AT - timedelta(seconds=6),
                window_end=HISTORY_ANCHOR_AT + timedelta(seconds=6),
                base_result_version_id=None,
                target_result_version_id=target_version.id,
                progress_percent=90,
                failure_reason="late update",
                failure_stage="result_ingest",
                created_at=created_at,
                started_at=started_at,
                finished_at=finished_at,
                updated_at=updated_at,
            )
        )
        session.commit()

    response = client.get(
        "/api/v1/history/workspace",
        headers=headers,
        params={
            "camera_ids": camera_id,
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert len(body["recent_analysis_jobs"]) == 1
    assert body["recent_analysis_jobs"][0]["updated_at"] == _format_api_datetime(updated_at)


def test_history_workspace_media_urls_use_configured_api_prefix(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_API_PREFIX", "/custom")
    monkeypatch.setenv("CITYMOT_EDGE_INGEST_TOKEN", "phase5-edge-token")
    client = build_client_with_seeded_canonical_roles(monkeypatch, tmp_path)
    settings = get_settings()
    assert settings.api_prefix == "/custom"

    with SessionLocal() as session:
        seed_canonical_role_user(
            session,
            role_slug="monitoring_operator",
            email="operator@citymot.io",
            password="operator-pass",
            display_name="Monitoring Operator",
        )

    login_response = client.post(
        f"{settings.api_prefix}/auth/login",
        json={"email": "operator@citymot.io", "password": "operator-pass"},
    )
    assert login_response.status_code == 200
    headers = bearer_headers(str(login_response.json()["access_token"]))

    camera_id, stream_session_id = seed_result_targets()
    camera_ids = [camera_id, *seed_additional_realtime_channels()]
    result_version_id = seed_history_window(
        client,
        tmp_path,
        camera_id=camera_id,
        stream_session_id=stream_session_id,
        include_secondary_camera=True,
        secondary_camera_id=camera_ids[1],
        secondary_overlay_state="no_overlay",
    )

    response = client.get(
        f"{settings.api_prefix}/history/workspace",
        headers=headers,
        params=[
            ("camera_ids", str(camera_id)),
            ("camera_ids", str(camera_ids[1])),
            ("anchor_at", _format_api_datetime(HISTORY_ANCHOR_AT)),
            ("result_version_id", str(result_version_id)),
        ],
    )

    assert response.status_code == 200
    playlist_urls = [media["playlist_url"] for media in response.json()["media"]]
    assert playlist_urls
    assert all(url.startswith("/custom/history/media/cameras/") for url in playlist_urls)


def test_history_workspace_defaults_when_handoff_params_are_missing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.get("/api/v1/history/workspace", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["selection"]["primary_camera_id"] == camera_id
    assert body["selection"]["camera_ids"] == [camera_id]
    assert body["selection"]["anchor_at"].endswith("Z")


def test_history_workspace_defaults_to_active_monitoring_result_version_when_request_omits_result_version_id(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    realtime_result_version_id = seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        assert camera is not None
        camera_slug = camera.slug

    _ingest_history_results(
        client,
        camera_id=camera_id,
        stream_session_id=stream_session_id,
        camera_slug=camera_slug,
        batch_sequence=9,
        result_source_type="offline_reanalysis",
        result_version_slug="history-offline-future",
        frame_timestamps_ms=(20000, 22000),
    )

    with SessionLocal() as session:
        active_session = session.get(StreamSession, stream_session_id)
        assert active_session is not None
        active_session.active_result_version_id = realtime_result_version_id
        session.commit()

    response = client.get(
        "/api/v1/history/workspace",
        headers=headers,
        params=[("camera_ids", str(camera_id))],
    )

    assert response.status_code == 200
    body = response.json()
    assert body["selection"]["result_version_id"] == realtime_result_version_id
    # Default anchor lands at the start of the latest finalized recording
    # segment (seg 1 at HISTORY_BASE+16s) so the forward playback window
    # begins on real footage rather than a gap.
    assert body["selection"]["anchor_at"] == _format_api_datetime(HISTORY_BASE + timedelta(seconds=16))
    assert body["selected_result_version"]["id"] == realtime_result_version_id
    assert body["overlays"][0]["result_version_id"] == realtime_result_version_id
    assert body["detail_summary"]["active_monitoring_result_version_id"] == realtime_result_version_id
    assert body["detail_summary"]["active_monitoring_result_version_slug"] == "realtime"

    active_option = next(version for version in body["available_result_versions"] if version["id"] == realtime_result_version_id)
    assert active_option["selected"] is True
    assert active_option["is_active_monitoring_version"] is True


def test_history_workspace_prefers_binding_over_stale_legacy_active_result_version(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    realtime_result_version_id = seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        assert camera is not None
        camera_slug = camera.slug

    stale_result_version_id = _ingest_history_results(
        client,
        camera_id=camera_id,
        stream_session_id=stream_session_id,
        camera_slug=camera_slug,
        batch_sequence=12,
        result_source_type="offline_reanalysis",
        result_version_slug="history-stale-selection",
        frame_timestamps_ms=(16000, 18000),
    )

    with SessionLocal() as session:
        active_session = session.get(StreamSession, stream_session_id)
        assert active_session is not None
        _set_analysis_binding_state(
            session,
            stream_session=active_session,
            analysis_state="ready_with_overlay",
            analysis_origin="realtime",
            active_result_version_id=realtime_result_version_id,
            active_analysis_job_id=None,
            analysis_failure_stage=None,
            analysis_failure_reason=None,
        )
        active_session.active_result_version_id = stale_result_version_id
        active_session.analysis_origin = "auto_startup"
        session.commit()

    response = client.get(
        "/api/v1/history/workspace",
        headers=headers,
        params=[("camera_ids", str(camera_id))],
    )

    assert response.status_code == 200
    body = response.json()
    assert body["selection"]["result_version_id"] == realtime_result_version_id
    assert body["selected_result_version"]["id"] == realtime_result_version_id
    assert body["detail_summary"]["active_monitoring_result_version_id"] == realtime_result_version_id
    assert body["detail_summary"]["active_monitoring_result_origin"] == "realtime"


def test_history_workspace_explicit_result_version_preserves_manual_selection_and_reports_active_monitoring_result_version(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    realtime_result_version_id = seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        assert camera is not None
        camera_slug = camera.slug

    manual_result_version_id = _ingest_history_results(
        client,
        camera_id=camera_id,
        stream_session_id=stream_session_id,
        camera_slug=camera_slug,
        batch_sequence=7,
        result_source_type="offline_reanalysis",
        result_version_slug="history-manual-v1",
    )

    with SessionLocal() as session:
        active_session = session.get(StreamSession, stream_session_id)
        assert active_session is not None
        active_session.active_result_version_id = realtime_result_version_id
        session.commit()

    response = client.get(
        "/api/v1/history/workspace",
        headers=headers,
        params=[
            ("camera_ids", str(camera_id)),
            ("anchor_at", _format_api_datetime(HISTORY_ANCHOR_AT)),
            ("result_version_id", str(manual_result_version_id)),
        ],
    )

    assert response.status_code == 200
    body = response.json()
    assert body["selection"]["result_version_id"] == manual_result_version_id
    assert body["selected_result_version"]["id"] == manual_result_version_id
    assert body["overlays"][0]["result_version_id"] == manual_result_version_id
    assert body["detail_summary"]["result_version_id"] == manual_result_version_id
    assert body["detail_summary"]["result_version_slug"] == "history-manual-v1"
    assert body["detail_summary"]["active_monitoring_result_version_id"] == realtime_result_version_id
    assert body["detail_summary"]["active_monitoring_result_version_slug"] == "realtime"

    active_option = next(version for version in body["available_result_versions"] if version["id"] == realtime_result_version_id)
    manual_option = next(version for version in body["available_result_versions"] if version["id"] == manual_result_version_id)
    assert active_option["selected"] is False
    assert active_option["is_active_monitoring_version"] is True
    assert manual_option["selected"] is True
    assert manual_option["is_active_monitoring_version"] is False


def test_history_workspace_keeps_inactive_active_monitoring_version_visible_when_manual_version_is_selected(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    realtime_result_version_id = seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        assert camera is not None
        camera_slug = camera.slug

    manual_result_version_id = _ingest_history_results(
        client,
        camera_id=camera_id,
        stream_session_id=stream_session_id,
        camera_slug=camera_slug,
        batch_sequence=11,
        result_source_type="offline_reanalysis",
        result_version_slug="history-manual-v2",
    )

    with SessionLocal() as session:
        active_session = session.get(StreamSession, stream_session_id)
        active_version = session.get(AnalysisResultVersion, realtime_result_version_id)
        assert active_session is not None
        assert active_version is not None
        active_session.active_result_version_id = realtime_result_version_id
        active_version.is_active = False
        session.commit()

    response = client.get(
        "/api/v1/history/workspace",
        headers=headers,
        params=[
            ("camera_ids", str(camera_id)),
            ("anchor_at", _format_api_datetime(HISTORY_ANCHOR_AT)),
            ("result_version_id", str(manual_result_version_id)),
        ],
    )

    assert response.status_code == 200
    body = response.json()
    active_option = next(version for version in body["available_result_versions"] if version["id"] == realtime_result_version_id)
    manual_option = next(version for version in body["available_result_versions"] if version["id"] == manual_result_version_id)

    assert body["detail_summary"]["active_monitoring_result_version_id"] == realtime_result_version_id
    assert active_option["is_active_monitoring_version"] is True
    assert active_option["selected"] is False
    assert manual_option["selected"] is True


def test_history_workspace_rejects_invalid_explicit_camera_ids(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, _stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    invalid_camera_id = max(camera_ids) + 999

    response = client.get(
        "/api/v1/history/workspace",
        headers=headers,
        params=[
            ("camera_ids", str(camera_id)),
            ("camera_ids", str(invalid_camera_id)),
        ],
    )

    assert response.status_code == 404
    assert str(invalid_camera_id) in str(response.json()["detail"])


def test_history_timeline_clips_recording_items_to_requested_window(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    result_version_id = seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)
    window_start = HISTORY_BASE + timedelta(seconds=10)
    window_end = HISTORY_BASE + timedelta(seconds=12)

    response = client.get(
        f"/api/v1/history/cameras/{camera_id}/timeline",
        headers=headers,
        params={
            "start": _format_api_datetime(window_start),
            "end": _format_api_datetime(window_end),
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "result_version_id": str(result_version_id),
        },
    )

    assert response.status_code == 200
    recording_items = [item for item in response.json()["items"] if item["kind"] == "recording_segment"]
    assert len(recording_items) == 1
    assert recording_items[0]["start_timestamp"] == _format_api_datetime(window_start)
    assert recording_items[0]["end_timestamp"] == _format_api_datetime(window_end)


@pytest.mark.parametrize(
    ("endpoint", "params_builder"),
    [
        (
            "/api/v1/history/workspace",
            lambda camera_id: [
                ("camera_ids", str(camera_id)),
                ("anchor_at", _format_api_datetime(HISTORY_ANCHOR_AT)),
            ],
        ),
        (
            "/api/v1/history/cameras/{camera_id}/timeline",
            lambda _camera_id: {
                "start": _format_api_datetime(HISTORY_CLIP_READY_START),
                "end": _format_api_datetime(HISTORY_CLIP_READY_END),
                "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            },
        ),
        (
            "/api/v1/history/cameras/{camera_id}/overlay",
            lambda _camera_id: {
                "start": _format_api_datetime(HISTORY_CLIP_READY_START),
                "end": _format_api_datetime(HISTORY_CLIP_READY_END),
            },
        ),
    ],
)
def test_history_read_endpoints_reject_unknown_result_version(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    endpoint: str,
    params_builder,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)
    invalid_result_version_id = 99_999

    request_params = params_builder(camera_id)
    if isinstance(request_params, dict):
        request_params["result_version_id"] = str(invalid_result_version_id)
    else:
        request_params.append(("result_version_id", str(invalid_result_version_id)))

    response = client.get(
        endpoint.format(camera_id=camera_id),
        headers=headers,
        params=request_params,
    )

    assert response.status_code == 404
    assert response.json()["detail"] == f"Result version {invalid_result_version_id} does not exist"


def test_history_overlay_returns_404_for_unknown_camera(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)
    invalid_camera_id = camera_id + 10_000

    response = client.get(
        f"/api/v1/history/cameras/{invalid_camera_id}/overlay",
        headers=headers,
        params={
            "start": _format_api_datetime(HISTORY_CLIP_READY_START),
            "end": _format_api_datetime(HISTORY_CLIP_READY_END),
        },
    )

    assert response.status_code == 404
    assert response.json()["detail"] == f"Camera {invalid_camera_id} does not exist"


@pytest.mark.parametrize("endpoint", ["timeline", "overlay"])
def test_history_read_endpoints_reject_windows_longer_than_configured_max(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    endpoint: str,
) -> None:
    monkeypatch.setenv("CITYMOT_HISTORY_MAX_WINDOW_SECONDS", "5")
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)
    response = client.get(
        f"/api/v1/history/cameras/{camera_id}/{endpoint}",
        headers=headers,
        params={
            "start": _format_api_datetime(HISTORY_BASE + timedelta(seconds=8)),
            "end": _format_api_datetime(HISTORY_BASE + timedelta(seconds=14)),
            **({"anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT)} if endpoint == "timeline" else {}),
        },
    )

    assert response.status_code == 422
    assert "5" in str(response.json()["detail"])


def test_history_media_playlist_requires_scoped_ticket(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    workspace_response = client.get(
        "/api/v1/history/workspace",
        headers=headers,
        params=[("camera_ids", str(camera_id)), ("anchor_at", _format_api_datetime(HISTORY_ANCHOR_AT))],
    )
    assert workspace_response.status_code == 200
    playlist_url = workspace_response.json()["primary_channel"]["media"]["playlist_url"]

    playlist_response = client.get(playlist_url)
    assert playlist_response.status_code == 200
    assert "#EXTM3U" in playlist_response.text

    forbidden = client.get(f"/api/v1/history/media/cameras/{camera_id}/primary/index.m3u8")
    assert forbidden.status_code == 403


def test_history_media_playlist_rejects_expired_ticket_and_workspace_refresh_returns_fresh_ticket(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    first_workspace = client.get(
        "/api/v1/history/workspace",
        headers=headers,
        params=[("camera_ids", str(camera_id)), ("anchor_at", _format_api_datetime(HISTORY_ANCHOR_AT))],
    )
    assert first_workspace.status_code == 200
    first_playlist_url = first_workspace.json()["primary_channel"]["media"]["playlist_url"]

    valid_ticket = _issue_history_media_ticket(
        camera_id=camera_id,
        profile="primary",
        window_start=HISTORY_GAP_FAILURE_START,
        window_end=HISTORY_GAP_FAILURE_END,
        expires_at=datetime.now(UTC) + timedelta(seconds=30),
    )
    valid_payload = decode_history_media_ticket(valid_ticket)
    assert valid_payload.camera_id == camera_id
    assert valid_payload.profile == "primary"

    expired_ticket = _issue_history_media_ticket(
        camera_id=camera_id,
        profile="primary",
        window_start=HISTORY_GAP_FAILURE_START,
        window_end=HISTORY_GAP_FAILURE_END,
        expires_at=datetime.now(UTC) - timedelta(seconds=30),
    )
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_history_media_ticket(expired_ticket)

    expired_response = client.get(
        f"/api/v1/history/media/cameras/{camera_id}/primary/index.m3u8",
        params={"ticket": expired_ticket},
    )
    assert expired_response.status_code == 403

    refreshed_workspace = client.get(
        "/api/v1/history/workspace",
        headers=headers,
        params=[("camera_ids", str(camera_id)), ("anchor_at", _format_api_datetime(HISTORY_ANCHOR_AT))],
    )
    assert refreshed_workspace.status_code == 200
    refreshed_playlist_url = refreshed_workspace.json()["primary_channel"]["media"]["playlist_url"]

    assert refreshed_playlist_url != first_playlist_url
    assert parse_qs(urlparse(refreshed_playlist_url).query)["ticket"][0]


def test_history_media_segments_remain_fetchable_after_short_realtime_ticket_ttl(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_MEDIA_TICKET_TTL_SECONDS", "1")
    monkeypatch.setenv("CITYMOT_HISTORY_DEFAULT_WINDOW_SECONDS", "2")
    monkeypatch.setenv("CITYMOT_HISTORY_MAX_WINDOW_SECONDS", "2")
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    issued_at = datetime.now(UTC)
    assert history_media_ticket_expires_at(
        window_start=HISTORY_BASE + timedelta(seconds=11),
        window_end=HISTORY_BASE + timedelta(seconds=13),
        issued_at=issued_at,
    ) > issued_at + timedelta(seconds=2)

    workspace_response = client.get(
        "/api/v1/history/workspace",
        headers=headers,
        params=[("camera_ids", str(camera_id)), ("anchor_at", _format_api_datetime(HISTORY_ANCHOR_AT))],
    )
    assert workspace_response.status_code == 200

    playlist_url = workspace_response.json()["primary_channel"]["media"]["playlist_url"]
    playlist_response = client.get(playlist_url)
    assert playlist_response.status_code == 200

    first_segment_url = next(
        line.strip()
        for line in playlist_response.text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    )

    time.sleep(2.2)

    segment_response = client.get(urljoin(playlist_url, first_segment_url))
    assert segment_response.status_code == 200
    assert segment_response.content


def test_history_media_resolves_existing_assets_without_rematerializing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    client, _headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    provider = HistorySegmentHlsProvider()
    provider._state_cache.clear()

    try:
        with SessionLocal() as session:
            camera = session.get(Camera, camera_id)
            assert camera is not None
            playlist_path = provider.resolve_asset_path(
                session,
                camera_id=camera_id,
                camera_slug=camera.slug,
                stream_session_id=None,
                profile="primary",
                window_start=HISTORY_CLIP_READY_START,
                window_end=HISTORY_CLIP_READY_END,
                asset_name="index.m3u8",
            )
            first_asset_name = next(
                line.strip()
                for line in playlist_path.read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.startswith("#")
            )

            provider._state_cache.clear()

            def fail_if_rematerialized(**_kwargs) -> None:
                raise AssertionError("existing history HLS assets should be reused")

            monkeypatch.setattr(provider, "_ensure_transport_segment", fail_if_rematerialized)

            assert provider.resolve_asset_path(
                session,
                camera_id=camera_id,
                camera_slug=camera.slug,
                stream_session_id=None,
                profile="primary",
                window_start=HISTORY_CLIP_READY_START,
                window_end=HISTORY_CLIP_READY_END,
                asset_name="index.m3u8",
            ) == playlist_path
            assert provider.resolve_asset_path(
                session,
                camera_id=camera_id,
                camera_slug=camera.slug,
                stream_session_id=None,
                profile="primary",
                window_start=HISTORY_CLIP_READY_START,
                window_end=HISTORY_CLIP_READY_END,
                asset_name=first_asset_name,
            ) == playlist_path.parent / first_asset_name
    finally:
        provider._state_cache.clear()


def test_history_workspace_handoff_params_do_not_bypass_history_view_permission(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, _operator_headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    forbidden_headers = build_no_history_permission_headers(client)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.get(
        "/api/v1/history/workspace",
        headers=forbidden_headers,
        params=[("camera_ids", str(camera_id)), ("anchor_at", _format_api_datetime(HISTORY_ANCHOR_AT))],
    )

    assert response.status_code == 403


def test_history_workspace_fetches_overlay_once_per_selected_camera(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    overlay_calls = 0
    original_query = history_service.query_camera_result_overlay

    def counting_query(*args: object, **kwargs: object):
        nonlocal overlay_calls
        overlay_calls += 1
        return original_query(*args, **kwargs)

    monkeypatch.setattr(history_service, "query_camera_result_overlay", counting_query)

    response = client.get(
        "/api/v1/history/workspace",
        headers=headers,
        params=[("camera_ids", str(camera_id)), ("anchor_at", _format_api_datetime(HISTORY_ANCHOR_AT))],
    )

    assert response.status_code == 200
    assert overlay_calls == 1


def test_history_export_job_is_created_pending_then_reads_ready_with_protected_asset_download(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.post(
        "/api/v1/history/exports",
        headers=headers,
        json={
            "export_kind": "snapshot",
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "window_start": _format_api_datetime(HISTORY_GAP_FAILURE_START),
            "window_end": _format_api_datetime(HISTORY_GAP_FAILURE_END),
            "include_overlays": True,
        },
    )

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "pending"
    assert body["asset"] is None

    status_response = client.get(f"/api/v1/history/exports/{body['id']}", headers=headers)
    assert status_response.status_code == 200
    status_body = status_response.json()
    assert status_body["status"] == "ready"
    assert status_body["asset"]["content_type"].startswith("image/")

    asset_response = client.get(f"/api/v1/history/exports/{status_body['id']}/asset", headers=headers)
    assert asset_response.status_code == 200
    assert asset_response.headers["content-type"].startswith("image/")
    assert asset_response.content


def test_history_export_creation_rejects_windows_longer_than_configured_max(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_HISTORY_MAX_WINDOW_SECONDS", "5")
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.post(
        "/api/v1/history/exports",
        headers=headers,
        json={
            "export_kind": "snapshot",
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "window_start": _format_api_datetime(HISTORY_BASE + timedelta(seconds=8)),
            "window_end": _format_api_datetime(HISTORY_BASE + timedelta(seconds=14)),
            "include_overlays": True,
        },
    )

    assert response.status_code == 422
    assert "5" in str(response.json()["detail"])


@pytest.mark.parametrize("export_kind", ["snapshot", "clip"])
def test_history_export_creation_rejects_anchor_outside_requested_window(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    export_kind: str,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.post(
        "/api/v1/history/exports",
        headers=headers,
        json={
            "export_kind": export_kind,
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(HISTORY_BASE + timedelta(seconds=9)),
            "window_start": _format_api_datetime(HISTORY_CLIP_READY_START),
            "window_end": _format_api_datetime(HISTORY_CLIP_READY_END),
            "include_overlays": True,
        },
    )

    assert response.status_code == 422
    assert "anchor_at" in str(response.json()["detail"])


@pytest.mark.parametrize("export_kind", ["snapshot", "clip"])
def test_history_export_creation_rejects_anchor_at_window_end_boundary(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    export_kind: str,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.post(
        "/api/v1/history/exports",
        headers=headers,
        json={
            "export_kind": export_kind,
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(HISTORY_CLIP_READY_END),
            "window_start": _format_api_datetime(HISTORY_CLIP_READY_START),
            "window_end": _format_api_datetime(HISTORY_CLIP_READY_END),
            "include_overlays": True,
        },
    )

    assert response.status_code == 422
    assert "anchor_at" in str(response.json()["detail"])


def test_history_export_creation_rejects_unknown_primary_camera(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, _stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    safe_client = TestClient(client.app, raise_server_exceptions=False)
    invalid_camera_id = camera_id + 10_000

    response = safe_client.post(
        "/api/v1/history/exports",
        headers=headers,
        json={
            "export_kind": "snapshot",
            "primary_camera_id": invalid_camera_id,
            "camera_ids": [invalid_camera_id],
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "window_start": _format_api_datetime(HISTORY_CLIP_READY_START),
            "window_end": _format_api_datetime(HISTORY_CLIP_READY_END),
            "include_overlays": True,
        },
    )

    assert response.status_code == 404
    assert response.json()["detail"] == f"Camera {invalid_camera_id} does not exist"


def test_history_export_creation_rejects_unknown_result_version(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, _stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    safe_client = TestClient(client.app, raise_server_exceptions=False)
    invalid_result_version_id = 99_999

    response = safe_client.post(
        "/api/v1/history/exports",
        headers=headers,
        json={
            "export_kind": "snapshot",
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "window_start": _format_api_datetime(HISTORY_CLIP_READY_START),
            "window_end": _format_api_datetime(HISTORY_CLIP_READY_END),
            "include_overlays": True,
            "result_version_id": invalid_result_version_id,
        },
    )

    assert response.status_code == 404
    assert response.json()["detail"] == f"Result version {invalid_result_version_id} does not exist"


def test_history_export_asset_rejects_non_owner_download(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, owner_headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    intruder_headers = build_second_history_headers(client)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.post(
        "/api/v1/history/exports",
        headers=owner_headers,
        json={
            "export_kind": "snapshot",
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "window_start": _format_api_datetime(HISTORY_CLIP_READY_START),
            "window_end": _format_api_datetime(HISTORY_CLIP_READY_END),
            "include_overlays": True,
        },
    )
    assert response.status_code == 202
    export_id = int(response.json()["id"])

    owner_status = client.get(f"/api/v1/history/exports/{export_id}", headers=owner_headers)
    assert owner_status.status_code == 200
    assert owner_status.json()["status"] == "ready"

    intruder_response = client.get(
        f"/api/v1/history/exports/{export_id}/asset",
        headers=intruder_headers,
    )
    assert intruder_response.status_code == 404


def test_history_clip_export_job_reads_ready_with_protected_clip_download(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.post(
        "/api/v1/history/exports",
        headers=headers,
        json={
            "export_kind": "clip",
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "window_start": _format_api_datetime(HISTORY_CLIP_READY_START),
            "window_end": _format_api_datetime(HISTORY_CLIP_READY_END),
            "include_overlays": True,
        },
    )

    assert response.status_code == 202
    status_response = client.get(f"/api/v1/history/exports/{response.json()['id']}", headers=headers)
    assert status_response.status_code == 200
    status_body = status_response.json()
    assert status_body["status"] == "ready"
    assert status_body["asset"]["content_type"] == "video/mp4"

    asset_response = client.get(
        f"/api/v1/history/exports/{status_body['id']}/asset",
        headers=headers,
    )
    assert asset_response.status_code == 200
    assert asset_response.headers["content-type"] == "video/mp4"
    assert asset_response.content


def test_history_clip_export_preserves_source_fps_for_duration(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_HISTORY_EXPORTS_ROOT", str(tmp_path / "history-exports"))
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    clip_start = HISTORY_BASE + timedelta(seconds=10)
    clip_end = HISTORY_BASE + timedelta(seconds=11)
    _replace_camera_recordings_with_render_specs(
        tmp_path,
        camera_id=camera_id,
        segment_specs=[(stream_session_id, 0, clip_start, clip_end, 10, 10.0)],
    )

    response = client.post(
        "/api/v1/history/exports",
        headers=headers,
        json={
            "export_kind": "clip",
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(clip_start + timedelta(milliseconds=500)),
            "window_start": _format_api_datetime(clip_start),
            "window_end": _format_api_datetime(clip_end),
            "include_overlays": False,
        },
    )

    assert response.status_code == 202
    export_id = int(response.json()["id"])
    status_response = client.get(f"/api/v1/history/exports/{export_id}", headers=headers)
    assert status_response.status_code == 200
    assert status_response.json()["status"] == "ready"

    with SessionLocal() as session:
        asset = session.scalar(select(HistoryExportAsset).where(HistoryExportAsset.export_job_id == export_id))
        assert asset is not None
        duration_seconds = _read_video_duration_seconds(Path(asset.storage_path))

    assert duration_seconds == pytest.approx(1.0, abs=0.25)


def test_history_clip_export_cleans_staged_frames_after_success(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_HISTORY_EXPORTS_ROOT", str(tmp_path / "history-exports"))
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.post(
        "/api/v1/history/exports",
        headers=headers,
        json={
            "export_kind": "clip",
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "window_start": _format_api_datetime(HISTORY_CLIP_READY_START),
            "window_end": _format_api_datetime(HISTORY_CLIP_READY_END),
            "include_overlays": False,
        },
    )
    assert response.status_code == 202
    export_id = int(response.json()["id"])

    status_response = client.get(f"/api/v1/history/exports/{export_id}", headers=headers)
    assert status_response.status_code == 200
    assert status_response.json()["status"] == "ready"

    with SessionLocal() as session:
        asset = session.scalar(select(HistoryExportAsset).where(HistoryExportAsset.export_job_id == export_id))
        assert asset is not None
        assert not (Path(asset.storage_path).parent / "frames").exists()


def test_history_export_asset_expiry_is_based_on_materialization_time(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_HISTORY_EXPORTS_ROOT", str(tmp_path / "history-exports"))
    monkeypatch.setenv("CITYMOT_HISTORY_EXPORT_ASSET_TTL_SECONDS", "600")
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.post(
        "/api/v1/history/exports",
        headers=headers,
        json={
            "export_kind": "snapshot",
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "window_start": _format_api_datetime(HISTORY_CLIP_READY_START),
            "window_end": _format_api_datetime(HISTORY_CLIP_READY_END),
            "include_overlays": True,
        },
    )
    assert response.status_code == 202
    export_id = int(response.json()["id"])

    with SessionLocal() as session:
        job = session.get(HistoryExportJob, export_id)
        assert job is not None
        job.created_at = datetime.now(UTC) - timedelta(hours=2)
        session.add(job)
        session.commit()

    status_response = client.get(f"/api/v1/history/exports/{export_id}", headers=headers)

    assert status_response.status_code == 200
    status_body = status_response.json()
    assert status_body["status"] == "ready"
    assert status_body["asset"] is not None
    expires_at = datetime.fromisoformat(str(status_body["asset"]["expires_at"]).replace("Z", "+00:00"))
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    assert expires_at > datetime.now(UTC) + timedelta(minutes=8)

    asset_response = client.get(f"/api/v1/history/exports/{export_id}/asset", headers=headers)
    assert asset_response.status_code == 200


def test_history_export_status_poll_is_idempotent_while_processing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_HISTORY_EXPORTS_ROOT", str(tmp_path / "history-exports"))
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.post(
        "/api/v1/history/exports",
        headers=headers,
        json={
            "export_kind": "snapshot",
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "window_start": _format_api_datetime(HISTORY_CLIP_READY_START),
            "window_end": _format_api_datetime(HISTORY_CLIP_READY_END),
            "include_overlays": True,
        },
    )
    assert response.status_code == 202
    export_id = int(response.json()["id"])

    with SessionLocal() as session:
        job = session.get(HistoryExportJob, export_id)
        assert job is not None
        job.status = "processing"
        session.add(job)
        session.commit()

    render_calls = 0

    def fail_if_rendered(*args: object, **kwargs: object) -> HistoryExportAsset:
        nonlocal render_calls
        render_calls += 1
        raise AssertionError("renderer should not be called while a job is already processing")

    monkeypatch.setattr(history_export_service, "materialize_snapshot_export", fail_if_rendered)

    status_response = client.get(f"/api/v1/history/exports/{export_id}", headers=headers)

    assert status_response.status_code == 200
    assert status_response.json()["status"] == "processing"
    assert render_calls == 0


def test_history_export_status_poll_claims_pending_job_once_under_concurrent_access(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_HISTORY_EXPORTS_ROOT", str(tmp_path / "history-exports"))
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.post(
        "/api/v1/history/exports",
        headers=headers,
        json={
            "export_kind": "snapshot",
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "window_start": _format_api_datetime(HISTORY_CLIP_READY_START),
            "window_end": _format_api_datetime(HISTORY_CLIP_READY_END),
            "include_overlays": True,
        },
    )
    assert response.status_code == 202
    export_id = int(response.json()["id"])

    with SessionLocal() as session:
        job = session.get(HistoryExportJob, export_id)
        assert job is not None
        user_id = job.requested_by_user_id

    original_get_owned_job = history_export_service._get_owned_job
    pending_read_lock = threading.Lock()
    pending_reads_released = threading.Event()
    render_lock = threading.Lock()
    pending_reads = 0
    render_calls = 0
    thread_errors: list[BaseException] = []
    thread_statuses: dict[str, str] = {}

    def synchronized_get_owned_job(db: object, *, export_job_id: int, user_id: int) -> HistoryExportJob:
        nonlocal pending_reads
        job = original_get_owned_job(db, export_job_id=export_job_id, user_id=user_id)
        should_wait = False
        with pending_read_lock:
            if job.id == export_id and job.status == "pending" and pending_reads < 2:
                pending_reads += 1
                should_wait = True
                if pending_reads == 2:
                    pending_reads_released.set()
        if should_wait:
            assert pending_reads_released.wait(timeout=2.0)
        return job

    def blocking_renderer(*args: object, **kwargs: object) -> HistoryExportAsset:
        nonlocal render_calls
        job = kwargs["job"]
        export_root = kwargs["export_root"]
        with render_lock:
            render_calls += 1
            call_number = render_calls

        asset_path = export_root / f"rendered-snapshot-{call_number}.jpg"
        asset_bytes = b"snapshot-bytes"
        asset_path.write_bytes(asset_bytes)
        return HistoryExportAsset(
            export_job_id=job.id,
            storage_path=str(asset_path),
            file_name=asset_path.name,
            content_type="image/jpeg",
            file_size_bytes=len(asset_bytes),
            checksum="0" * 64,
            expires_at=datetime.now(UTC) + timedelta(minutes=5),
        )

    monkeypatch.setattr(history_export_service, "_get_owned_job", synchronized_get_owned_job)
    monkeypatch.setattr(history_export_service, "materialize_snapshot_export", blocking_renderer)

    def poll_job(name: str) -> None:
        try:
            with SessionLocal() as session:
                job = history_export_service.process_history_export_job(
                    session,
                    export_job_id=export_id,
                    user_id=user_id,
                )
                thread_statuses[name] = str(job.status)
        except BaseException as error:  # pragma: no cover - assertion surface for thread failures
            thread_errors.append(error)

    first_poll = threading.Thread(target=poll_job, args=("first",))
    second_poll = threading.Thread(target=poll_job, args=("second",))

    first_poll.start()
    second_poll.start()
    first_poll.join(timeout=2.0)
    second_poll.join(timeout=2.0)

    assert not first_poll.is_alive()
    assert not second_poll.is_alive()
    assert thread_errors == []
    assert render_calls == 1
    assert set(thread_statuses.values()) <= {"processing", "ready"}
    assert list(thread_statuses.values()).count("ready") >= 1


def test_history_export_status_poll_keeps_processing_lease_fresh_while_renderer_runs(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_HISTORY_EXPORTS_ROOT", str(tmp_path / "history-exports"))
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.post(
        "/api/v1/history/exports",
        headers=headers,
        json={
            "export_kind": "snapshot",
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "window_start": _format_api_datetime(HISTORY_CLIP_READY_START),
            "window_end": _format_api_datetime(HISTORY_CLIP_READY_END),
            "include_overlays": True,
        },
    )
    assert response.status_code == 202
    export_id = int(response.json()["id"])

    with SessionLocal() as session:
        job = session.get(HistoryExportJob, export_id)
        assert job is not None
        user_id = job.requested_by_user_id

    original_claim_job_for_processing = history_export_service._claim_job_for_processing
    render_started = threading.Event()
    allow_render_finish = threading.Event()
    render_calls = 0
    thread_errors: list[BaseException] = []
    thread_statuses: dict[str, str] = {}

    monkeypatch.setattr(history_export_service, "_processing_heartbeat_interval_seconds", lambda: 0.2, raising=False)
    monkeypatch.setattr(history_export_service, "_processing_job_is_stale", lambda job: True)

    def blocking_renderer(*args: object, **kwargs: object) -> HistoryExportAsset:
        nonlocal render_calls
        render_calls += 1
        render_started.set()
        assert allow_render_finish.wait(timeout=5.0)
        job = kwargs["job"]
        export_root = kwargs["export_root"]
        asset_path = export_root / f"rendered-snapshot-{render_calls}.jpg"
        asset_bytes = b"snapshot-bytes"
        asset_path.write_bytes(asset_bytes)
        return HistoryExportAsset(
            export_job_id=job.id,
            storage_path=str(asset_path),
            file_name=asset_path.name,
            content_type="image/jpeg",
            file_size_bytes=len(asset_bytes),
            checksum="1" * 64,
            expires_at=datetime.now(UTC) + timedelta(minutes=5),
        )

    monkeypatch.setattr(history_export_service, "materialize_snapshot_export", blocking_renderer)

    def poll_job(name: str) -> None:
        try:
            with SessionLocal() as session:
                job = history_export_service.process_history_export_job(
                    session,
                    export_job_id=export_id,
                    user_id=user_id,
                )
                thread_statuses[name] = str(job.status)
        except BaseException as error:  # pragma: no cover - assertion surface for thread failures
            thread_errors.append(error)

    first_poll = threading.Thread(target=poll_job, args=("first",))
    second_poll = threading.Thread(target=poll_job, args=("second",))

    first_poll.start()
    assert render_started.wait(timeout=2.0)

    def delayed_processing_claim(db: object, *, job: HistoryExportJob) -> bool:
        if job.id == export_id and job.status == "processing":
            assert not allow_render_finish.wait(timeout=0.35)
            with SessionLocal() as lease_session:
                live_job = lease_session.get(HistoryExportJob, export_id)
                assert live_job is not None
                if live_job.status != "processing" or live_job.updated_at != job.updated_at:
                    return False
                live_job.failure_reason = None
                live_job.updated_at = datetime.now(UTC)
                lease_session.add(live_job)
                lease_session.commit()
                return True
        return original_claim_job_for_processing(db, job=job)

    monkeypatch.setattr(history_export_service, "_claim_job_for_processing", delayed_processing_claim)
    second_poll.start()

    try:
        second_poll.join(timeout=0.75)
        assert not second_poll.is_alive()
        assert thread_statuses.get("second") == "processing"
    finally:
        allow_render_finish.set()
        first_poll.join(timeout=2.0)
        second_poll.join(timeout=2.0)

    assert not first_poll.is_alive()
    assert not second_poll.is_alive()
    assert thread_errors == []
    assert render_calls == 1
    assert thread_statuses.get("first") == "ready"


def test_history_export_reclaimed_stale_worker_cannot_overwrite_new_owner_asset(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_HISTORY_EXPORTS_ROOT", str(tmp_path / "history-exports"))
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.post(
        "/api/v1/history/exports",
        headers=headers,
        json={
            "export_kind": "snapshot",
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "window_start": _format_api_datetime(HISTORY_CLIP_READY_START),
            "window_end": _format_api_datetime(HISTORY_CLIP_READY_END),
            "include_overlays": True,
        },
    )
    assert response.status_code == 202
    export_id = int(response.json()["id"])

    with SessionLocal() as session:
        job = session.get(HistoryExportJob, export_id)
        assert job is not None
        user_id = job.requested_by_user_id

    render_started = threading.Event()
    second_render_finished = threading.Event()
    allow_first_finish = threading.Event()
    render_lock = threading.Lock()
    render_calls = 0
    thread_errors: list[BaseException] = []

    monkeypatch.setattr(history_export_service, "_processing_heartbeat_interval_seconds", lambda: 60.0, raising=False)
    monkeypatch.setattr(history_export_service, "_processing_job_is_stale", lambda job: True)

    def deterministic_renderer(*args: object, **kwargs: object) -> HistoryExportAsset:
        nonlocal render_calls
        job = kwargs["job"]
        export_root = kwargs["export_root"]
        with render_lock:
            render_calls += 1
            call_number = render_calls

        asset_path = export_root / "shared-render.jpg"
        if call_number == 1:
            render_started.set()
            assert second_render_finished.wait(timeout=5.0)
            assert allow_first_finish.wait(timeout=5.0)
            asset_bytes = b"stale-owner"
        else:
            asset_bytes = b"reclaimed-owner"
            second_render_finished.set()
        asset_path.write_bytes(asset_bytes)
        return HistoryExportAsset(
            export_job_id=job.id,
            storage_path=str(asset_path),
            file_name=asset_path.name,
            content_type="image/jpeg",
            file_size_bytes=len(asset_bytes),
            checksum=str(call_number) * 64,
            expires_at=datetime.now(UTC) + timedelta(minutes=5),
        )

    monkeypatch.setattr(history_export_service, "materialize_snapshot_export", deterministic_renderer)

    def poll_job() -> None:
        try:
            with SessionLocal() as session:
                history_export_service.process_history_export_job(
                    session,
                    export_job_id=export_id,
                    user_id=user_id,
                )
        except BaseException as error:  # pragma: no cover - assertion surface for thread failures
            thread_errors.append(error)

    original_worker = threading.Thread(target=poll_job)
    reclaimed_worker = threading.Thread(target=poll_job)

    original_worker.start()
    assert render_started.wait(timeout=2.0)

    reclaimed_worker.start()
    reclaimed_worker.join(timeout=2.0)
    assert not reclaimed_worker.is_alive()

    allow_first_finish.set()
    original_worker.join(timeout=2.0)

    assert not original_worker.is_alive()
    assert thread_errors == []
    assert render_calls == 2

    asset_response = client.get(f"/api/v1/history/exports/{export_id}/asset", headers=headers)
    assert asset_response.status_code == 200
    assert asset_response.content == b"reclaimed-owner"


def test_history_export_status_poll_recovers_stale_processing_job(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_HISTORY_EXPORTS_ROOT", str(tmp_path / "history-exports"))
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.post(
        "/api/v1/history/exports",
        headers=headers,
        json={
            "export_kind": "snapshot",
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "window_start": _format_api_datetime(HISTORY_CLIP_READY_START),
            "window_end": _format_api_datetime(HISTORY_CLIP_READY_END),
            "include_overlays": True,
        },
    )
    assert response.status_code == 202
    export_id = int(response.json()["id"])

    with SessionLocal() as session:
        job = session.get(HistoryExportJob, export_id)
        assert job is not None
        job.status = "processing"
        job.updated_at = datetime.now(UTC) - timedelta(minutes=10)
        session.add(job)
        session.commit()

    status_response = client.get(f"/api/v1/history/exports/{export_id}", headers=headers)

    assert status_response.status_code == 200
    assert status_response.json()["status"] == "ready"


def test_history_export_stale_recovery_cleans_abandoned_lease_roots(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_HISTORY_EXPORTS_ROOT", str(tmp_path / "history-exports"))
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.post(
        "/api/v1/history/exports",
        headers=headers,
        json={
            "export_kind": "snapshot",
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "window_start": _format_api_datetime(HISTORY_CLIP_READY_START),
            "window_end": _format_api_datetime(HISTORY_CLIP_READY_END),
            "include_overlays": True,
        },
    )
    assert response.status_code == 202
    export_id = int(response.json()["id"])

    stale_token = datetime.now(UTC) - timedelta(minutes=10)
    stale_root = history_export_service._lease_export_root(export_job_id=export_id, claim_token=stale_token)
    stale_root.mkdir(parents=True, exist_ok=True)
    (stale_root / "abandoned.txt").write_text("stale", encoding="utf-8")

    with SessionLocal() as session:
        job = session.get(HistoryExportJob, export_id)
        assert job is not None
        job.status = "processing"
        job.updated_at = stale_token
        session.add(job)
        session.commit()

    status_response = client.get(f"/api/v1/history/exports/{export_id}", headers=headers)

    assert status_response.status_code == 200
    assert status_response.json()["status"] == "ready"
    assert not stale_root.exists()


def test_history_export_asset_download_rejects_expired_asset(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_HISTORY_EXPORTS_ROOT", str(tmp_path / "history-exports"))
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.post(
        "/api/v1/history/exports",
        headers=headers,
        json={
            "export_kind": "snapshot",
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(HISTORY_CLIP_READY_START),
            "window_start": _format_api_datetime(HISTORY_CLIP_READY_START),
            "window_end": _format_api_datetime(HISTORY_CLIP_READY_END),
            "include_overlays": True,
        },
    )
    assert response.status_code == 202
    export_id = int(response.json()["id"])

    status_response = client.get(f"/api/v1/history/exports/{export_id}", headers=headers)
    assert status_response.status_code == 200
    assert status_response.json()["status"] == "ready"

    with SessionLocal() as session:
        asset = session.scalar(select(HistoryExportAsset).where(HistoryExportAsset.export_job_id == export_id))
        assert asset is not None
        asset_path = Path(asset.storage_path)
        assert asset_path.is_file()
        asset.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        session.add(asset)
        session.commit()

    expired_response = client.get(f"/api/v1/history/exports/{export_id}/asset", headers=headers)
    assert expired_response.status_code == 404
    assert not asset_path.exists()
    assert not asset_path.parent.exists()


def test_history_export_status_poll_cleans_up_expired_asset(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_HISTORY_EXPORTS_ROOT", str(tmp_path / "history-exports"))
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.post(
        "/api/v1/history/exports",
        headers=headers,
        json={
            "export_kind": "snapshot",
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(HISTORY_CLIP_READY_START),
            "window_start": _format_api_datetime(HISTORY_CLIP_READY_START),
            "window_end": _format_api_datetime(HISTORY_CLIP_READY_END),
            "include_overlays": True,
        },
    )
    assert response.status_code == 202
    export_id = int(response.json()["id"])

    status_response = client.get(f"/api/v1/history/exports/{export_id}", headers=headers)
    assert status_response.status_code == 200
    assert status_response.json()["status"] == "ready"

    with SessionLocal() as session:
        asset = session.scalar(select(HistoryExportAsset).where(HistoryExportAsset.export_job_id == export_id))
        assert asset is not None
        asset_path = Path(asset.storage_path)
        export_root = asset_path.parent
        assert asset_path.is_file()
        asset.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        session.add(asset)
        session.commit()

    expired_status_response = client.get(f"/api/v1/history/exports/{export_id}", headers=headers)

    assert expired_status_response.status_code == 200
    assert expired_status_response.json()["status"] == "ready"
    assert expired_status_response.json()["asset"] is None
    assert not asset_path.exists()
    assert not export_root.exists()


def test_history_export_status_poll_marks_unexpected_renderer_errors_failed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_HISTORY_EXPORTS_ROOT", str(tmp_path / "history-exports"))
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.post(
        "/api/v1/history/exports",
        headers=headers,
        json={
            "export_kind": "snapshot",
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "window_start": _format_api_datetime(HISTORY_CLIP_READY_START),
            "window_end": _format_api_datetime(HISTORY_CLIP_READY_END),
            "include_overlays": True,
        },
    )
    assert response.status_code == 202
    export_id = int(response.json()["id"])

    def raise_unexpected_renderer_error(*args: object, **kwargs: object) -> HistoryExportAsset:
        raise RuntimeError("unexpected renderer failure")

    monkeypatch.setattr(
        history_export_service,
        "materialize_snapshot_export",
        raise_unexpected_renderer_error,
    )

    status_response = client.get(f"/api/v1/history/exports/{export_id}", headers=headers)

    assert status_response.status_code == 200
    body = status_response.json()
    assert body["status"] == "failed"
    assert "unexpected renderer failure" in str(body["failure_reason"])

    with SessionLocal() as session:
        job = session.get(HistoryExportJob, export_id)
        assert job is not None
        assert job.status == "failed"
        assert "unexpected renderer failure" in str(job.failure_reason)


def test_history_export_failed_owned_lease_cleans_lease_root(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    exports_root = tmp_path / "history-exports"
    monkeypatch.setenv("CITYMOT_HISTORY_EXPORTS_ROOT", str(exports_root))
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.post(
        "/api/v1/history/exports",
        headers=headers,
        json={
            "export_kind": "snapshot",
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "window_start": _format_api_datetime(HISTORY_CLIP_READY_START),
            "window_end": _format_api_datetime(HISTORY_CLIP_READY_END),
            "include_overlays": True,
        },
    )
    assert response.status_code == 202
    export_id = int(response.json()["id"])

    def fail_renderer(*args: object, **kwargs: object) -> HistoryExportAsset:
        raise history_export_service.HistoryExportRenderError("forced renderer failure")

    monkeypatch.setattr(history_export_service, "materialize_snapshot_export", fail_renderer)

    status_response = client.get(f"/api/v1/history/exports/{export_id}", headers=headers)

    assert status_response.status_code == 200
    assert status_response.json()["status"] == "failed"
    assert "forced renderer failure" in str(status_response.json()["failure_reason"])
    assert not (exports_root / str(export_id)).exists()


def test_history_export_job_records_failure_reason_for_partial_gap_clip_window(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.post(
        "/api/v1/history/exports",
        headers=headers,
        json={
            "export_kind": "clip",
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "window_start": _format_api_datetime(HISTORY_GAP_FAILURE_START),
            "window_end": _format_api_datetime(HISTORY_GAP_FAILURE_END),
            "include_overlays": True,
        },
    )

    assert response.status_code == 202
    job_id = int(response.json()["id"])

    status_response = client.get(f"/api/v1/history/exports/{job_id}", headers=headers)
    assert status_response.status_code == 200
    assert status_response.json()["status"] == "failed"
    assert "gap" in status_response.json()["failure_reason"].lower()


def test_history_snapshot_export_fails_when_anchor_is_inside_playback_gap(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    anchor_in_gap = HISTORY_BASE + timedelta(seconds=15)
    response = client.post(
        "/api/v1/history/exports",
        headers=headers,
        json={
            "export_kind": "snapshot",
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(anchor_in_gap),
            "window_start": _format_api_datetime(HISTORY_GAP_FAILURE_START),
            "window_end": _format_api_datetime(HISTORY_GAP_FAILURE_END),
            "include_overlays": True,
        },
    )

    assert response.status_code == 202
    status_response = client.get(f"/api/v1/history/exports/{response.json()['id']}", headers=headers)
    assert status_response.status_code == 200
    assert status_response.json()["status"] == "failed"
    assert "gap" in status_response.json()["failure_reason"].lower()


def test_history_snapshot_export_requires_anchor_frame_within_tolerance(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_HISTORY_EXPORTS_ROOT", str(tmp_path / "history-exports"))
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    sparse_start = HISTORY_BASE + timedelta(seconds=10)
    sparse_end = HISTORY_BASE + timedelta(seconds=18)
    _replace_camera_recordings_with_render_specs(
        tmp_path,
        camera_id=camera_id,
        segment_specs=[(stream_session_id, 0, sparse_start, sparse_end, 2, 0.25)],
    )

    response = client.post(
        "/api/v1/history/exports",
        headers=headers,
        json={
            "export_kind": "snapshot",
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(sparse_start + timedelta(seconds=2)),
            "window_start": _format_api_datetime(sparse_start),
            "window_end": _format_api_datetime(sparse_end),
            "include_overlays": False,
        },
    )

    assert response.status_code == 202
    status_response = client.get(f"/api/v1/history/exports/{response.json()['id']}", headers=headers)
    assert status_response.status_code == 200
    assert status_response.json()["status"] == "failed"
    assert "anchor frame" in status_response.json()["failure_reason"].lower()


def test_history_media_materialize_window_filters_to_resolved_stream_session_segments(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    client, _headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    _replace_camera_recordings_across_stream_restart(
        tmp_path,
        camera_id=camera_id,
        active_stream_session_id=stream_session_id,
    )

    provider = HistorySegmentHlsProvider()
    provider._state_cache.clear()
    window_start = HISTORY_BASE + timedelta(seconds=12)
    window_end = HISTORY_BASE + timedelta(seconds=16)

    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        assert camera is not None
        losing_stream_session_id = session.scalar(
            select(StreamSession.id).where(
                StreamSession.camera_id == camera_id,
                StreamSession.id != stream_session_id,
            )
        )
        assert losing_stream_session_id is not None

        winning_segment_ids = {
            int(segment_id)
            for segment_id in session.scalars(
                select(RecordingSegment.id).where(
                    RecordingSegment.camera_id == camera_id,
                    RecordingSegment.stream_session_id == stream_session_id,
                    RecordingSegment.start_timestamp < window_end,
                    RecordingSegment.end_timestamp > window_start,
                )
            ).all()
        }
        losing_segment_ids = {
            int(segment_id)
            for segment_id in session.scalars(
                select(RecordingSegment.id).where(
                    RecordingSegment.camera_id == camera_id,
                    RecordingSegment.stream_session_id == int(losing_stream_session_id),
                    RecordingSegment.start_timestamp < window_end,
                    RecordingSegment.end_timestamp > window_start,
                )
            ).all()
        }

        state = provider.materialize_window(
            session,
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=None,
            window_start=window_start,
            window_end=window_end,
        )
        playlist_body = state.profiles["primary"].playlist_path.read_text(encoding="utf-8")

    materialized_segment_ids = {
        int(asset_name.split("-")[1])
        for asset_name in _playlist_asset_names(playlist_body)
    }

    assert state.stream_session_id == stream_session_id
    assert materialized_segment_ids == winning_segment_ids
    assert materialized_segment_ids.isdisjoint(losing_segment_ids)


def test_history_media_playlist_trims_single_segment_to_requested_window(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, _headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    playlist_response = client.get(
        f"/api/v1/history/media/cameras/{camera_id}/primary/index.m3u8",
        params={
            "ticket": _issue_history_media_ticket(
                camera_id=camera_id,
                profile="primary",
                window_start=HISTORY_BASE + timedelta(seconds=10),
                window_end=HISTORY_BASE + timedelta(seconds=12),
                expires_at=datetime.now(UTC) + timedelta(seconds=30),
            )
        },
    )

    assert playlist_response.status_code == 200
    assert len(_playlist_asset_names(playlist_response.text)) == 1
    assert _playlist_total_duration_seconds(playlist_response.text) == pytest.approx(2.0)


def test_history_media_playlist_returns_full_historical_window_beyond_live_playlist_length(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, _headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    _replace_camera_recordings_with_specs(
        tmp_path,
        camera_id=camera_id,
        segment_specs=[
            (
                stream_session_id,
                0,
                HISTORY_BASE + timedelta(seconds=7),
                HISTORY_BASE + timedelta(seconds=21),
                14,
            ),
        ],
    )

    playlist_response = client.get(
        f"/api/v1/history/media/cameras/{camera_id}/primary/index.m3u8",
        params={
            "ticket": _issue_history_media_ticket(
                camera_id=camera_id,
                profile="primary",
                window_start=HISTORY_BASE + timedelta(seconds=7),
                window_end=HISTORY_BASE + timedelta(seconds=21),
                expires_at=datetime.now(UTC) + timedelta(seconds=30),
            )
        },
    )

    assert playlist_response.status_code == 200
    assert len(_playlist_asset_names(playlist_response.text)) == 7
    assert _playlist_total_duration_seconds(playlist_response.text) == pytest.approx(14.0)


def test_query_camera_result_overlay_batches_track_observation_queries(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, _headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    track_query_count = 0

    def before_cursor_execute(
        _conn: object,
        _cursor: object,
        statement: str,
        _parameters: object,
        _context: object,
        _executemany: bool,
    ) -> None:
        nonlocal track_query_count
        normalized = " ".join(statement.lower().split())
        if " from track_observations " in f" {normalized} ":
            track_query_count += 1

    with SessionLocal() as session:
        bind = session.get_bind()
        assert bind is not None
        event.listen(bind, "before_cursor_execute", before_cursor_execute)
        try:
            overlay = results_service.query_camera_result_overlay(
                session,
                camera_id,
                start=HISTORY_CLIP_READY_START,
                end=HISTORY_CLIP_READY_END,
            )
        finally:
            event.remove(bind, "before_cursor_execute", before_cursor_execute)

    assert overlay.frames
    assert track_query_count == 1


def test_history_media_materializes_distinct_subsecond_windows_to_distinct_roots(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    client, _headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)

    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        assert camera is not None

        existing_segments = session.scalars(
            select(RecordingSegment).where(RecordingSegment.camera_id == camera_id)
        ).all()
        for segment in existing_segments:
            session.delete(segment)
        session.flush()

        segment_start = HISTORY_BASE + timedelta(seconds=10)
        segment_end = HISTORY_BASE + timedelta(seconds=11)
        segment_dir = (
            tmp_path
            / "history-recordings"
            / camera.slug
            / str(stream_session_id)
            / "segment-000000"
        )
        _write_segment_frames(
            segment_dir,
            camera_id=camera_id,
            stream_session_id=stream_session_id,
            segment_index=0,
            start_timestamp=segment_start,
            end_timestamp=segment_end,
            frame_count=10,
            fps=10.0,
        )
        session.add(
            RecordingSegment(
                camera_id=camera_id,
                stream_session_id=stream_session_id,
                segment_index=0,
                start_timestamp=segment_start,
                end_timestamp=segment_end,
                local_path=str(segment_dir),
                container="jpeg_sequence",
                codec="jpeg",
                fps=10.0,
                frame_count=10,
                duration_seconds=1.0,
                status="finalized",
                integrity_flag="ok",
            )
        )
        session.commit()

        provider = HistorySegmentHlsProvider()
        first_state = provider.materialize_window(
            session,
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=None,
            window_start=segment_start + timedelta(milliseconds=100),
            window_end=segment_start + timedelta(milliseconds=400),
        )
        first_playlist_path = first_state.profiles["primary"].playlist_path
        first_playlist_body = first_playlist_path.read_text(encoding="utf-8")

        second_state = provider.materialize_window(
            session,
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=None,
            window_start=segment_start + timedelta(milliseconds=500),
            window_end=segment_start + timedelta(milliseconds=900),
        )
        second_playlist_path = second_state.profiles["primary"].playlist_path
        second_playlist_body = second_playlist_path.read_text(encoding="utf-8")

    assert first_state.profiles["primary"].status == "ready"
    assert second_state.profiles["primary"].status == "ready"
    assert first_state.stream_root != second_state.stream_root
    assert first_playlist_path != second_playlist_path
    assert first_playlist_path.read_text(encoding="utf-8") == first_playlist_body
    assert _playlist_total_duration_seconds(first_playlist_body) == pytest.approx(0.3)
    assert _playlist_total_duration_seconds(second_playlist_body) == pytest.approx(0.4)


def test_history_media_materialize_window_resolves_stopped_historical_stream_session_id(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    client, _headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        stream_session = session.get(StreamSession, stream_session_id)
        assert camera is not None
        assert stream_session is not None
        stream_session.status = "stopped"
        stream_session.stopped_at = HISTORY_BASE + timedelta(seconds=18)
        session.commit()

        provider = HistorySegmentHlsProvider()
        state = provider.materialize_window(
            session,
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=None,
            window_start=HISTORY_CLIP_READY_START,
            window_end=HISTORY_CLIP_READY_END,
        )

    assert state.stream_session_id == stream_session_id
    assert state.profiles["primary"].status == "ready"


def test_history_media_resolve_asset_path_reuses_cached_window_materialization(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    client, _headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    provider = HistorySegmentHlsProvider()
    provider._state_cache.clear()
    materialize_profile_calls = 0
    original_materialize_profile = provider._materialize_profile

    def counting_materialize_profile(*args: object, **kwargs: object):
        nonlocal materialize_profile_calls
        materialize_profile_calls += 1
        return original_materialize_profile(*args, **kwargs)

    monkeypatch.setattr(provider, "_materialize_profile", counting_materialize_profile)

    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        assert camera is not None

        state = provider.materialize_window(
            session,
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=None,
            window_start=HISTORY_CLIP_READY_START,
            window_end=HISTORY_CLIP_READY_END,
        )
        assert state.profiles["primary"].status == "ready"
        assert state.profiles["primary"].asset_names
        first_asset_name = state.profiles["primary"].asset_names[0]

        provider.resolve_asset_path(
            session,
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=None,
            profile="primary",
            window_start=HISTORY_CLIP_READY_START,
            window_end=HISTORY_CLIP_READY_END,
            asset_name="index.m3u8",
        )
        provider.resolve_asset_path(
            session,
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=None,
            profile="primary",
            window_start=HISTORY_CLIP_READY_START,
            window_end=HISTORY_CLIP_READY_END,
            asset_name=first_asset_name,
        )
        provider.resolve_asset_path(
            session,
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=None,
            profile="primary",
            window_start=HISTORY_CLIP_READY_START,
            window_end=HISTORY_CLIP_READY_END,
            asset_name="index.m3u8",
        )

    assert materialize_profile_calls == len(HISTORY_MEDIA_PROFILES)


def test_history_media_materialization_releases_db_transaction_before_profile_work(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    client, _headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    provider = HistorySegmentHlsProvider()
    provider._state_cache.clear()
    transaction_states: list[bool] = []
    original_materialize_profile = provider._materialize_profile

    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        assert camera is not None

        def record_transaction_state(*args: object, **kwargs: object):
            transaction_states.append(session.in_transaction())
            return original_materialize_profile(*args, **kwargs)

        monkeypatch.setattr(provider, "_materialize_profile", record_transaction_state)

        state = provider.materialize_window(
            session,
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=None,
            window_start=HISTORY_CLIP_READY_START,
            window_end=HISTORY_CLIP_READY_END,
        )

    assert state.profiles["primary"].status == "ready"
    assert transaction_states == [False] * len(HISTORY_MEDIA_PROFILES)


def test_history_media_reuses_cached_window_materialization_after_realtime_ttl_age(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    client, _headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    provider = HistorySegmentHlsProvider()
    provider._state_cache.clear()
    materialize_profile_calls = 0
    original_materialize_profile = provider._materialize_profile

    def counting_materialize_profile(*args: object, **kwargs: object):
        nonlocal materialize_profile_calls
        materialize_profile_calls += 1
        return original_materialize_profile(*args, **kwargs)

    monkeypatch.setattr(provider, "_materialize_profile", counting_materialize_profile)

    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        assert camera is not None

        provider.materialize_window(
            session,
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=None,
            window_start=HISTORY_CLIP_READY_START,
            window_end=HISTORY_CLIP_READY_END,
        )
        cache_key = provider._window_cache_key(
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=None,
            window_start=HISTORY_CLIP_READY_START,
            window_end=HISTORY_CLIP_READY_END,
        )
        cached = provider._state_cache[cache_key]
        provider._state_cache[cache_key] = replace(
            cached,
            cached_at=cached.cached_at - timedelta(seconds=provider._cache_ttl_seconds + 5),
        )

        provider.resolve_asset_path(
            session,
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=None,
            profile="primary",
            window_start=HISTORY_CLIP_READY_START,
            window_end=HISTORY_CLIP_READY_END,
            asset_name="index.m3u8",
        )

    assert materialize_profile_calls == len(HISTORY_MEDIA_PROFILES)


def test_history_media_prunes_stale_window_cache_entries_and_roots(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    client, _headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    provider = HistorySegmentHlsProvider()
    provider._state_cache.clear()

    first_window_start = HISTORY_CLIP_READY_START
    first_window_end = HISTORY_CLIP_READY_END
    second_window_start = HISTORY_CLIP_READY_START + timedelta(milliseconds=500)
    second_window_end = HISTORY_CLIP_READY_END + timedelta(milliseconds=500)
    stale_at = datetime.now(UTC) - timedelta(minutes=10)

    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        assert camera is not None

        first_state = provider.materialize_window(
            session,
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=None,
            window_start=first_window_start,
            window_end=first_window_end,
        )
        first_cache_key = provider._window_cache_key(
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=None,
            window_start=first_window_start,
            window_end=first_window_end,
        )
        first_root = first_state.stream_root
        assert first_root is not None
        os.utime(first_root, (stale_at.timestamp(), stale_at.timestamp()))
        cached = provider._state_cache[first_cache_key]
        provider._state_cache[first_cache_key] = replace(cached, cached_at=stale_at)

        second_state = provider.materialize_window(
            session,
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=None,
            window_start=second_window_start,
            window_end=second_window_end,
        )

    assert second_state.profiles["primary"].status == "ready"
    assert first_cache_key not in provider._state_cache
    assert not first_root.exists()


def test_history_media_prunes_cross_session_stale_cache_entries_and_roots(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    _client, _headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)

    with SessionLocal() as session:
        current_stream_session = session.get(StreamSession, stream_session_id)
        assert current_stream_session is not None
        stale_stream_session = StreamSession(
            camera_id=camera_id,
            status="stopped",
            health_state="healthy",
            reconnect_backoff_seconds=5,
            normalized_source=current_stream_session.normalized_source,
            started_at=HISTORY_BASE - timedelta(minutes=5),
            stopped_at=HISTORY_BASE - timedelta(minutes=4),
        )
        session.add(stale_stream_session)
        session.commit()
        stale_stream_session_id = int(stale_stream_session.id)

    _replace_camera_recordings_with_specs(
        tmp_path,
        camera_id=camera_id,
        segment_specs=[
            (
                stale_stream_session_id,
                0,
                HISTORY_CLIP_READY_START,
                HISTORY_CLIP_READY_END,
                4,
            ),
            (
                stream_session_id,
                0,
                HISTORY_CLIP_READY_START,
                HISTORY_CLIP_READY_END,
                4,
            ),
        ],
    )

    provider = HistorySegmentHlsProvider()
    provider._state_cache.clear()
    stale_at = datetime.now(UTC) - timedelta(minutes=10)

    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        assert camera is not None

        stale_state = provider.materialize_window(
            session,
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=stale_stream_session_id,
            window_start=HISTORY_CLIP_READY_START,
            window_end=HISTORY_CLIP_READY_END,
        )
        stale_cache_key = provider._window_cache_key(
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=stale_stream_session_id,
            window_start=HISTORY_CLIP_READY_START,
            window_end=HISTORY_CLIP_READY_END,
        )
        stale_root = stale_state.stream_root
        assert stale_root is not None
        os.utime(stale_root, (stale_at.timestamp(), stale_at.timestamp()))
        stale_cached = provider._state_cache[stale_cache_key]
        provider._state_cache[stale_cache_key] = replace(stale_cached, cached_at=stale_at)

        orphan_root = provider._window_root(
            camera_slug=camera.slug,
            stream_session_id=stale_stream_session_id,
            window_start=HISTORY_CLIP_READY_START + timedelta(seconds=10),
            window_end=HISTORY_CLIP_READY_END + timedelta(seconds=10),
        )
        orphan_root.mkdir(parents=True, exist_ok=True)
        (orphan_root / "orphan.txt").write_text("stale", encoding="utf-8")
        os.utime(orphan_root, (stale_at.timestamp(), stale_at.timestamp()))

        current_state = provider.materialize_window(
            session,
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=stream_session_id,
            window_start=HISTORY_CLIP_READY_START,
            window_end=HISTORY_CLIP_READY_END,
        )

    assert current_state.profiles["primary"].status == "ready"
    assert stale_cache_key not in provider._state_cache
    assert not stale_root.exists()
    assert not orphan_root.exists()


def test_history_media_concurrent_prune_does_not_crash_on_shared_cache_updates(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    client, _headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    entered_iteration = threading.Event()

    class SlowCacheDict(dict[tuple[object, ...], object]):
        def items(self):
            for index, item in enumerate(super().items()):
                if index == 0:
                    entered_iteration.set()
                    time.sleep(0.2)
                yield item

    first_provider = HistorySegmentHlsProvider()
    second_provider = HistorySegmentHlsProvider()
    first_provider._state_cache.clear()

    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        assert camera is not None

        first_provider.materialize_window(
            session,
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=None,
            window_start=HISTORY_CLIP_READY_START,
            window_end=HISTORY_CLIP_READY_END,
        )
        first_cache_key = first_provider._window_cache_key(
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=None,
            window_start=HISTORY_CLIP_READY_START,
            window_end=HISTORY_CLIP_READY_END,
        )
        cached = first_provider._state_cache[first_cache_key]

    slow_cache = SlowCacheDict(
        {
            first_cache_key: replace(
                cached,
                cached_at=datetime.now(UTC) - timedelta(minutes=10),
            )
        }
    )
    monkeypatch.setattr(HistorySegmentHlsProvider, "_state_cache", slow_cache, raising=False)
    monkeypatch.setattr(second_provider, "_prune_stale_window_materializations", lambda **_kwargs: None)
    monkeypatch.setattr(second_provider, "_list_window_source_segment_rows", lambda *args, **kwargs: [])

    thread_errors: list[BaseException] = []

    def prune_worker() -> None:
        try:
            with SessionLocal() as session:
                camera = session.get(Camera, camera_id)
                assert camera is not None
                first_provider.materialize_window(
                    session,
                    camera_id=camera_id,
                    camera_slug=camera.slug,
                    stream_session_id=None,
                    window_start=HISTORY_CLIP_READY_START,
                    window_end=HISTORY_CLIP_READY_END,
                )
        except BaseException as error:  # pragma: no cover - assertion surface for thread failures
            thread_errors.append(error)

    def writer_worker() -> None:
        try:
            assert entered_iteration.wait(timeout=2.0)
            with SessionLocal() as session:
                camera = session.get(Camera, camera_id)
                assert camera is not None
                second_provider.materialize_window(
                    session,
                    camera_id=camera_id,
                    camera_slug=camera.slug,
                    stream_session_id=None,
                    window_start=HISTORY_CLIP_READY_START + timedelta(seconds=20),
                    window_end=HISTORY_CLIP_READY_END + timedelta(seconds=20),
                )
        except BaseException as error:  # pragma: no cover - assertion surface for thread failures
            thread_errors.append(error)

    prune_thread = threading.Thread(target=prune_worker)
    writer_thread = threading.Thread(target=writer_worker)

    prune_thread.start()
    writer_thread.start()
    prune_thread.join(timeout=2.0)
    writer_thread.join(timeout=2.0)

    assert not prune_thread.is_alive()
    assert not writer_thread.is_alive()
    assert thread_errors == []


def test_history_media_uses_a_cache_isolated_from_realtime_materialization(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))

    history_provider = HistorySegmentHlsProvider()
    realtime_provider = RecordingSegmentHlsProvider(hls_root=tmp_path / "hls")

    assert history_provider._state_cache is not realtime_provider._state_cache


def test_history_media_stale_same_window_materialization_is_serialized(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    client, _headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    provider = HistorySegmentHlsProvider()
    provider._state_cache.clear()

    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        assert camera is not None

        provider.materialize_window(
            session,
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=None,
            window_start=HISTORY_CLIP_READY_START,
            window_end=HISTORY_CLIP_READY_END,
        )
        cache_key = provider._window_cache_key(
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=None,
            window_start=HISTORY_CLIP_READY_START,
            window_end=HISTORY_CLIP_READY_END,
        )
        cached = provider._state_cache[cache_key]
        provider._state_cache[cache_key] = replace(
            cached,
            cached_at=datetime.now(UTC) - timedelta(minutes=10),
        )

    original_materialize_profile = provider._materialize_profile
    first_profile_started = threading.Event()
    release_first_profile = threading.Event()
    materialize_profile_calls = 0
    materialize_profile_lock = threading.Lock()
    thread_errors: list[BaseException] = []
    statuses: list[str] = []

    def controlled_materialize_profile(*args: object, **kwargs: object):
        nonlocal materialize_profile_calls
        with materialize_profile_lock:
            materialize_profile_calls += 1
            call_number = materialize_profile_calls
        if call_number == 1:
            first_profile_started.set()
            assert release_first_profile.wait(timeout=2.0)
        return original_materialize_profile(*args, **kwargs)

    monkeypatch.setattr(provider, "_materialize_profile", controlled_materialize_profile)

    def worker() -> None:
        try:
            with SessionLocal() as session:
                camera = session.get(Camera, camera_id)
                assert camera is not None
                state = provider.materialize_window(
                    session,
                    camera_id=camera_id,
                    camera_slug=camera.slug,
                    stream_session_id=None,
                    window_start=HISTORY_CLIP_READY_START,
                    window_end=HISTORY_CLIP_READY_END,
                )
                statuses.append(state.profiles["primary"].status)
        except BaseException as error:  # pragma: no cover - assertion surface for thread failures
            thread_errors.append(error)

    first_thread = threading.Thread(target=worker)
    second_thread = threading.Thread(target=worker)

    first_thread.start()
    assert first_profile_started.wait(timeout=2.0)
    second_thread.start()
    time.sleep(0.2)
    release_first_profile.set()
    first_thread.join(timeout=2.0)
    second_thread.join(timeout=2.0)

    assert not first_thread.is_alive()
    assert not second_thread.is_alive()
    assert thread_errors == []
    assert statuses == ["ready", "ready"]
    assert materialize_profile_calls == len(HISTORY_MEDIA_PROFILES)


def test_history_media_same_window_stale_cleanup_blocks_concurrent_rematerialization(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    client, _headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    provider = HistorySegmentHlsProvider()
    provider._state_cache.clear()

    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        assert camera is not None

        initial_state = provider.materialize_window(
            session,
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=None,
            window_start=HISTORY_CLIP_READY_START,
            window_end=HISTORY_CLIP_READY_END,
        )
        cache_key = provider._window_cache_key(
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=None,
            window_start=HISTORY_CLIP_READY_START,
            window_end=HISTORY_CLIP_READY_END,
        )
        cached = provider._state_cache[cache_key]
        provider._state_cache[cache_key] = replace(
            cached,
            cached_at=datetime.now(UTC) - timedelta(minutes=10),
        )
        target_root = initial_state.stream_root
        assert target_root is not None

    original_cleanup_window_root = provider._cleanup_window_root
    original_materialize_profile = provider._materialize_profile
    cleanup_started = threading.Event()
    release_cleanup = threading.Event()
    writer_started_materialization = threading.Event()
    thread_errors: list[BaseException] = []

    def controlled_cleanup_window_root(window_root: Path) -> None:
        if threading.current_thread().name == "prune-thread" and window_root == target_root:
            cleanup_started.set()
            assert release_cleanup.wait(timeout=2.0)
        original_cleanup_window_root(window_root)

    def controlled_materialize_profile(*args: object, **kwargs: object):
        if threading.current_thread().name == "writer-thread":
            writer_started_materialization.set()
        return original_materialize_profile(*args, **kwargs)

    monkeypatch.setattr(provider, "_cleanup_window_root", controlled_cleanup_window_root)
    monkeypatch.setattr(provider, "_materialize_profile", controlled_materialize_profile)

    def worker() -> None:
        try:
            with SessionLocal() as session:
                camera = session.get(Camera, camera_id)
                assert camera is not None
                provider.materialize_window(
                    session,
                    camera_id=camera_id,
                    camera_slug=camera.slug,
                    stream_session_id=None,
                    window_start=HISTORY_CLIP_READY_START,
                    window_end=HISTORY_CLIP_READY_END,
                )
        except BaseException as error:  # pragma: no cover - assertion surface for thread failures
            thread_errors.append(error)

    prune_thread = threading.Thread(target=worker, name="prune-thread")
    writer_thread = threading.Thread(target=worker, name="writer-thread")

    prune_thread.start()
    assert cleanup_started.wait(timeout=2.0)
    writer_thread.start()
    writer_started_during_cleanup = writer_started_materialization.wait(timeout=0.2)
    release_cleanup.set()
    prune_thread.join(timeout=2.0)
    writer_thread.join(timeout=2.0)

    assert not prune_thread.is_alive()
    assert not writer_thread.is_alive()
    assert thread_errors == []
    assert not writer_started_during_cleanup


def test_history_media_primary_profile_survives_tile_profile_materialization_failure(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    client, _headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    provider = HistorySegmentHlsProvider()
    provider._state_cache.clear()
    original_materialize_profile = provider._materialize_profile

    def fail_tile_profile(*args: object, **kwargs: object):
        if kwargs["profile"] == "tile":
            raise RuntimeError("forced tile profile failure")
        return original_materialize_profile(*args, **kwargs)

    monkeypatch.setattr(provider, "_materialize_profile", fail_tile_profile)

    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        assert camera is not None

        state = provider.materialize_window(
            session,
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=None,
            window_start=HISTORY_CLIP_READY_START,
            window_end=HISTORY_CLIP_READY_END,
        )

        assert state.profiles["primary"].status == "ready"
        assert state.profiles["tile"].status == "degraded"

        playlist_path = provider.resolve_asset_path(
            session,
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=None,
            profile="primary",
            window_start=HISTORY_CLIP_READY_START,
            window_end=HISTORY_CLIP_READY_END,
            asset_name="index.m3u8",
        )

    assert playlist_path.exists()


def test_history_media_retries_cached_degraded_window_after_transient_profile_failure(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    client, _headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    provider = HistorySegmentHlsProvider()
    provider._state_cache.clear()
    original_materialize_profile = provider._materialize_profile
    fail_tile_once = True

    def flaky_tile_profile(*args: object, **kwargs: object):
        nonlocal fail_tile_once
        if kwargs["profile"] == "tile" and fail_tile_once:
            fail_tile_once = False
            raise RuntimeError("transient tile profile failure")
        return original_materialize_profile(*args, **kwargs)

    monkeypatch.setattr(provider, "_materialize_profile", flaky_tile_profile)

    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        assert camera is not None

        first_state = provider.materialize_window(
            session,
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=None,
            window_start=HISTORY_CLIP_READY_START,
            window_end=HISTORY_CLIP_READY_END,
        )
        second_state = provider.materialize_window(
            session,
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=None,
            window_start=HISTORY_CLIP_READY_START,
            window_end=HISTORY_CLIP_READY_END,
        )

    assert first_state.profiles["tile"].status == "degraded"
    assert second_state.profiles["primary"].status == "ready"
    assert second_state.profiles["tile"].status == "ready"
