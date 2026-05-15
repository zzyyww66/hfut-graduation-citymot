from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from apps.api.db.models import AnalysisJob, Camera, StreamSession, User
from apps.api.db.session import SessionLocal
from apps.api.devices.runtime import reset_ingestion_runtime_manager
from apps.api.results.schemas import ResultFrameIngest, ResultIngestBatchCreate, ResultTrackIngest, ResultTrackPointIngest
from apps.api.results.service import ensure_analysis_result_version, ingest_result_batch
from apps.api.settings import get_settings
from tests.system.test_history_api import (
    HISTORY_BASE,
    _format_api_datetime,
    _replace_camera_recordings,
    _replace_camera_recordings_with_specs,
    seed_history_window,
)
from tests.system.test_realtime_api import build_operator_client


@pytest.fixture(autouse=True)
def clear_settings_cache() -> None:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def reset_runtime_manager() -> None:
    reset_ingestion_runtime_manager()
    yield
    reset_ingestion_runtime_manager()


@pytest.fixture(autouse=True)
def restore_session_local_bind() -> None:
    original_bind = SessionLocal.kw.get("bind")
    yield
    SessionLocal.configure(bind=original_bind)


def _camera_snapshot(camera_id: int) -> tuple[str, str]:
    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        assert camera is not None
        return camera.slug, camera.name


def _ingest_track_series(
    *,
    camera_id: int,
    stream_session_id: int,
    result_version_slug: str,
    track_id: int,
    frame_specs: list[tuple[int, int, list[float], float, tuple[float, float]]],
    batch_sequence: int = 1,
) -> int:
    camera_slug, _ = _camera_snapshot(camera_id)
    with SessionLocal() as session:
        response = ingest_result_batch(
            session,
            ResultIngestBatchCreate(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                dataset_slug=result_version_slug,
                dataset_started_at=HISTORY_BASE,
                result_source_type="offline_reanalysis",
                result_version_slug=result_version_slug,
                batch_sequence=batch_sequence,
                frames=[
                    ResultFrameIngest(
                        frame_index=frame_index,
                        frame_timestamp_ms=frame_timestamp_ms,
                        detections=[],
                        tracks=[
                            ResultTrackIngest(
                                track_id=track_id,
                                bbox=bbox,
                                score=score,
                                class_id=0,
                            )
                        ],
                        track_points=[
                            ResultTrackPointIngest(
                                track_id=track_id,
                                anchor_x=anchor[0],
                                anchor_y=anchor[1],
                            )
                        ],
                        events=[],
                    )
                    for frame_index, frame_timestamp_ms, bbox, score, anchor in frame_specs
                ],
            ),
        )
        return int(response.result_version_id)


def _create_analysis_job(
    *,
    camera_id: int,
    target_result_version_id: int,
    status: str,
    progress_percent: int = 0,
    failure_reason: str | None = None,
    failure_stage: str | None = None,
) -> None:
    with SessionLocal() as session:
        operator_user_id = session.scalar(select(User.id).where(User.email == "operator@citymot.io"))
        assert operator_user_id is not None
        session.add(
            AnalysisJob(
                requested_by_user_id=int(operator_user_id),
                job_type="offline_reanalysis",
                status=status,
                primary_camera_id=camera_id,
                requested_camera_ids=[camera_id],
                requested_anchor_at=HISTORY_BASE + timedelta(seconds=12),
                window_start=HISTORY_BASE,
                window_end=HISTORY_BASE + timedelta(seconds=30),
                base_result_version_id=None,
                target_result_version_id=target_result_version_id,
                progress_percent=progress_percent,
                failure_reason=failure_reason,
                failure_stage=failure_stage,
                created_at=datetime(2026, 3, 30, 8, 29, 50, tzinfo=UTC),
                updated_at=datetime(2026, 3, 30, 8, 30, 5, tzinfo=UTC),
            )
        )
        session.commit()


