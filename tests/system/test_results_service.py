from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select

from apps.api.db.models import (
    AnalysisResultVersion,
    Camera,
    EdgeNode,
    FrameResult,
    RecordingSegment,
    ResultIngestBatch,
    StreamSession,
    TrackObservation,
    TrackPoint,
)
from apps.api.db.session import SessionLocal, configure_session_local
from apps.api.results import service as results_service
from apps.api.results.schemas import (
    ResultFrameIngest,
    ResultIngestBatchCreate,
    ResultTrackIngest,
    ResultTrackPointIngest,
)
from apps.api.settings import get_settings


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


@pytest.fixture
def configured_db(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase5_results_service.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    command.upgrade(Config("alembic.ini"), "head")
    configure_session_local(database_url)
    return database_url


def seed_runtime_objects() -> tuple[int, int]:
    with SessionLocal() as session:
        edge_node = EdgeNode(slug="demo-node", name="Demo Node", node_type="simulated_edge")
        camera = Camera(
            slug="demo-01",
            name="Demo 01",
            edge_node=edge_node,
            source_type="simulated_edge",
            source_uri="demo-01.mp4",
        )
        stream_session = StreamSession(
            camera=camera,
            status="running",
            health_state="healthy",
            reconnect_backoff_seconds=5,
            normalized_source={
                "source_type": "simulated_edge",
                "resolved_uri": "videos/demo-01.mp4",
                "health_state": "healthy",
                "last_error": None,
            },
        )
        recording_segment = RecordingSegment(
            camera=camera,
            stream_session=stream_session,
            segment_index=0,
            start_timestamp=datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
            end_timestamp=datetime(2026, 3, 30, 8, 31, tzinfo=UTC),
            local_path="runtime/recordings/demo-01/segment-000000",
            container="jpeg_sequence",
            codec="jpeg",
            fps=25.0,
            frame_count=25,
            duration_seconds=1.0,
            status="finalized",
            integrity_flag="ok",
        )
        session.add_all([edge_node, camera, stream_session, recording_segment])
        session.commit()
        return camera.id, stream_session.id


def build_payload(camera_id: int, stream_session_id: int) -> ResultIngestBatchCreate:
    return ResultIngestBatchCreate(
        camera_id=camera_id,
        camera_slug="demo-01",
        stream_session_id=stream_session_id,
        dataset_slug="city-demo-16",
        dataset_started_at=datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
        result_source_type="realtime",
        channel_offset_ms=0,
        batch_sequence=1,
        frames=[
            ResultFrameIngest(
                frame_index=1,
                frame_timestamp_ms=40,
                detections=[{"bbox": [10, 20, 30, 40], "score": 0.90, "class_id": 0}],
                tracks=[ResultTrackIngest(track_id=7, bbox=[10, 20, 30, 40], score=0.88, class_id=0)],
                track_points=[ResultTrackPointIngest(track_id=7, anchor_x=20.0, anchor_y=40.0)],
                events=[],
            )
        ],
    )


def test_ingest_result_batch_persists_versioned_frames_tracks_and_points(configured_db: str) -> None:
    del configured_db
    camera_id, stream_session_id = seed_runtime_objects()

    with SessionLocal() as session:
        ack = results_service.ingest_result_batch(session, build_payload(camera_id, stream_session_id))

        assert ack.status == "accepted"
        assert ack.result_version_slug == "realtime"
        assert ack.duplicate_delivery_count == 0
        assert session.scalar(select(AnalysisResultVersion.slug)) == "realtime"

    with SessionLocal() as session:
        assert session.scalars(select(FrameResult)).all()
        assert len(session.scalars(select(TrackObservation)).all()) == 1
        assert len(session.scalars(select(TrackPoint)).all()) == 1


def test_duplicate_resend_increments_duplicate_delivery_counter(configured_db: str) -> None:
    del configured_db
    camera_id, stream_session_id = seed_runtime_objects()

    with SessionLocal() as session:
        first_ack = results_service.ingest_result_batch(session, build_payload(camera_id, stream_session_id))
        second_ack = results_service.ingest_result_batch(session, build_payload(camera_id, stream_session_id))

        assert first_ack.status == "accepted"
        assert second_ack.status == "duplicate_ignored"
        assert second_ack.duplicate_delivery_count == 1

    with SessionLocal() as session:
        batch = session.scalars(select(ResultIngestBatch)).one()
        assert batch.duplicate_delivery_count == 1
        assert len(session.scalars(select(FrameResult)).all()) == 1


def test_same_sequence_different_checksum_is_rejected_as_conflict(configured_db: str) -> None:
    del configured_db
    camera_id, stream_session_id = seed_runtime_objects()
    conflicting_payload = build_payload(camera_id, stream_session_id).model_copy(
        update={
            "frames": [
                ResultFrameIngest(
                    frame_index=1,
                    frame_timestamp_ms=40,
                    detections=[{"bbox": [99, 99, 120, 120], "score": 0.50, "class_id": 0}],
                    tracks=[],
                    track_points=[],
                    events=[],
                )
            ]
        }
    )

    with SessionLocal() as session:
        results_service.ingest_result_batch(session, build_payload(camera_id, stream_session_id))
        with pytest.raises(results_service.ResultIngestConflictError, match="conflicts with an existing checksum"):
            results_service.ingest_result_batch(session, conflicting_payload)


def test_partially_retried_frames_are_safe_noops_at_record_level(configured_db: str) -> None:
    del configured_db
    camera_id, stream_session_id = seed_runtime_objects()
    partial_retry = ResultIngestBatchCreate(
        camera_id=camera_id,
        camera_slug="demo-01",
        stream_session_id=stream_session_id,
        dataset_slug="city-demo-16",
        dataset_started_at=datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
        result_source_type="realtime",
        channel_offset_ms=0,
        batch_sequence=2,
        frames=[
            ResultFrameIngest(frame_index=1, frame_timestamp_ms=40, detections=[], tracks=[], track_points=[], events=[]),
            ResultFrameIngest(frame_index=2, frame_timestamp_ms=80, detections=[], tracks=[], track_points=[], events=[]),
        ],
    )

    with SessionLocal() as session:
        results_service.ingest_result_batch(session, build_payload(camera_id, stream_session_id))
        ack = results_service.ingest_result_batch(session, partial_retry)

        assert ack.status == "accepted"
        assert ack.duplicate_frame_count == 1

    with SessionLocal() as session:
        assert len(session.scalars(select(FrameResult)).all()) == 2


def test_out_of_order_frame_timestamps_are_rejected_as_conflict(configured_db: str) -> None:
    del configured_db
    camera_id, stream_session_id = seed_runtime_objects()
    payload = ResultIngestBatchCreate(
        camera_id=camera_id,
        camera_slug="demo-01",
        stream_session_id=stream_session_id,
        dataset_slug="city-demo-16",
        dataset_started_at=datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
        result_source_type="realtime",
        channel_offset_ms=0,
        batch_sequence=1,
        frames=[
            ResultFrameIngest(frame_index=1, frame_timestamp_ms=80, detections=[], tracks=[], track_points=[], events=[]),
            ResultFrameIngest(frame_index=2, frame_timestamp_ms=40, detections=[], tracks=[], track_points=[], events=[]),
        ],
    )

    with SessionLocal() as session:
        with pytest.raises(results_service.ResultIngestConflictError, match="out of order"):
            results_service.ingest_result_batch(session, payload)


def test_ingest_result_batch_rejects_camera_slug_mismatch(configured_db: str) -> None:
    del configured_db
    camera_id, stream_session_id = seed_runtime_objects()
    payload = build_payload(camera_id, stream_session_id).model_copy(update={"camera_slug": "wrong-camera"})

    with SessionLocal() as session:
        with pytest.raises(results_service.ResultIngestConflictError, match="Camera slug"):
            results_service.ingest_result_batch(session, payload)


def test_ingest_result_batch_rolls_back_on_track_point_failure(
    configured_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    del configured_db
    camera_id, stream_session_id = seed_runtime_objects()

    def explode(*args, **kwargs):
        del args, kwargs
        raise RuntimeError("track point persistence failed")

    monkeypatch.setattr(results_service, "_persist_track_points", explode)

    with SessionLocal() as session:
        with pytest.raises(RuntimeError, match="track point persistence failed"):
            results_service.ingest_result_batch(session, build_payload(camera_id, stream_session_id))

    with SessionLocal() as session:
        assert session.scalars(select(ResultIngestBatch)).all() == []
        assert session.scalars(select(FrameResult)).all() == []


def test_ingest_result_batch_generates_alignment_warnings_when_recording_segment_missing(configured_db: str) -> None:
    del configured_db
    camera_id, stream_session_id = seed_runtime_objects()
    payload = build_payload(camera_id, stream_session_id).model_copy(
        update={"dataset_started_at": datetime(2026, 3, 30, 9, 30, tzinfo=UTC)}
    )

    with SessionLocal() as session:
        ack = results_service.ingest_result_batch(session, payload)

        assert ack.alignment_warning_count == 1

    with SessionLocal() as session:
        frame = session.scalars(select(FrameResult)).one()
        assert frame.alignment_status == "unaligned"


@dataclass
class RuntimeSnapshot:
    dataset_slug: str | None = None
    replay_state: str = "idle"
    publisher_active: bool = False
    last_publish_error: str | None = None


def test_result_status_and_overlay_queries_include_version_last_ingest_and_duplicate_counters(
    configured_db: str,
) -> None:
    del configured_db
    camera_id, stream_session_id = seed_runtime_objects()

    with SessionLocal() as session:
        accepted = results_service.ingest_result_batch(session, build_payload(camera_id, stream_session_id))
        results_service.ingest_result_batch(session, build_payload(camera_id, stream_session_id))
        statuses = results_service.list_camera_result_statuses(
            session,
            [camera_id],
            {
                camera_id: RuntimeSnapshot(
                    dataset_slug="city-demo-16",
                    replay_state="running",
                    publisher_active=True,
                    last_publish_error="latest runtime warning",
                )
            },
            result_version_id=accepted.result_version_id,
        )
        overlay = results_service.query_camera_result_overlay(
            session,
            camera_id,
            start=datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
            end=datetime(2026, 3, 30, 8, 31, tzinfo=UTC),
            result_version_id=accepted.result_version_id,
        )

    assert statuses[0].result_version_slug == "realtime"
    assert statuses[0].last_successful_ingest_at is not None
    assert statuses[0].duplicate_delivery_count_total == 1
    assert statuses[0].alignment_warning_count_total == 0
    assert statuses[0].latest_error == "latest runtime warning"
    assert overlay.result_version_slug == "realtime"
    assert overlay.alignment_warning_count_total == 0
    assert overlay.frames[0].tracks[0].track_id == 7
