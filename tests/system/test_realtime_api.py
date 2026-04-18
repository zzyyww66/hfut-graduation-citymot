from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from apps.api.analysis.binding_service import sync_stream_session_analysis_binding
from apps.api.db.models import (
    AnalysisJob,
    AnalysisResultVersion,
    Camera,
    EdgeNode,
    PlatformRuntimeEvent,
    PlatformRuntimeEventState,
    RecordingSegment,
    RealtimeOperatorPreference,
    StreamSession,
    User,
)
from apps.api.db.session import SessionLocal
from apps.api.devices.runtime import reset_ingestion_runtime_manager
from apps.api.realtime import service as realtime_service
from apps.api.results import service as results_service
from apps.api.results.schemas import ResultFrameIngest, ResultIngestBatchCreate, ResultTrackIngest
from tests.system.test_auth_api import bearer_headers, seed_canonical_role_user
from tests.system.test_recordings_api import build_admin_client
from tests.system.test_results_api import EDGE_HEADERS, build_ingest_payload, seed_result_targets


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


def set_analysis_binding_state(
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


def build_operator_client(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> tuple[TestClient, dict[str, str], int, int, list[int]]:
    monkeypatch.setenv("CITYMOT_EDGE_INGEST_TOKEN", "phase5-edge-token")
    client, _admin_headers = build_admin_client(monkeypatch, tmp_path)
    with SessionLocal() as session:
        seed_canonical_role_user(
            session,
            role_slug="monitoring_operator",
            email="operator@citymot.io",
            password="operator-pass",
            display_name="Monitoring Operator",
        )

    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": "operator@citymot.io", "password": "operator-pass"},
    )
    assert login_response.status_code == 200
    headers = bearer_headers(str(login_response.json()["access_token"]))

    camera_id, stream_session_id = seed_result_targets()
    additional_camera_ids = seed_additional_realtime_channels()
    return client, headers, camera_id, stream_session_id, [camera_id, *additional_camera_ids]


def seed_additional_realtime_channels() -> list[int]:
    return seed_realtime_channels([2, 3])


def seed_realtime_channels(indexes: list[int]) -> list[int]:
    base = datetime(2026, 3, 30, 8, 30, tzinfo=UTC)

    with SessionLocal() as session:
        edge_node = session.scalar(select(EdgeNode).where(EdgeNode.slug == "api-node"))
        if edge_node is None:
            edge_node = EdgeNode(slug="api-node", name="API Node", node_type="simulated_edge")
            session.add(edge_node)
            session.flush()

        camera_ids: list[int] = []
        for index in indexes:
            slug = f"demo-{index:02d}"
            camera = Camera(
                slug=slug,
                name=f"Demo Camera {index:02d}",
                edge_node_id=edge_node.id,
                source_type="simulated_edge",
                source_uri=f"videos/{slug}.mp4",
                status="running",
            )
            session.add(camera)
            session.flush()

            stream_session = StreamSession(
                camera_id=camera.id,
                status="running",
                health_state="healthy",
                reconnect_attempts=0,
                reconnect_backoff_seconds=5,
                normalized_source={
                    "source_type": "simulated_edge",
                    "resolved_uri": f"videos/{slug}.mp4",
                    "health_state": "healthy",
                    "last_error": None,
                },
                started_at=base,
                last_heartbeat_at=base + timedelta(seconds=5),
            )
            session.add(stream_session)
            session.flush()

            session.add(
                RecordingSegment(
                    camera_id=camera.id,
                    stream_session_id=stream_session.id,
                    segment_index=0,
                    start_timestamp=base,
                    end_timestamp=base + timedelta(seconds=30),
                    local_path=f"runtime/recordings/{slug}/segment-000000",
                    container="jpeg_sequence",
                    codec="jpeg",
                    fps=25.0,
                    frame_count=750,
                    duration_seconds=30.0,
                    status="finalized",
                    integrity_flag="ok",
                )
            )
            camera_ids.append(camera.id)

        session.commit()
        return camera_ids


def lookup_active_stream_session_id(camera_id: int) -> int:
    with SessionLocal() as session:
        stream_session_id = session.scalar(
            select(StreamSession.id).where(
                StreamSession.camera_id == camera_id,
                StreamSession.stopped_at.is_(None),
            )
        )
    assert stream_session_id is not None
    return int(stream_session_id)


def build_camera_ingest_payload(
    *,
    camera_id: int,
    camera_slug: str,
    stream_session_id: int,
    frame_timestamp_ms: int,
    batch_sequence: int,
    event_type: str = "alignment_warning",
    title: str = "Alignment warning",
    detail: str = "Frame arrived slightly outside the recording window",
) -> dict[str, object]:
    payload = build_ingest_payload(
        camera_id,
        stream_session_id,
        batch_sequence=batch_sequence,
    )
    payload["camera_slug"] = camera_slug
    payload["frames"][0]["frame_timestamp_ms"] = frame_timestamp_ms
    payload["frames"][0]["events"] = [
        {
            "event_type": event_type,
            "severity": "warning",
            "title": title,
            "detail": detail,
            "focus_recommended": True,
            "focus_reason": f"result:{event_type}",
        }
    ]
    return payload


def build_empty_camera_ingest_payload(
    *,
    camera_id: int,
    camera_slug: str,
    stream_session_id: int,
    frame_timestamp_ms: int,
    batch_sequence: int,
) -> dict[str, object]:
    payload = build_ingest_payload(
        camera_id,
        stream_session_id,
        batch_sequence=batch_sequence,
    )
    payload["camera_slug"] = camera_slug
    payload["frames"][0]["frame_timestamp_ms"] = frame_timestamp_ms
    payload["frames"][0]["events"] = []
    return payload


def insert_platform_runtime_event(
    *,
    camera_id: int | None,
    stream_session_id: int | None,
    event_type: str = "recorder_stale",
    severity: str = "warning",
    title: str = "Recorder is stale",
    detail: str = "No finalized recording segment landed in the last interval",
    focus_recommended: bool = True,
    focus_reason: str | None = "recorder_stale",
    occurred_at: datetime | None = None,
) -> None:
    with SessionLocal() as session:
        session.add(
            PlatformRuntimeEvent(
                camera_id=camera_id,
                stream_session_id=stream_session_id,
                event_type=event_type,
                source_kind="platform",
                severity=severity,
                title=title,
                detail=detail,
                focus_recommended=focus_recommended,
                focus_reason=focus_reason,
                occurred_at=occurred_at or datetime(2026, 3, 30, 8, 30, 5, tzinfo=UTC),
            )
        )
        session.commit()


def seed_session_analysis_link(
    *,
    camera_id: int,
    suffix: str,
) -> tuple[int, int]:
    with SessionLocal() as session:
        target_version = AnalysisResultVersion(
            slug=f"realtime-analysis-{suffix}",
            source_type="offline_reanalysis",
            display_name=f"Realtime Analysis {suffix}",
            is_active=False,
        )
        session.add(target_version)
        session.flush()

        analysis_job = AnalysisJob(
            requested_by_user_id=None,
            job_type="auto_startup",
            status="processing",
            primary_camera_id=camera_id,
            requested_camera_ids=[camera_id],
            requested_anchor_at=datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
            window_start=datetime(2026, 3, 30, 8, 29, tzinfo=UTC),
            window_end=datetime(2026, 3, 30, 8, 31, tzinfo=UTC),
            base_result_version_id=None,
            target_result_version_id=target_version.id,
            progress_percent=40,
        )
        session.add(analysis_job)
        session.flush()
        session.commit()
        return target_version.id, analysis_job.id


def test_realtime_dashboard_snapshot_includes_unified_events_focus_media_and_handoffs(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    target_result_version_id, active_analysis_job_id = seed_session_analysis_link(
        camera_id=camera_id,
        suffix="focused",
    )
    payload = build_ingest_payload(camera_id, stream_session_id)
    payload["frames"][0]["events"] = [
        {
            "event_type": "alignment_warning",
            "severity": "warning",
            "title": "Alignment warning",
            "detail": "Frame arrived slightly outside the recording window",
            "focus_recommended": True,
            "focus_reason": "result_alignment_warning",
        }
    ]
    ingest_response = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=payload,
    )
    assert ingest_response.status_code == 202
    insert_platform_runtime_event(camera_id=camera_id, stream_session_id=stream_session_id)
    with SessionLocal() as session:
        active_session = session.get(StreamSession, stream_session_id)
        assert active_session is not None
        set_analysis_binding_state(
            session,
            stream_session=active_session,
            analysis_state="ready_with_overlay",
            analysis_origin="auto_startup",
            active_result_version_id=target_result_version_id,
            active_analysis_job_id=active_analysis_job_id,
            analysis_failure_stage=None,
            analysis_failure_reason=None,
        )
        session.commit()

    response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["focus"]["mode"] == "auto_follow"
    assert body["focus"]["camera_id"] == camera_id
    assert sum(1 for item in body["channels"] if item["focused"]) == 1
    assert sorted(item["camera_id"] for item in body["channels"]) == sorted(camera_ids)

    focused_channel = next(item for item in body["channels"] if item["focused"])
    assert focused_channel["camera_id"] == camera_id
    assert focused_channel["history_handoff_url"].startswith("/history?")
    assert focused_channel["analysis_state"] == "ready_with_overlay"
    assert focused_channel["analysis_origin"] == "auto_startup"
    assert focused_channel["active_result_version_id"] == target_result_version_id
    assert focused_channel["active_analysis_job_id"] == active_analysis_job_id
    assert focused_channel["analysis_failure_stage"] is None
    assert focused_channel["analysis_failure_reason"] is None

    assert {item["source_kind"] for item in body["events"]} >= {"result", "platform"}
    assert sum(1 for item in body["media"] if item["profile"] == "primary") == 1
    assert sum(1 for item in body["media"] if item["profile"] == "tile") == len(body["channels"]) - 1
    assert {item["camera_id"] for item in body["media"]} == set(camera_ids)
    assert isinstance(body["ws_ticket"], str) and body["ws_ticket"]


def test_realtime_dashboard_snapshot_includes_unified_events_focus_media_and_handoffs_without_active_session_uses_stopped_analysis_state(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    stopped_camera_id = camera_ids[1]
    stopped_session_id = lookup_active_stream_session_id(stopped_camera_id)
    target_result_version_id, active_analysis_job_id = seed_session_analysis_link(
        camera_id=stopped_camera_id,
        suffix="stopped",
    )

    with SessionLocal() as session:
        stopped_session = session.get(StreamSession, stopped_session_id)
        assert stopped_session is not None
        stopped_session.status = "stopped"
        stopped_session.stopped_at = datetime(2026, 3, 30, 8, 31, tzinfo=UTC)
        set_analysis_binding_state(
            session,
            stream_session=stopped_session,
            analysis_state="video_only_degraded",
            analysis_origin="auto_startup",
            active_result_version_id=target_result_version_id,
            active_analysis_job_id=active_analysis_job_id,
            analysis_failure_stage="result_ingest",
            analysis_failure_reason="publisher stalled",
        )
        session.commit()

    response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert response.status_code == 200
    body = response.json()
    stopped_channel = next(item for item in body["channels"] if item["camera_id"] == stopped_camera_id)
    assert stopped_channel["active_stream_session_id"] is None
    assert stopped_channel["analysis_state"] == "stopped"
    assert stopped_channel["analysis_origin"] is None
    assert stopped_channel["active_result_version_id"] is None
    assert stopped_channel["active_analysis_job_id"] is None
    assert stopped_channel["analysis_failure_stage"] is None
    assert stopped_channel["analysis_failure_reason"] is None


def test_realtime_channel_summary_preserves_overlay_status_distinctions(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, ready_camera_id, ready_stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    extra_camera_ids = seed_realtime_channels([4, 5])
    camera_ids.extend(extra_camera_ids)

    analysis_running_camera_id = camera_ids[1]
    analysis_failed_camera_id = camera_ids[2]
    no_active_result_camera_id = camera_ids[3]
    no_result_coverage_camera_id = camera_ids[4]

    ready_payload = build_ingest_payload(
        ready_camera_id,
        ready_stream_session_id,
        result_version_slug="realtime-demo-01-session-ready",
    )
    ready_ingest_response = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=ready_payload,
    )
    assert ready_ingest_response.status_code == 202
    ready_result_version_id = int(ready_ingest_response.json()["result_version_id"])

    analysis_running_stream_session_id = lookup_active_stream_session_id(analysis_running_camera_id)
    analysis_running_result_version_id, analysis_running_job_id = seed_session_analysis_link(
        camera_id=analysis_running_camera_id,
        suffix="running",
    )

    analysis_failed_stream_session_id = lookup_active_stream_session_id(analysis_failed_camera_id)
    analysis_failed_result_version_id, analysis_failed_job_id = seed_session_analysis_link(
        camera_id=analysis_failed_camera_id,
        suffix="failed",
    )

    no_active_result_stream_session_id = lookup_active_stream_session_id(no_active_result_camera_id)

    no_result_coverage_stream_session_id = lookup_active_stream_session_id(no_result_coverage_camera_id)
    no_result_coverage_result_version_id, _no_result_coverage_job_id = seed_session_analysis_link(
        camera_id=no_result_coverage_camera_id,
        suffix="empty",
    )

    with SessionLocal() as session:
        ready_session = session.get(StreamSession, ready_stream_session_id)
        analysis_running_session = session.get(StreamSession, analysis_running_stream_session_id)
        analysis_failed_session = session.get(StreamSession, analysis_failed_stream_session_id)
        no_active_result_session = session.get(StreamSession, no_active_result_stream_session_id)
        no_result_coverage_session = session.get(StreamSession, no_result_coverage_stream_session_id)

        assert ready_session is not None
        assert analysis_running_session is not None
        assert analysis_failed_session is not None
        assert no_active_result_session is not None
        assert no_result_coverage_session is not None

        set_analysis_binding_state(
            session,
            stream_session=ready_session,
            analysis_state="ready_with_overlay",
            analysis_origin="auto_startup",
            active_result_version_id=ready_result_version_id,
            active_analysis_job_id=None,
            analysis_failure_stage=None,
            analysis_failure_reason=None,
        )

        set_analysis_binding_state(
            session,
            stream_session=analysis_running_session,
            analysis_state="starting_analysis",
            analysis_origin="auto_startup",
            active_result_version_id=analysis_running_result_version_id,
            active_analysis_job_id=analysis_running_job_id,
            analysis_failure_stage=None,
            analysis_failure_reason=None,
        )

        set_analysis_binding_state(
            session,
            stream_session=analysis_failed_session,
            analysis_state="video_only_degraded",
            analysis_origin="auto_startup",
            active_result_version_id=analysis_failed_result_version_id,
            active_analysis_job_id=None,
            analysis_failure_stage="tracker_execution",
            analysis_failure_reason="Tracker runtime failed",
        )

        set_analysis_binding_state(
            session,
            stream_session=no_active_result_session,
            analysis_state="stopped",
            analysis_origin=None,
            active_result_version_id=None,
            active_analysis_job_id=None,
            analysis_failure_stage=None,
            analysis_failure_reason=None,
        )

        set_analysis_binding_state(
            session,
            stream_session=no_result_coverage_session,
            analysis_state="ready_with_overlay",
            analysis_origin="auto_startup",
            active_result_version_id=no_result_coverage_result_version_id,
            active_analysis_job_id=None,
            analysis_failure_stage=None,
            analysis_failure_reason=None,
        )
        session.commit()

    response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert response.status_code == 200
    payload = response.json()
    channels_by_camera_id = {item["camera_id"]: item for item in payload["channels"]}

    assert channels_by_camera_id[ready_camera_id]["overlay_status"] == "ready"
    assert (
        channels_by_camera_id[ready_camera_id]["overlay_status_reason"]
        == "Overlay is ready for the current monitoring session."
    )

    assert channels_by_camera_id[analysis_running_camera_id]["overlay_status"] == "analysis_running"
    assert (
        channels_by_camera_id[analysis_running_camera_id]["overlay_status_reason"]
        == "Analysis is running and overlay will appear when results are ready."
    )

    assert channels_by_camera_id[analysis_failed_camera_id]["overlay_status"] == "analysis_failed"
    assert channels_by_camera_id[analysis_failed_camera_id]["overlay_status_reason"] == "Tracker runtime failed"

    assert channels_by_camera_id[no_active_result_camera_id]["overlay_status"] == "no_active_result_version"
    assert (
        channels_by_camera_id[no_active_result_camera_id]["overlay_status_reason"]
        == "The current stream session has no active monitoring result version."
    )

    assert channels_by_camera_id[no_result_coverage_camera_id]["overlay_status"] == "no_result_coverage"
    assert (
        channels_by_camera_id[no_result_coverage_camera_id]["overlay_status_reason"]
        == "The active monitoring result version has no overlay coverage yet."
    )


def test_realtime_dashboard_uses_bound_result_version_for_freshness_and_latest_counts(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    now = datetime.now(UTC)

    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        stream_session = session.get(StreamSession, stream_session_id)
        assert camera is not None
        assert stream_session is not None

        results_service.ingest_result_batch(
            session,
            ResultIngestBatchCreate(
                camera_id=camera.id,
                camera_slug=camera.slug,
                stream_session_id=stream_session.id,
                dataset_slug="dashboard-canonical",
                dataset_started_at=now - timedelta(minutes=10),
                result_source_type="realtime",
                result_version_slug="realtime",
                channel_offset_ms=0,
                batch_sequence=10,
                frames=[
                    ResultFrameIngest(
                        frame_index=10,
                        frame_timestamp_ms=0,
                        detections=[],
                        tracks=[],
                        track_points=[],
                        events=[],
                    )
                ],
            ),
        )
        results_service.ingest_result_batch(
            session,
            ResultIngestBatchCreate(
                camera_id=camera.id,
                camera_slug=camera.slug,
                stream_session_id=stream_session.id,
                dataset_slug="dashboard-bound",
                dataset_started_at=now - timedelta(minutes=1),
                result_source_type="realtime",
                result_version_slug="dashboard-bound-version",
                channel_offset_ms=0,
                batch_sequence=11,
                frames=[
                    ResultFrameIngest(
                        frame_index=11,
                        frame_timestamp_ms=0,
                        detections=[
                            {"bbox": [1, 2, 3, 4], "score": 0.91, "class_id": 0},
                            {"bbox": [5, 6, 7, 8], "score": 0.89, "class_id": 0},
                        ],
                        tracks=[
                            ResultTrackIngest(track_id=801, bbox=[1, 2, 3, 4], score=0.93, class_id=0),
                            ResultTrackIngest(track_id=802, bbox=[5, 6, 7, 8], score=0.92, class_id=0),
                        ],
                        track_points=[],
                        events=[],
                    )
                ],
            ),
        )
        canonical_version = session.scalar(
            select(AnalysisResultVersion).where(AnalysisResultVersion.slug == "realtime")
        )
        bound_version = session.scalar(
            select(AnalysisResultVersion).where(AnalysisResultVersion.slug == "dashboard-bound-version")
        )
        assert canonical_version is not None
        assert bound_version is not None
        bound_version_id = bound_version.id

        set_analysis_binding_state(
            session,
            stream_session=stream_session,
            analysis_state="ready_with_overlay",
            analysis_origin="realtime",
            active_result_version_id=bound_version.id,
            active_analysis_job_id=None,
            analysis_failure_stage=None,
            analysis_failure_reason=None,
        )
        stream_session.active_result_version_id = canonical_version.id
        stream_session.analysis_origin = "auto_startup"
        session.commit()

    response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert response.status_code == 200
    body = response.json()
    channel = next(item for item in body["channels"] if item["camera_id"] == camera_id)
    assert channel["active_result_version_id"] == bound_version_id
    assert channel["latest_detection_count"] == 2
    assert channel["latest_track_count"] == 2
    assert channel["result_freshness"] == "fresh"


def test_realtime_dashboard_snapshot_synthesizes_platform_runtime_events_from_current_state(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    offline_camera_id = camera_ids[1]
    degraded_camera_id = camera_ids[2]
    offline_session_id = lookup_active_stream_session_id(offline_camera_id)
    degraded_session_id = lookup_active_stream_session_id(degraded_camera_id)

    ingest_response = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=build_camera_ingest_payload(
            camera_id=camera_id,
            camera_slug="demo-01",
            stream_session_id=stream_session_id,
            frame_timestamp_ms=120000,
            batch_sequence=1,
            event_type="intrusion_detected",
            title="Intrusion detected",
            detail="Result event should remain visible alongside synthesized runtime conditions.",
        ),
    )
    assert ingest_response.status_code == 202

    with SessionLocal() as session:
        active_stream_session = session.get(StreamSession, stream_session_id)
        realtime_version = session.scalar(
            select(AnalysisResultVersion).where(AnalysisResultVersion.slug == "realtime")
        )
        offline_session = session.get(StreamSession, offline_session_id)
        offline_camera = session.get(Camera, offline_camera_id)
        degraded_segment = session.scalar(
            select(RecordingSegment)
            .where(
                RecordingSegment.camera_id == degraded_camera_id,
                RecordingSegment.stream_session_id == degraded_session_id,
            )
            .order_by(RecordingSegment.end_timestamp.desc(), RecordingSegment.id.desc())
        )
        assert active_stream_session is not None
        assert realtime_version is not None
        assert offline_session is not None
        assert offline_camera is not None
        assert degraded_segment is not None

        set_analysis_binding_state(
            session,
            stream_session=active_stream_session,
            analysis_state="ready_with_overlay",
            analysis_origin="realtime",
            active_result_version_id=realtime_version.id,
            active_analysis_job_id=None,
            analysis_failure_stage=None,
            analysis_failure_reason=None,
        )
        offline_session.status = "offline"
        offline_session.health_state = "offline"
        offline_session.last_error = "Heartbeat lost from edge device"
        offline_camera.status = "offline"
        offline_camera.last_error = "Heartbeat lost from edge device"

        degraded_segment.status = "failed"
        degraded_segment.integrity_flag = "corrupt"
        degraded_segment.last_error = "Recorder storage is unavailable"
        session.add_all([offline_session, offline_camera, degraded_segment])
        session.commit()

    class FakeRuntimeManager:
        def get_result_snapshot(self, requested_camera_id: int):
            if requested_camera_id != camera_id:
                return None
            return SimpleNamespace(
                dataset_slug="phase8-demo14-boxmot-baseline",
                replay_state="degraded",
                publisher_active=False,
                latest_batch_sequence=1,
                latest_frame_timestamp=datetime(2026, 3, 30, 8, 32, tzinfo=UTC),
                last_successful_ingest_at=datetime(2026, 3, 30, 8, 32, tzinfo=UTC),
                latest_duplicate_delivery_count=0,
                alignment_warning_count=1,
                last_publish_error="Replay publisher stalled",
            )

    monkeypatch.setattr(realtime_service, "get_ingestion_runtime_manager", lambda: FakeRuntimeManager())

    response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert any(
        event["source_kind"] == "result" and event["event_type"] == "intrusion_detected"
        for event in body["events"]
    )

    platform_events = [event for event in body["events"] if event["source_kind"] == "platform"]
    platform_event_types = {event["event_type"] for event in platform_events}
    assert {
        "device_offline",
        "recorder_stale",
        "recorder_degraded",
        "result_freshness_stale",
        "result_freshness_missing",
        "result_ingest_degraded",
        "alignment_warning",
    } <= platform_event_types
    assert any(
        event["event_type"] == "device_offline" and event["camera_id"] == offline_camera_id
        for event in platform_events
    )
    assert any(
        event["event_type"] == "recorder_degraded" and event["camera_id"] == degraded_camera_id
        for event in platform_events
    )


def test_realtime_dashboard_snapshot_dedupes_runtime_platform_event_rows_across_repeated_reads(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    offline_camera_id = camera_ids[1]
    offline_session_id = lookup_active_stream_session_id(offline_camera_id)

    with SessionLocal() as session:
        offline_session = session.get(StreamSession, offline_session_id)
        offline_camera = session.get(Camera, offline_camera_id)
        assert offline_session is not None
        assert offline_camera is not None

        offline_session.status = "offline"
        offline_session.health_state = "offline"
        offline_session.last_error = "Heartbeat lost from edge device"
        offline_camera.status = "offline"
        offline_camera.last_error = "Heartbeat lost from edge device"
        session.add_all([offline_session, offline_camera])
        session.commit()

    # A2: GETs no longer mutate PlatformRuntimeEventState. Drive the
    # reconciler synchronously before each GET so subsequent reads and
    # dedupe assertions observe the reconciled rows.
    with SessionLocal() as session:
        realtime_service.reconcile_platform_runtime_events(session)

    first_response = client.get("/api/v1/realtime/dashboard", headers=headers)
    second_response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert first_response.status_code == 200
    assert second_response.status_code == 200

    with SessionLocal() as session:
        device_offline_count = session.scalar(
            select(func.count(PlatformRuntimeEvent.id)).where(
                PlatformRuntimeEvent.camera_id == offline_camera_id,
                PlatformRuntimeEvent.stream_session_id == offline_session_id,
                PlatformRuntimeEvent.event_type == "device_offline",
            )
        )
        active_state_count = session.scalar(
            select(func.count(PlatformRuntimeEventState.id)).where(
                PlatformRuntimeEventState.camera_id == offline_camera_id,
                PlatformRuntimeEventState.stream_session_id == offline_session_id,
                PlatformRuntimeEventState.event_type == "device_offline",
            )
        )

    assert int(device_offline_count or 0) == 1
    assert int(active_state_count or 0) == 1


def test_realtime_dashboard_reactivated_platform_condition_preserves_history_without_duplicate_active_event(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    offline_camera_id = camera_ids[1]
    offline_session_id = lookup_active_stream_session_id(offline_camera_id)

    with SessionLocal() as session:
        offline_session = session.get(StreamSession, offline_session_id)
        offline_camera = session.get(Camera, offline_camera_id)
        assert offline_session is not None
        assert offline_camera is not None

        offline_session.status = "offline"
        offline_session.health_state = "offline"
        offline_session.last_error = "Heartbeat lost from edge device"
        offline_camera.status = "offline"
        offline_camera.last_error = "Heartbeat lost from edge device"
        session.add_all([offline_session, offline_camera])
        session.commit()

    # A2: state changes no longer mutate PlatformRuntimeEventState during the
    # GET handler. Reconcile synchronously after every transition so the next
    # dashboard GET reflects the updated state and event IDs.
    with SessionLocal() as session:
        realtime_service.reconcile_platform_runtime_events(session)

    first_response = client.get("/api/v1/realtime/dashboard", headers=headers)
    assert first_response.status_code == 200

    with SessionLocal() as session:
        recovered_session = session.get(StreamSession, offline_session_id)
        recovered_camera = session.get(Camera, offline_camera_id)
        assert recovered_session is not None
        assert recovered_camera is not None

        recovered_session.status = "running"
        recovered_session.health_state = "healthy"
        recovered_session.last_error = None
        recovered_camera.status = "running"
        recovered_camera.last_error = None
        session.add_all([recovered_session, recovered_camera])
        session.commit()

    with SessionLocal() as session:
        realtime_service.reconcile_platform_runtime_events(session)

    recovered_response = client.get("/api/v1/realtime/dashboard", headers=headers)
    assert recovered_response.status_code == 200

    with SessionLocal() as session:
        reactivated_session = session.get(StreamSession, offline_session_id)
        reactivated_camera = session.get(Camera, offline_camera_id)
        assert reactivated_session is not None
        assert reactivated_camera is not None

        reactivated_session.status = "offline"
        reactivated_session.health_state = "offline"
        reactivated_session.last_error = "Heartbeat lost from edge device"
        reactivated_camera.status = "offline"
        reactivated_camera.last_error = "Heartbeat lost from edge device"
        session.add_all([reactivated_session, reactivated_camera])
        session.commit()

    with SessionLocal() as session:
        realtime_service.reconcile_platform_runtime_events(session)

    reactivated_response = client.get("/api/v1/realtime/dashboard", headers=headers)
    assert reactivated_response.status_code == 200
    reactivated_body = reactivated_response.json()
    device_offline_events = [
        event
        for event in reactivated_body["events"]
        if event["camera_id"] == offline_camera_id
        and event["source_kind"] == "platform"
        and event["event_type"] == "device_offline"
    ]

    with SessionLocal() as session:
        historical_event_rows = session.scalars(
            select(PlatformRuntimeEvent)
            .where(
                PlatformRuntimeEvent.camera_id == offline_camera_id,
                PlatformRuntimeEvent.stream_session_id == offline_session_id,
                PlatformRuntimeEvent.event_type == "device_offline",
            )
            .order_by(PlatformRuntimeEvent.id.asc())
        ).all()
        device_offline_count = session.scalar(
            select(func.count(PlatformRuntimeEvent.id)).where(
                PlatformRuntimeEvent.camera_id == offline_camera_id,
                PlatformRuntimeEvent.stream_session_id == offline_session_id,
                PlatformRuntimeEvent.event_type == "device_offline",
            )
        )

    assert len(device_offline_events) == 2
    assert int(device_offline_count or 0) == 2
    assert historical_event_rows
    latest_event_id = historical_event_rows[-1].id
    assert sum(event["event_id"] == f"platform-{latest_event_id}" for event in device_offline_events) == 1


def test_realtime_dashboard_clears_platform_active_state_when_condition_resolves(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    offline_camera_id = camera_ids[1]
    offline_session_id = lookup_active_stream_session_id(offline_camera_id)

    with SessionLocal() as session:
        offline_session = session.get(StreamSession, offline_session_id)
        offline_camera = session.get(Camera, offline_camera_id)
        assert offline_session is not None
        assert offline_camera is not None

        offline_session.status = "offline"
        offline_session.health_state = "offline"
        offline_session.last_error = "Heartbeat lost from edge device"
        offline_camera.status = "offline"
        offline_camera.last_error = "Heartbeat lost from edge device"
        session.add_all([offline_session, offline_camera])
        session.commit()

    # A2: state changes now flow through the reconciler. Drive it synchronously
    # before each GET/DB inspection so the test observes deterministic state.
    with SessionLocal() as session:
        realtime_service.reconcile_platform_runtime_events(session)

    first_response = client.get("/api/v1/realtime/dashboard", headers=headers)
    assert first_response.status_code == 200

    with SessionLocal() as session:
        active_state_count = session.scalar(
            select(func.count(PlatformRuntimeEventState.id)).where(
                PlatformRuntimeEventState.camera_id == offline_camera_id,
                PlatformRuntimeEventState.stream_session_id == offline_session_id,
                PlatformRuntimeEventState.event_type == "device_offline",
            )
        )

    assert int(active_state_count or 0) == 1

    with SessionLocal() as session:
        recovered_session = session.get(StreamSession, offline_session_id)
        recovered_camera = session.get(Camera, offline_camera_id)
        assert recovered_session is not None
        assert recovered_camera is not None

        recovered_session.status = "running"
        recovered_session.health_state = "healthy"
        recovered_session.last_error = None
        recovered_camera.status = "running"
        recovered_camera.last_error = None
        session.add_all([recovered_session, recovered_camera])
        session.commit()

    with SessionLocal() as session:
        realtime_service.reconcile_platform_runtime_events(session)

    recovered_response = client.get("/api/v1/realtime/dashboard", headers=headers)
    assert recovered_response.status_code == 200

    with SessionLocal() as session:
        active_state_count = session.scalar(
            select(func.count(PlatformRuntimeEventState.id)).where(
                PlatformRuntimeEventState.camera_id == offline_camera_id,
                PlatformRuntimeEventState.stream_session_id == offline_session_id,
                PlatformRuntimeEventState.event_type == "device_offline",
            )
        )
        historical_event_count = session.scalar(
            select(func.count(PlatformRuntimeEvent.id)).where(
                PlatformRuntimeEvent.camera_id == offline_camera_id,
                PlatformRuntimeEvent.stream_session_id == offline_session_id,
                PlatformRuntimeEvent.event_type == "device_offline",
            )
        )

    assert int(active_state_count or 0) == 0
    assert int(historical_event_count or 0) == 1


def test_merge_realtime_events_keeps_active_platform_event_visible_when_recent_window_is_full(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_EVENT_LIMIT", "3")
    realtime_service.get_settings.cache_clear()
    try:
        base = datetime(2026, 3, 30, 8, 30, tzinfo=UTC)
        recent_events = [
            realtime_service.RealtimeEventRead(
                event_id=f"recent-{index}",
                camera_id=1,
                event_type=f"recent_event_{index}",
                source_kind="result",
                severity="warning",
                occurred_at=base + timedelta(seconds=index),
                title=f"Recent event {index}",
                detail=f"recent detail {index}",
                focus_recommended=False,
                focus_reason=None,
            )
            for index in range(3)
        ]
        active_platform_events = [
            realtime_service.RealtimeEventRead(
                event_id="platform-active-device-offline",
                camera_id=2,
                event_type="device_offline",
                source_kind="platform",
                severity="critical",
                occurred_at=base + timedelta(seconds=10),
                title="Camera 02 device offline",
                detail="Current active platform alert must remain visible.",
                focus_recommended=False,
                focus_reason=None,
            )
        ]

        merged = realtime_service.merge_realtime_events(recent_events, active_platform_events)

        assert len(merged) == 3
        assert any(event.event_id == "platform-active-device-offline" for event in merged)
        assert any(event.event_id == "recent-2" for event in merged)
    finally:
        realtime_service.get_settings.cache_clear()


def test_merge_realtime_events_keeps_multiple_active_platform_events_visible_when_recent_window_is_full(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_EVENT_LIMIT", "5")
    realtime_service.get_settings.cache_clear()
    try:
        base = datetime(2026, 3, 30, 8, 30, tzinfo=UTC)
        recent_events = [
            realtime_service.RealtimeEventRead(
                event_id=f"recent-{index}",
                camera_id=1,
                event_type=f"recent_event_{index}",
                source_kind="result",
                severity="warning",
                occurred_at=base + timedelta(seconds=index),
                title=f"Recent event {index}",
                detail=f"recent detail {index}",
                focus_recommended=False,
                focus_reason=None,
            )
            for index in range(5)
        ]
        active_platform_events = [
            realtime_service.RealtimeEventRead(
                event_id="platform-active-device-offline",
                camera_id=2,
                event_type="device_offline",
                source_kind="platform",
                severity="critical",
                occurred_at=base + timedelta(seconds=10),
                title="Camera 02 device offline",
                detail="Current active platform alert must remain visible.",
                focus_recommended=False,
                focus_reason=None,
            ),
            realtime_service.RealtimeEventRead(
                event_id="platform-active-recorder-stale",
                camera_id=3,
                event_type="recorder_stale",
                source_kind="platform",
                severity="warning",
                occurred_at=base + timedelta(seconds=11),
                title="Camera 03 recorder stale",
                detail="A second active platform alert must also remain visible.",
                focus_recommended=False,
                focus_reason=None,
            ),
        ]

        merged = realtime_service.merge_realtime_events(recent_events, active_platform_events)

        assert len(merged) == 5
        assert any(event.event_id == "platform-active-device-offline" for event in merged)
        assert any(event.event_id == "platform-active-recorder-stale" for event in merged)
        assert any(event.event_id == "recent-4" for event in merged)
    finally:
        realtime_service.get_settings.cache_clear()


def test_realtime_dashboard_channel_alert_count_counts_active_alerts_not_info_noise(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    target_camera_id = camera_ids[1]
    target_stream_session_id = lookup_active_stream_session_id(target_camera_id)

    info_payload = build_ingest_payload(
        target_camera_id,
        target_stream_session_id,
        batch_sequence=1,
    )
    info_payload["camera_slug"] = "demo-02"
    info_payload["frames"][0]["frame_timestamp_ms"] = 125000
    info_payload["frames"][0]["events"] = [
        {
            "event_type": "status_ping",
            "severity": "info",
            "title": "Status ping",
            "detail": "Informational status update that should not count as an active alert.",
            "focus_recommended": False,
            "focus_reason": None,
        },
        {
            "event_type": "heartbeat_restored",
            "severity": "info",
            "title": "Heartbeat restored",
            "detail": "Informational recovery event that should remain visible but not inflate alert count.",
            "focus_recommended": False,
            "focus_reason": None,
        },
    ]

    ingest_response = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=info_payload,
    )
    assert ingest_response.status_code == 202

    admin_login = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@citymot.io", "password": "super-secret-pass"},
    )
    assert admin_login.status_code == 200
    admin_headers = bearer_headers(str(admin_login.json()["access_token"]))

    stop_response = client.post(
        f"/api/v1/devices/cameras/{target_camera_id}/stop",
        headers=admin_headers,
    )
    assert stop_response.status_code == 200

    response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert response.status_code == 200
    body = response.json()
    target_channel = next(channel for channel in body["channels"] if channel["camera_id"] == target_camera_id)
    assert any(
        event["camera_id"] == target_camera_id and event["severity"] == "info"
        for event in body["events"]
    )
    assert any(
        event["camera_id"] == target_camera_id and event["event_type"] == "device_offline"
        for event in body["events"]
    )
    assert target_channel["alert_count"] == 1


def test_realtime_dashboard_snapshot_does_not_treat_historical_alignment_warnings_as_active_alerts(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    target_camera_id = camera_ids[1]
    target_stream_session_id = lookup_active_stream_session_id(target_camera_id)

    with SessionLocal() as session:
        session.add(
            RecordingSegment(
                camera_id=target_camera_id,
                stream_session_id=target_stream_session_id,
                segment_index=1,
                start_timestamp=datetime(2026, 3, 30, 8, 31, 0, tzinfo=UTC),
                end_timestamp=datetime(2026, 3, 30, 8, 31, 30, tzinfo=UTC),
                local_path="runtime/recordings/demo-02/segment-000001",
                container="jpeg_sequence",
                codec="jpeg",
                fps=25.0,
                frame_count=750,
                duration_seconds=30.0,
                status="finalized",
                integrity_flag="ok",
            )
        )
        session.commit()

    warning_payload = build_empty_camera_ingest_payload(
        camera_id=target_camera_id,
        camera_slug="demo-02",
        stream_session_id=target_stream_session_id,
        frame_timestamp_ms=40000,
        batch_sequence=1,
    )
    warning_response = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=warning_payload,
    )
    assert warning_response.status_code == 202

    clean_payload = build_empty_camera_ingest_payload(
        camera_id=target_camera_id,
        camera_slug="demo-02",
        stream_session_id=target_stream_session_id,
        frame_timestamp_ms=70000,
        batch_sequence=2,
    )
    clean_response = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=clean_payload,
    )
    assert clean_response.status_code == 202

    monkeypatch.setattr(realtime_service, "_result_freshness", lambda result_status, now: "fresh")
    monkeypatch.setattr(
        realtime_service,
        "list_camera_recording_statuses",
        lambda db, camera_ids, *, include_expired=True: {
            camera_id: {
                "camera_id": camera_id,
                "health_state": "recording",
                "writer_active": True,
                "active_segment_id": None,
                "latest_segment_id": 1,
                "latest_segment_status": "finalized",
                "latest_integrity_flag": "ok",
                "latest_error": None,
                "last_finalized_at": datetime(2026, 3, 30, 8, 30, 30, tzinfo=UTC),
                "retention_days": 7,
                "next_expiry_at": None,
            }
            for camera_id in camera_ids
        },
        raising=False,
    )
    monkeypatch.setattr(
        realtime_service,
        "build_media_descriptors",
        lambda *, db, user_id, channels, focus_camera_id, publication_policy, eager_secondary_limit, ttl_seconds, now: [
            realtime_service.RealtimeMediaDescriptorRead(
                camera_id=channel.camera_id,
                profile="primary" if channel.camera_id == focus_camera_id else "tile",
                playlist_url=f"/api/v1/realtime/media/cameras/{channel.camera_id}/tile/index.m3u8?ticket=test",
                expires_at=now + timedelta(seconds=30),
                latency_class="live-window",
                status="ready",
            )
            for channel in channels
        ],
    )

    response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert response.status_code == 200
    body = response.json()
    target_channel = next(channel for channel in body["channels"] if channel["camera_id"] == target_camera_id)
    assert target_channel["alert_count"] == 0
    assert not any(
        event["camera_id"] == target_camera_id
        and event["source_kind"] == "platform"
        and event["event_type"] == "alignment_warning"
        for event in body["events"]
    )


def test_realtime_dashboard_snapshot_builds_channel_summaries_only_once_per_read(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)

    original_build_channel_summaries = realtime_service.build_channel_summaries
    call_count = 0

    def counting_build_channel_summaries(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        return original_build_channel_summaries(*args, **kwargs)

    monkeypatch.setattr(
        realtime_service,
        "build_channel_summaries",
        counting_build_channel_summaries,
    )
    monkeypatch.setattr(
        realtime_service,
        "build_media_descriptors",
        lambda *, db, user_id, channels, focus_camera_id, publication_policy, eager_secondary_limit, ttl_seconds, now: [
            realtime_service.RealtimeMediaDescriptorRead(
                camera_id=channel.camera_id,
                profile="primary" if channel.camera_id == focus_camera_id else "tile",
                playlist_url=f"/api/v1/realtime/media/cameras/{channel.camera_id}/tile/index.m3u8?ticket=test",
                expires_at=now + timedelta(seconds=30),
                latency_class="live-window",
                status="ready",
            )
            for channel in channels
        ],
    )
    monkeypatch.setattr(
        realtime_service,
        "build_platform_runtime_events",
        lambda **kwargs: [],
    )

    response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert response.status_code == 200
    assert call_count == 1


def test_realtime_dashboard_uses_active_stream_session_accessor_when_available(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)

    batch_calls: list[int] = []
    original_list_active_stream_sessions = realtime_service.list_active_stream_sessions

    def fail_list_stream_sessions(*args, **kwargs):
        raise AssertionError("dashboard should not load full stream session history")

    def stub_list_active_stream_sessions(db, *, camera_ids=None):
        batch_calls.append(1)
        return original_list_active_stream_sessions(db, camera_ids=camera_ids)

    monkeypatch.setattr(
        realtime_service,
        "list_stream_sessions",
        fail_list_stream_sessions,
        raising=False,
    )
    monkeypatch.setattr(
        realtime_service,
        "list_active_stream_sessions",
        stub_list_active_stream_sessions,
        raising=False,
    )
    monkeypatch.setattr(
        realtime_service,
        "build_media_descriptors",
        lambda *, db, user_id, channels, focus_camera_id, publication_policy, eager_secondary_limit, ttl_seconds, now: [
            realtime_service.RealtimeMediaDescriptorRead(
                camera_id=channel.camera_id,
                profile="primary" if channel.camera_id == focus_camera_id else "tile",
                playlist_url=f"/api/v1/realtime/media/cameras/{channel.camera_id}/tile/index.m3u8?ticket=test",
                expires_at=now + timedelta(seconds=30),
                latency_class="live-window",
                status="ready",
            )
            for channel in channels
        ],
    )

    response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert response.status_code == 200
    assert batch_calls == [1]


def test_realtime_dashboard_uses_batch_recording_status_accessor_when_available(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)

    batch_calls: list[tuple[int, ...]] = []

    def fail_get_camera_recording_status(*args, **kwargs):
        raise AssertionError("dashboard should not fetch recording status one camera at a time")

    def stub_list_camera_recording_statuses(db, camera_ids, *, include_expired=True):
        del db, include_expired
        batch_calls.append(tuple(camera_ids))
        return {
            camera_id: {
                "camera_id": camera_id,
                "health_state": "recording",
                "writer_active": True,
                "active_segment_id": None,
                "latest_segment_id": 1,
                "latest_segment_status": "finalized",
                "latest_integrity_flag": "ok",
                "latest_error": None,
                "last_finalized_at": datetime(2026, 3, 30, 8, 30, 30, tzinfo=UTC),
                "retention_days": 7,
                "next_expiry_at": None,
            }
            for camera_id in camera_ids
        }

    monkeypatch.setattr(
        realtime_service,
        "get_camera_recording_status",
        fail_get_camera_recording_status,
    )
    monkeypatch.setattr(
        realtime_service,
        "list_camera_recording_statuses",
        stub_list_camera_recording_statuses,
        raising=False,
    )
    monkeypatch.setattr(
        realtime_service,
        "build_media_descriptors",
        lambda *, db, user_id, channels, focus_camera_id, publication_policy, eager_secondary_limit, ttl_seconds, now: [
            realtime_service.RealtimeMediaDescriptorRead(
                camera_id=channel.camera_id,
                profile="primary" if channel.camera_id == focus_camera_id else "tile",
                playlist_url=f"/api/v1/realtime/media/cameras/{channel.camera_id}/tile/index.m3u8?ticket=test",
                expires_at=now + timedelta(seconds=30),
                latency_class="live-window",
                status="ready",
            )
            for channel in channels
        ],
    )

    response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert response.status_code == 200
    assert len(batch_calls) == 1
    assert set(batch_calls[0]) == {channel["camera_id"] for channel in response.json()["channels"]}


def test_realtime_dashboard_uses_batch_analysis_binding_accessor_when_available(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)

    batch_calls: list[tuple[int, ...]] = []

    def fail_resolve_active_result_version_id_for_session(*args, **kwargs):
        raise AssertionError("dashboard should not resolve active result version one session at a time")

    def stub_resolve_stream_analysis_bindings(db, *, stream_sessions):
        del db
        sessions = list(stream_sessions)
        batch_calls.append(tuple(int(session.id) for session in sessions))
        return {
            int(session.id): realtime_service.ResolvedStreamAnalysisBinding(
                stream_session_id=int(session.id),
                analysis_state=session.analysis_state,
                analysis_origin=session.analysis_origin,
                active_result_version_id=session.active_result_version_id,
                active_analysis_job_id=session.active_analysis_job_id,
                analysis_failure_stage=session.analysis_failure_stage,
                analysis_failure_reason=session.analysis_failure_reason,
                sourced_from_binding=False,
            )
            for session in sessions
        }

    monkeypatch.setattr(
        realtime_service,
        "resolve_active_result_version_id_for_session",
        fail_resolve_active_result_version_id_for_session,
    )
    monkeypatch.setattr(
        realtime_service,
        "resolve_stream_analysis_bindings",
        stub_resolve_stream_analysis_bindings,
        raising=False,
    )
    monkeypatch.setattr(
        realtime_service,
        "build_media_descriptors",
        lambda *, db, user_id, channels, focus_camera_id, publication_policy, eager_secondary_limit, ttl_seconds, now: [
            realtime_service.RealtimeMediaDescriptorRead(
                camera_id=channel.camera_id,
                profile="primary" if channel.camera_id == focus_camera_id else "tile",
                playlist_url=f"/api/v1/realtime/media/cameras/{channel.camera_id}/tile/index.m3u8?ticket=test",
                expires_at=now + timedelta(seconds=30),
                latency_class="live-window",
                status="ready",
            )
            for channel in channels
        ],
    )

    response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert response.status_code == 200
    assert len(batch_calls) == 1
    assert len(batch_calls[0]) == len(response.json()["channels"])


def test_realtime_dashboard_snapshot_keeps_sparse_recent_result_event_after_many_newer_empty_frames(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    event_response = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=build_camera_ingest_payload(
            camera_id=camera_id,
            camera_slug="demo-01",
            stream_session_id=stream_session_id,
            frame_timestamp_ms=1000,
            batch_sequence=1,
            event_type="alignment_warning",
            title="Alignment warning",
            detail="Sparse warning event that should survive later empty frames",
        ),
    )
    assert event_response.status_code == 202

    for batch_sequence in range(2, 108):
        empty_response = client.post(
            "/api/v1/results/ingest/batches",
            headers=EDGE_HEADERS,
            json=build_empty_camera_ingest_payload(
                camera_id=camera_id,
                camera_slug="demo-01",
                stream_session_id=stream_session_id,
                frame_timestamp_ms=1000 + (batch_sequence * 40),
                batch_sequence=batch_sequence,
            ),
        )
        assert empty_response.status_code == 202

    response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert response.status_code == 200
    body = response.json()
    result_event = next(
        event
        for event in body["events"]
        if event["source_kind"] == "result" and event["detail"] == "Sparse warning event that should survive later empty frames"
    )
    assert result_event["camera_id"] == camera_id


def test_realtime_dashboard_snapshot_prefers_higher_priority_event_over_newer_warning(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    warning_camera_id = camera_ids[1]
    critical_camera_id = camera_ids[2]
    warning_session_id = lookup_active_stream_session_id(warning_camera_id)
    critical_session_id = lookup_active_stream_session_id(critical_camera_id)

    insert_platform_runtime_event(
        camera_id=warning_camera_id,
        stream_session_id=warning_session_id,
        event_type="alignment_warning",
        severity="warning",
        title="Fresh warning",
        detail="A newer warning landed on camera 2",
        focus_reason="platform:warning",
        occurred_at=datetime(2026, 3, 30, 8, 30, 6, tzinfo=UTC),
    )
    insert_platform_runtime_event(
        camera_id=critical_camera_id,
        stream_session_id=critical_session_id,
        event_type="stream_failure",
        severity="critical",
        title="Slightly older critical event",
        detail="A critical failure landed slightly earlier on camera 3",
        focus_reason="platform:critical",
        occurred_at=datetime(2026, 3, 30, 8, 30, 5, tzinfo=UTC),
    )

    response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["focus"]["camera_id"] == critical_camera_id


def test_realtime_dashboard_snapshot_penalizes_degraded_channel_when_equal_priority_events_compete(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    healthy_camera_id = camera_ids[1]
    degraded_camera_id = camera_ids[2]
    healthy_session_id = lookup_active_stream_session_id(healthy_camera_id)
    degraded_session_id = lookup_active_stream_session_id(degraded_camera_id)

    with SessionLocal() as session:
        degraded_stream_session = session.get(StreamSession, degraded_session_id)
        degraded_camera = session.get(Camera, degraded_camera_id)
        assert degraded_stream_session is not None
        assert degraded_camera is not None
        degraded_stream_session.status = "degraded"
        degraded_stream_session.health_state = "degraded"
        degraded_stream_session.last_error = "Decode jitter exceeded threshold"
        degraded_camera.status = "degraded"
        degraded_camera.last_error = "Decode jitter exceeded threshold"
        session.add_all([degraded_stream_session, degraded_camera])
        session.commit()

    insert_platform_runtime_event(
        camera_id=healthy_camera_id,
        stream_session_id=healthy_session_id,
        event_type="alignment_warning",
        severity="warning",
        title="Healthy channel warning",
        detail="A healthy channel should outrank a degraded channel when event severity ties.",
        focus_reason="platform:healthy_warning",
        occurred_at=datetime(2026, 3, 30, 8, 30, 5, tzinfo=UTC),
    )
    insert_platform_runtime_event(
        camera_id=degraded_camera_id,
        stream_session_id=degraded_session_id,
        event_type="alignment_warning",
        severity="warning",
        title="Degraded channel warning",
        detail="A slightly newer warning landed on a degraded channel.",
        focus_reason="platform:degraded_warning",
        occurred_at=datetime(2026, 3, 30, 8, 30, 6, tzinfo=UTC),
    )

    response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["focus"]["camera_id"] == healthy_camera_id


def test_realtime_dashboard_snapshot_persists_auto_focus_state_across_repeated_snapshots(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    first_auto_camera_id = camera_ids[1]
    same_priority_camera_id = camera_ids[2]
    first_session_id = lookup_active_stream_session_id(first_auto_camera_id)
    second_session_id = lookup_active_stream_session_id(same_priority_camera_id)

    first_event_response = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=build_camera_ingest_payload(
            camera_id=first_auto_camera_id,
            camera_slug="demo-02",
            stream_session_id=first_session_id,
            frame_timestamp_ms=1000,
            batch_sequence=11,
        ),
    )
    assert first_event_response.status_code == 202

    first_snapshot = client.get("/api/v1/realtime/dashboard", headers=headers)
    assert first_snapshot.status_code == 200
    first_body = first_snapshot.json()
    assert first_body["focus"]["camera_id"] == first_auto_camera_id

    with SessionLocal() as session:
        operator_user_id = session.scalar(select(User.id).where(User.email == "operator@citymot.io"))
        first_preference = session.scalar(
            select(RealtimeOperatorPreference).where(RealtimeOperatorPreference.user_id == operator_user_id)
        )

    assert first_preference is not None
    first_focus_changed_at = first_preference.last_focus_changed_at
    assert first_focus_changed_at is not None

    second_event_response = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=build_camera_ingest_payload(
            camera_id=same_priority_camera_id,
            camera_slug="demo-03",
            stream_session_id=second_session_id,
            frame_timestamp_ms=2000,
            batch_sequence=22,
            detail="A second warning arrived on another camera immediately after the first switch",
        ),
    )
    assert second_event_response.status_code == 202

    second_snapshot = client.get("/api/v1/realtime/dashboard", headers=headers)
    assert second_snapshot.status_code == 200
    second_body = second_snapshot.json()
    assert second_body["focus"]["camera_id"] == first_auto_camera_id
    assert second_body["focus"]["cooldown_active"] is True

    with SessionLocal() as session:
        second_preference = session.scalar(
            select(RealtimeOperatorPreference).where(RealtimeOperatorPreference.user_id == operator_user_id)
        )

    assert second_preference is not None
    assert second_preference.locked_camera_id == first_auto_camera_id
    assert second_preference.last_focus_changed_at == first_focus_changed_at


def test_realtime_dashboard_snapshot_allows_switch_when_old_warning_ages_out_of_event_window(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    stale_warning_camera_id = camera_ids[1]
    fresh_warning_camera_id = camera_ids[2]
    stale_warning_session_id = lookup_active_stream_session_id(stale_warning_camera_id)
    fresh_warning_session_id = lookup_active_stream_session_id(fresh_warning_camera_id)

    first_event_response = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=build_camera_ingest_payload(
            camera_id=stale_warning_camera_id,
            camera_slug="demo-02",
            stream_session_id=stale_warning_session_id,
            frame_timestamp_ms=1000,
            batch_sequence=31,
            detail="Old warning that should age out of the realtime event window",
        ),
    )
    assert first_event_response.status_code == 202

    first_snapshot = client.get("/api/v1/realtime/dashboard", headers=headers)
    assert first_snapshot.status_code == 200
    assert first_snapshot.json()["focus"]["camera_id"] == stale_warning_camera_id

    with SessionLocal() as session:
        operator_user_id = session.scalar(select(User.id).where(User.email == "operator@citymot.io"))
        preference = session.scalar(
            select(RealtimeOperatorPreference).where(RealtimeOperatorPreference.user_id == operator_user_id)
        )
        assert preference is not None
        preference.last_focus_changed_at = datetime(2026, 3, 30, 8, 29, 0, tzinfo=UTC)
        session.add(preference)

        for offset in range(40):
            session.add(
                PlatformRuntimeEvent(
                    camera_id=None,
                    stream_session_id=None,
                    event_type=f"heartbeat-{offset}",
                    source_kind="platform",
                    severity="info",
                    title=f"Heartbeat {offset}",
                    detail="Background platform heartbeat",
                    focus_recommended=False,
                    focus_reason=None,
                    occurred_at=datetime(2026, 3, 30, 8, 30, 1, 100000, tzinfo=UTC) + timedelta(milliseconds=offset),
                )
            )
        session.commit()

    second_event_response = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=build_camera_ingest_payload(
            camera_id=fresh_warning_camera_id,
            camera_slug="demo-03",
            stream_session_id=fresh_warning_session_id,
            frame_timestamp_ms=2000,
            batch_sequence=41,
            detail="Fresh warning that should take focus after the old one ages out",
        ),
    )
    assert second_event_response.status_code == 202

    second_snapshot = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert second_snapshot.status_code == 200
    assert second_snapshot.json()["focus"]["camera_id"] == fresh_warning_camera_id


def test_realtime_dashboard_snapshot_keeps_current_camera_when_its_best_event_matches_incoming_priority(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    current_camera_id = camera_ids[1]
    competing_camera_id = camera_ids[2]
    current_session_id = lookup_active_stream_session_id(current_camera_id)
    competing_session_id = lookup_active_stream_session_id(competing_camera_id)

    insert_platform_runtime_event(
        camera_id=current_camera_id,
        stream_session_id=current_session_id,
        event_type="current-camera-critical",
        severity="critical",
        title="Current camera critical event",
        detail="Older critical event on the current camera",
        focus_reason="platform:current-critical",
        occurred_at=datetime(2026, 3, 30, 8, 30, 4, tzinfo=UTC),
    )

    first_snapshot = client.get("/api/v1/realtime/dashboard", headers=headers)
    assert first_snapshot.status_code == 200
    assert first_snapshot.json()["focus"]["camera_id"] == current_camera_id

    with SessionLocal() as session:
        operator_user_id = session.scalar(select(User.id).where(User.email == "operator@citymot.io"))
        preference = session.scalar(
            select(RealtimeOperatorPreference).where(RealtimeOperatorPreference.user_id == operator_user_id)
        )
        assert preference is not None
        preference.last_focus_changed_at = datetime(2026, 3, 30, 8, 29, 0, tzinfo=UTC)
        session.add(preference)
        session.commit()

    insert_platform_runtime_event(
        camera_id=current_camera_id,
        stream_session_id=current_session_id,
        event_type="current-camera-warning",
        severity="warning",
        title="Current camera warning",
        detail="Newer warning event on the current camera",
        focus_reason="platform:current-warning",
        occurred_at=datetime(2026, 3, 30, 8, 30, 6, tzinfo=UTC),
    )
    insert_platform_runtime_event(
        camera_id=competing_camera_id,
        stream_session_id=competing_session_id,
        event_type="competing-camera-critical",
        severity="critical",
        title="Competing camera critical event",
        detail="Critical event on another camera",
        focus_reason="platform:competing-critical",
        occurred_at=datetime(2026, 3, 30, 8, 30, 5, tzinfo=UTC),
    )

    second_snapshot = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert second_snapshot.status_code == 200
    assert second_snapshot.json()["focus"]["camera_id"] == current_camera_id


def test_realtime_dashboard_snapshot_includes_global_platform_runtime_events(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    insert_platform_runtime_event(
        camera_id=None,
        stream_session_id=None,
        event_type="system_warning",
        title="System warning",
        detail="Disk usage is high across the cluster",
        focus_recommended=False,
        focus_reason=None,
        occurred_at=datetime(2026, 3, 30, 8, 31, 0, tzinfo=UTC),
    )

    response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert response.status_code == 200
    body = response.json()
    global_platform_event = next(
        event
        for event in body["events"]
        if event["source_kind"] == "platform" and event["event_type"] == "system_warning"
    )
    assert global_platform_event["camera_id"] is None
    assert global_platform_event["title"] == "System warning"


def test_realtime_focus_patch_rejects_manual_modes_without_camera_id(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)

    response = client.patch(
        "/api/v1/realtime/focus",
        headers=headers,
        json={"mode": "manual_locked", "auto_follow_enabled": False},
    )

    assert response.status_code == 422
    assert "camera_id" in str(response.json())

    auto_follow_with_camera_response = client.patch(
        "/api/v1/realtime/focus",
        headers=headers,
        json={"mode": "auto_follow", "camera_id": 1, "auto_follow_enabled": True},
    )

    assert auto_follow_with_camera_response.status_code == 422
    assert "camera_id" in str(auto_follow_with_camera_response.json())


def test_realtime_focus_patch_persists_operator_preference(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    ingest_response = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=build_ingest_payload(camera_id, stream_session_id),
    )
    assert ingest_response.status_code == 202

    response = client.patch(
        "/api/v1/realtime/focus",
        headers=headers,
        json={"mode": "manual_with_auto_follow", "camera_id": camera_id, "auto_follow_enabled": True},
    )

    assert response.status_code == 200
    assert response.json()["mode"] == "manual_with_auto_follow"
    assert response.json()["camera_id"] == camera_id
    assert response.json()["locked_camera_id"] == camera_id
    assert response.json()["return_camera_id"] == camera_id
    assert response.json()["auto_follow_enabled"] is True

    with SessionLocal() as session:
        operator_user_id = session.scalar(select(User.id).where(User.email == "operator@citymot.io"))
        preference = session.scalar(
            select(RealtimeOperatorPreference).where(RealtimeOperatorPreference.user_id == operator_user_id)
        )

    assert preference is not None
    assert preference.focus_mode == "manual_with_auto_follow"
    assert preference.locked_camera_id == camera_id
    assert preference.last_manual_camera_id == camera_id
    assert preference.auto_follow_enabled is True


def test_realtime_auto_follow_patch_returns_state_consistent_with_followup_dashboard(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    manual_response = client.patch(
        "/api/v1/realtime/focus",
        headers=headers,
        json={"mode": "manual_locked", "camera_id": camera_id, "auto_follow_enabled": False},
    )
    assert manual_response.status_code == 200

    with SessionLocal() as session:
        operator_user_id = session.scalar(select(User.id).where(User.email == "operator@citymot.io"))
        manual_preference = session.scalar(
            select(RealtimeOperatorPreference).where(RealtimeOperatorPreference.user_id == operator_user_id)
        )

    assert manual_preference is not None
    last_manual_override_at = manual_preference.last_manual_override_at
    assert last_manual_override_at is not None

    auto_follow_response = client.patch(
        "/api/v1/realtime/focus",
        headers=headers,
        json={"mode": "auto_follow", "auto_follow_enabled": True},
    )

    assert auto_follow_response.status_code == 200
    auto_follow_body = auto_follow_response.json()

    dashboard_response = client.get("/api/v1/realtime/dashboard", headers=headers)
    assert dashboard_response.status_code == 200
    dashboard_body = dashboard_response.json()
    assert auto_follow_body["mode"] == dashboard_body["focus"]["mode"]
    assert auto_follow_body["camera_id"] == dashboard_body["focus"]["camera_id"]
    assert auto_follow_body["cooldown_active"] == dashboard_body["focus"]["cooldown_active"]

    with SessionLocal() as session:
        auto_follow_preference = session.scalar(
            select(RealtimeOperatorPreference).where(RealtimeOperatorPreference.user_id == operator_user_id)
        )

    assert auto_follow_preference is not None
    assert auto_follow_preference.last_manual_override_at == last_manual_override_at


def test_realtime_overlay_proxy_uses_phase_five_result_window(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    ingest_response = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=build_ingest_payload(camera_id, stream_session_id),
    )
    assert ingest_response.status_code == 202

    window_end = datetime(2026, 3, 30, 8, 30, tzinfo=UTC)
    window_start = window_end - timedelta(seconds=10)

    response = client.get(
        f"/api/v1/realtime/cameras/{camera_id}/overlay",
        headers=headers,
        params={"start": window_start.isoformat(), "end": window_end.isoformat()},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["camera_id"] == camera_id
    assert body["result_version_slug"] == "realtime"
    assert isinstance(body["frames"], list)