def test_history_track_search_filters_by_result_version_and_min_duration(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    offline_version_id = _ingest_track_series(
        camera_id=camera_id,
        stream_session_id=stream_session_id,
        result_version_slug="offline-phase8-search",
        track_id=17,
        frame_specs=[
            (1, 11_000, [10.0, 10.0, 30.0, 40.0], 0.90, (20.0, 25.0)),
            (2, 15_000, [12.0, 12.0, 32.0, 42.0], 0.88, (22.0, 27.0)),
        ],
    )

    response = client.get(
        "/api/v1/history/tracks/search",
        headers=headers,
        params={
            "camera_ids": camera_id,
            "window_start": _format_api_datetime(HISTORY_BASE),
            "window_end": _format_api_datetime(HISTORY_BASE + timedelta(seconds=30)),
            "result_version_id": offline_version_id,
            "min_duration_seconds": 1,
            "limit": 20,
            "offset": 0,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["coverage_state"] == "covered"
    assert body["total"] == 1
    assert body["items"][0]["track_id"] == 17
    assert body["items"][0]["result_version_id"] == offline_version_id
    assert body["items"][0]["duration_seconds"] >= 4


def test_history_track_search_uses_recording_session_for_window(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    _replace_camera_recordings_with_specs(
        tmp_path,
        camera_id=camera_id,
        segment_specs=[
            (
                stream_session_id,
                0,
                HISTORY_BASE + timedelta(seconds=10),
                HISTORY_BASE + timedelta(seconds=20),
                10,
            )
        ],
    )
    result_version_id = _ingest_track_series(
        camera_id=camera_id,
        stream_session_id=stream_session_id,
        result_version_slug="offline-phase8-window-session",
        track_id=4,
        frame_specs=[
            (1, 10_000, [10.0, 10.0, 30.0, 40.0], 0.91, (20.0, 25.0)),
            (2, 14_000, [12.0, 12.0, 32.0, 42.0], 0.90, (22.0, 27.0)),
        ],
    )
    with SessionLocal() as session:
        active_session = session.get(StreamSession, stream_session_id)
        assert active_session is not None
        stale_session = StreamSession(
            camera_id=camera_id,
            status="stopped",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source=dict(active_session.normalized_source),
            started_at=HISTORY_BASE,
            last_heartbeat_at=HISTORY_BASE + timedelta(seconds=14),
            stopped_at=HISTORY_BASE + timedelta(seconds=15),
        )
        session.add(stale_session)
        session.commit()
        stale_stream_session_id = int(stale_session.id)

    _ingest_track_series(
        camera_id=camera_id,
        stream_session_id=stale_stream_session_id,
        result_version_slug="offline-phase8-window-session",
        track_id=4,
        frame_specs=[
            (1, 10_000, [50.0, 50.0, 70.0, 80.0], 0.99, (60.0, 65.0)),
            (2, 14_000, [52.0, 52.0, 72.0, 82.0], 0.98, (62.0, 67.0)),
        ],
        batch_sequence=2,
    )

    response = client.get(
        "/api/v1/history/tracks/search",
        headers=headers,
        params={
            "camera_ids": camera_id,
            "window_start": _format_api_datetime(HISTORY_BASE + timedelta(seconds=10)),
            "window_end": _format_api_datetime(HISTORY_BASE + timedelta(seconds=20)),
            "result_version_id": result_version_id,
            "limit": 20,
            "offset": 0,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["coverage_state"] == "covered"
    assert body["total"] == 1
    assert body["items"][0]["stream_session_id"] == stream_session_id
    assert body["items"][0]["track_id"] == 4


def test_history_track_search_rejects_invalid_summary_state(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    result_version_id = seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.get(
        "/api/v1/history/tracks/search",
        headers=headers,
        params={
            "camera_ids": camera_id,
            "window_start": _format_api_datetime(HISTORY_BASE),
            "window_end": _format_api_datetime(HISTORY_BASE + timedelta(seconds=30)),
            "result_version_id": result_version_id,
            "summary_state": "invalid",
        },
    )

    assert response.status_code == 422


def test_history_track_detail_returns_representative_frames_and_history_handoff(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    _replace_camera_recordings(tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)
    result_version_id = _ingest_track_series(
        camera_id=camera_id,
        stream_session_id=stream_session_id,
        result_version_slug="offline-phase8-detail",
        track_id=21,
        frame_specs=[
            (1, 10_000, [10.0, 12.0, 30.0, 40.0], 0.92, (20.0, 25.0)),
            (2, 13_000, [12.0, 14.0, 32.0, 42.0], 0.90, (22.0, 27.0)),
            (3, 16_000, [14.0, 16.0, 34.0, 44.0], 0.88, (24.0, 29.0)),
        ],
    )

    search_response = client.get(
        "/api/v1/history/tracks/search",
        headers=headers,
        params={
            "camera_ids": camera_id,
            "window_start": _format_api_datetime(HISTORY_BASE),
            "window_end": _format_api_datetime(HISTORY_BASE + timedelta(seconds=30)),
            "result_version_id": result_version_id,
        },
    )
    assert search_response.status_code == 200
    track_key = search_response.json()["items"][0]["track_key"]

    detail_response = client.get(f"/api/v1/history/tracks/{track_key}", headers=headers)

    assert detail_response.status_code == 200
    body = detail_response.json()
    assert body["camera_display_name"] == _camera_snapshot(camera_id)[1]
    assert body["start_timestamp"] == _format_api_datetime(HISTORY_BASE + timedelta(seconds=10))
    assert body["end_timestamp"] == _format_api_datetime(HISTORY_BASE + timedelta(seconds=16))
    assert len(body["representative_frames"]) == get_settings().analysis_track_detail_frame_limit
    assert body["trajectory_summary"]["dominant_state"] == "tracked"
    assert body["trajectory_summary"]["start_anchor"] == pytest.approx([20 / 1280, 25 / 720])
    assert body["trajectory_summary"]["end_anchor"] == pytest.approx([24 / 1280, 29 / 720])
    assert body["history_handoff"]["camera_id"] == camera_id
    assert body["history_handoff"]["result_version_id"] == result_version_id
    assert body["history_handoff"]["anchor_state"] == "exact"
    assert body["history_handoff"]["anchor_at"] == _format_api_datetime(HISTORY_BASE + timedelta(seconds=13))

    preview_response = client.get(body["representative_frames"][0]["preview_image_url"], headers=headers)
    assert preview_response.status_code == 200
    assert preview_response.headers["content-type"] == "image/jpeg"
    assert preview_response.content.startswith(b"\xff\xd8")


def test_history_track_search_distinguishes_no_coverage_from_no_matches(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    with SessionLocal() as session:
        offline = ensure_analysis_result_version(
            session,
            source_type="offline_reanalysis",
            result_version_slug="offline-phase8-empty",
        )
        session.commit()
        offline_version_id = int(offline.id)

    response = client.get(
        "/api/v1/history/tracks/search",
        headers=headers,
        params={
            "camera_ids": camera_id,
            "window_start": _format_api_datetime(HISTORY_BASE),
            "window_end": _format_api_datetime(HISTORY_BASE + timedelta(seconds=30)),
            "result_version_id": offline_version_id,
            "limit": 20,
            "offset": 0,
        },
    )

    assert response.status_code == 200
    assert response.json()["coverage_state"] == "no_coverage"
    assert response.json()["items"] == []


def test_history_track_search_returns_incomplete_for_matching_queued_version(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    with SessionLocal() as session:
        incomplete = ensure_analysis_result_version(
            session,
            source_type="offline_reanalysis",
            result_version_slug="offline-phase8-incomplete",
        )
        session.commit()
        incomplete_version_id = int(incomplete.id)

    _create_analysis_job(
        camera_id=camera_id,
        target_result_version_id=incomplete_version_id,
        status="queued",
        progress_percent=15,
    )

    response = client.get(
        "/api/v1/history/tracks/search",
        headers=headers,
        params={
            "camera_ids": camera_id,
            "window_start": _format_api_datetime(HISTORY_BASE),
            "window_end": _format_api_datetime(HISTORY_BASE + timedelta(seconds=30)),
            "result_version_id": incomplete_version_id,
        },
    )

    assert response.status_code == 200
    assert response.json()["coverage_state"] == "incomplete"
    assert response.json()["items"] == []
    assert response.json()["total"] == 0


def test_history_track_search_returns_degraded_for_failed_version_without_frames(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    with SessionLocal() as session:
        failed_empty = ensure_analysis_result_version(
            session,
            source_type="offline_reanalysis",
            result_version_slug="offline-phase8-failed-empty",
        )
        session.commit()
        failed_empty_version_id = int(failed_empty.id)

    _create_analysis_job(
        camera_id=camera_id,
        target_result_version_id=failed_empty_version_id,
        status="failed",
        progress_percent=40,
        failure_reason="tracker failed before any frames were persisted",
        failure_stage="tracker_execution",
    )

    response = client.get(
        "/api/v1/history/tracks/search",
        headers=headers,
        params={
            "camera_ids": camera_id,
            "window_start": _format_api_datetime(HISTORY_BASE),
            "window_end": _format_api_datetime(HISTORY_BASE + timedelta(seconds=30)),
            "result_version_id": failed_empty_version_id,
        },
    )

    assert response.status_code == 200
    assert response.json()["coverage_state"] == "degraded"
    assert response.json()["items"] == []
    assert response.json()["total"] == 0


def test_history_track_search_returns_degraded_for_failed_version_with_partial_frames(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    _replace_camera_recordings(tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)
    degraded_version_id = _ingest_track_series(
        camera_id=camera_id,
        stream_session_id=stream_session_id,
        result_version_slug="offline-phase8-degraded",
        track_id=44,
        frame_specs=[
            (1, 10_000, [10.0, 12.0, 30.0, 40.0], 0.91, (20.0, 25.0)),
            (2, 14_000, [12.0, 14.0, 32.0, 42.0], 0.89, (22.0, 27.0)),
        ],
    )

    _create_analysis_job(
        camera_id=camera_id,
        target_result_version_id=degraded_version_id,
        status="failed",
        progress_percent=70,
        failure_reason="partial ingest failure",
        failure_stage="result_ingest",
    )

    response = client.get(
        "/api/v1/history/tracks/search",
        headers=headers,
        params={
            "camera_ids": camera_id,
            "window_start": _format_api_datetime(HISTORY_BASE),
            "window_end": _format_api_datetime(HISTORY_BASE + timedelta(seconds=30)),
            "result_version_id": degraded_version_id,
        },
    )

    assert response.status_code == 200
    assert response.json()["coverage_state"] == "degraded"
    assert response.json()["items"] == []
    assert response.json()["total"] == 0


def test_history_track_search_returns_covered_empty_when_filters_eliminate_all_matches(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    result_version_id = seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.get(
        "/api/v1/history/tracks/search",
        headers=headers,
        params={
            "camera_ids": camera_id,
            "window_start": _format_api_datetime(HISTORY_BASE),
            "window_end": _format_api_datetime(HISTORY_BASE + timedelta(seconds=30)),
            "result_version_id": result_version_id,
            "min_duration_seconds": 999,
            "limit": 20,
            "offset": 0,
        },
    )

    assert response.status_code == 200
    assert response.json()["coverage_state"] == "covered"
    assert response.json()["items"] == []
    assert response.json()["total"] == 0


def test_history_track_detail_keeps_exact_handoff_when_preferred_anchor_is_replay_valid(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    result_version_id = _ingest_track_series(
        camera_id=camera_id,
        stream_session_id=stream_session_id,
        result_version_slug="offline-phase8-clamp",
        track_id=25,
        frame_specs=[
            (1, 10_000, [10.0, 10.0, 30.0, 40.0], 0.92, (20.0, 25.0)),
            (2, 18_000, [14.0, 14.0, 34.0, 44.0], 0.87, (24.0, 29.0)),
        ],
    )

    detail_response = client.get(
        f"/api/v1/history/tracks/{result_version_id}:{camera_id}:{stream_session_id}:25",
        headers=headers,
    )

    assert detail_response.status_code == 200
    assert detail_response.json()["history_handoff"]["anchor_state"] == "exact"
    assert detail_response.json()["history_handoff"]["anchor_at"] == _format_api_datetime(
        HISTORY_BASE + timedelta(seconds=14)
    )


def test_history_track_detail_clamps_handoff_to_nearest_replay_valid_anchor(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    _replace_camera_recordings(tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)
    result_version_id = _ingest_track_series(
        camera_id=camera_id,
        stream_session_id=stream_session_id,
        result_version_slug="offline-phase8-replay-clamp",
        track_id=26,
        frame_specs=[
            (1, 14_000, [10.0, 10.0, 30.0, 40.0], 0.90, (20.0, 25.0)),
            (2, 14_400, [12.0, 12.0, 32.0, 42.0], 0.88, (22.0, 27.0)),
        ],
    )

    detail_response = client.get(
        f"/api/v1/history/tracks/{result_version_id}:{camera_id}:{stream_session_id}:26",
        headers=headers,
    )

    assert detail_response.status_code == 200
    assert detail_response.json()["history_handoff"]["anchor_state"] == "clamped"
    assert detail_response.json()["history_handoff"]["anchor_at"] == _format_api_datetime(
        HISTORY_BASE + timedelta(seconds=13)
    )


def test_history_track_detail_falls_back_to_observed_anchor_without_relevant_replay_coverage(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    _replace_camera_recordings_with_specs(
        tmp_path,
        camera_id=camera_id,
        segment_specs=[
            (
                stream_session_id,
                0,
                HISTORY_BASE + timedelta(seconds=40),
                HISTORY_BASE + timedelta(seconds=43),
                3,
            )
        ],
    )
    result_version_id = _ingest_track_series(
        camera_id=camera_id,
        stream_session_id=stream_session_id,
        result_version_slug="offline-phase8-observed-fallback",
        track_id=27,
        frame_specs=[
            (1, 10_000, [10.0, 10.0, 30.0, 40.0], 0.92, (20.0, 25.0)),
            (2, 13_000, [12.0, 12.0, 32.0, 42.0], 0.90, (22.0, 27.0)),
            (3, 14_400, [14.0, 14.0, 34.0, 44.0], 0.88, (24.0, 29.0)),
        ],
    )

    detail_response = client.get(
        f"/api/v1/history/tracks/{result_version_id}:{camera_id}:{stream_session_id}:27",
        headers=headers,
    )

    assert detail_response.status_code == 200
    assert detail_response.json()["history_handoff"]["anchor_state"] == "clamped"
    assert detail_response.json()["history_handoff"]["anchor_at"] == _format_api_datetime(
        HISTORY_BASE + timedelta(seconds=13)
    )


def test_history_track_detail_rejects_malformed_track_key(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)

    response = client.get("/api/v1/history/tracks/not-a-valid-key", headers=headers)

    assert response.status_code == 422


def test_history_track_detail_distinguishes_missing_track_from_missing_version(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    result_version_id = seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    missing_track_response = client.get(
        f"/api/v1/history/tracks/{result_version_id}:{camera_id}:{stream_session_id}:99999",
        headers=headers,
    )
    assert missing_track_response.status_code == 404
    assert "track identity" in missing_track_response.json()["detail"].lower()

    missing_version_response = client.get(
        f"/api/v1/history/tracks/99999:{camera_id}:{stream_session_id}:1",
        headers=headers,
    )
    assert missing_version_response.status_code == 404
    assert "result version" in missing_version_response.json()["detail"].lower()


def test_history_track_detail_uses_configured_representative_frame_limit(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_ANALYSIS_TRACK_DETAIL_FRAME_LIMIT", "2")
    get_settings.cache_clear()
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    _replace_camera_recordings(tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)
    result_version_id = _ingest_track_series(
        camera_id=camera_id,
        stream_session_id=stream_session_id,
        result_version_slug="offline-phase8-frame-limit",
        track_id=61,
        frame_specs=[
            (1, 10_000, [10.0, 12.0, 30.0, 40.0], 0.92, (20.0, 25.0)),
            (2, 12_000, [12.0, 14.0, 32.0, 42.0], 0.91, (22.0, 27.0)),
            (3, 14_000, [14.0, 16.0, 34.0, 44.0], 0.90, (24.0, 29.0)),
            (4, 16_000, [16.0, 18.0, 36.0, 46.0], 0.89, (26.0, 31.0)),
            (5, 18_000, [18.0, 20.0, 38.0, 48.0], 0.88, (28.0, 33.0)),
        ],
    )

    detail_response = client.get(
        f"/api/v1/history/tracks/{result_version_id}:{camera_id}:{stream_session_id}:61",
        headers=headers,
    )

    assert detail_response.status_code == 200
    assert len(detail_response.json()["representative_frames"]) == 2
