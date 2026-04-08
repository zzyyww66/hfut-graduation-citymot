from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import event, select
from sqlalchemy.exc import IntegrityError

from apps.api.analysis import demo_cache as analysis_demo_cache
from apps.api.analysis.binding_service import (
    resolve_stream_analysis_binding,
    sync_stream_session_analysis_binding,
    upsert_stream_analysis_binding,
)
from apps.api.db.models import (
    AnalysisJob,
    AnalysisJobRun,
    AnalysisResultVersion,
    Camera,
    EdgeNode,
    FrameResult,
    RecordingSegment,
    ResultIngestBatch,
    StreamSession,
    TrackObservation,
    TrackPoint,
    User,
)
from apps.api.db.session import SessionLocal, configure_session_local
from apps.api.analysis import worker as analysis_worker
from apps.api.realtime.service import query_realtime_overlay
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


def seed_runtime_objects_for_camera(
    *,
    slug: str,
    name: str,
) -> tuple[int, int]:
    with SessionLocal() as session:
        edge_node = session.scalar(select(EdgeNode).where(EdgeNode.slug == "demo-node"))
        if edge_node is None:
            edge_node = EdgeNode(slug="demo-node", name="Demo Node", node_type="simulated_edge")
            session.add(edge_node)
            session.flush()

        camera = Camera(
            slug=slug,
            name=name,
            edge_node=edge_node,
            source_type="simulated_edge",
            source_uri=f"{slug}.mp4",
        )
        stream_session = StreamSession(
            camera=camera,
            status="running",
            health_state="healthy",
            reconnect_backoff_seconds=5,
            normalized_source={
                "source_type": "simulated_edge",
                "resolved_uri": f"videos/{slug}.mp4",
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
            local_path=f"runtime/recordings/{slug}/segment-000000",
            container="jpeg_sequence",
            codec="jpeg",
            fps=25.0,
            frame_count=25,
            duration_seconds=1.0,
            status="finalized",
            integrity_flag="ok",
        )
        session.add_all([camera, stream_session, recording_segment])
        session.commit()
        return camera.id, stream_session.id


def build_payload(
    camera_id: int,
    stream_session_id: int,
    *,
    result_source_type: str = "realtime",
    result_version_slug: str = "realtime",
    rebind_live_realtime_overlay: bool = True,
    batch_sequence: int = 1,
    dataset_started_at: datetime | None = None,
    frames: list[ResultFrameIngest] | None = None,
) -> ResultIngestBatchCreate:
    return ResultIngestBatchCreate(
        camera_id=camera_id,
        camera_slug="demo-01",
        stream_session_id=stream_session_id,
        dataset_slug="phase8-demo14-boxmot-baseline",
        dataset_started_at=dataset_started_at or datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
        result_source_type=result_source_type,
        result_version_slug=result_version_slug,
        rebind_live_realtime_overlay=rebind_live_realtime_overlay,
        channel_offset_ms=0,
        batch_sequence=batch_sequence,
        frames=frames
        or [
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
        assert ack.result_version_id is not None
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
        dataset_slug="phase8-demo14-boxmot-baseline",
        dataset_started_at=datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
        result_source_type="realtime",
        result_version_slug="realtime",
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
        dataset_slug="phase8-demo14-boxmot-baseline",
        dataset_started_at=datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
        result_source_type="realtime",
        result_version_slug="realtime",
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


def test_list_camera_latest_frame_summaries_batches_frame_and_track_queries(
    configured_db: str,
) -> None:
    del configured_db
    seeded_targets = [
        ("demo-01", "Demo 01"),
        ("demo-02", "Demo 02"),
        ("demo-03", "Demo 03"),
    ]
    camera_targets = [
        seed_runtime_objects_for_camera(slug=slug, name=name)
        for slug, name in seeded_targets
    ]

    result_version_ids_by_camera: dict[int, int] = {}
    for index, ((slug, _name), (camera_id, stream_session_id)) in enumerate(zip(seeded_targets, camera_targets, strict=True), start=1):
        with SessionLocal() as session:
            ack = results_service.ingest_result_batch(
                session,
                build_payload(
                    camera_id,
                    stream_session_id,
                ).model_copy(
                    update={
                        "camera_slug": slug,
                        "result_version_slug": f"realtime-{slug}",
                        "batch_sequence": index,
                    }
                ),
            )
            assert ack.result_version_id is not None
            result_version_ids_by_camera[camera_id] = int(ack.result_version_id)

    observed_query_count = 0

    def before_cursor_execute(
        _conn: object,
        _cursor: object,
        statement: str,
        _parameters: object,
        _context: object,
        _executemany: bool,
    ) -> None:
        nonlocal observed_query_count
        normalized = " ".join(statement.lower().split())
        if " from frame_results " in f" {normalized} " or " from track_observations " in f" {normalized} ":
            observed_query_count += 1

    camera_ids = [camera_id for camera_id, _stream_session_id in camera_targets]
    with SessionLocal() as session:
        bind = session.get_bind()
        assert bind is not None
        event.listen(bind, "before_cursor_execute", before_cursor_execute)
        try:
            summaries = results_service.list_camera_latest_frame_summaries(
                session,
                camera_ids,
                result_version_ids_by_camera=result_version_ids_by_camera,
            )
        finally:
            event.remove(bind, "before_cursor_execute", before_cursor_execute)

    assert set(summaries) == set(camera_ids)
    assert all(summary["latest_detection_count"] == 1 for summary in summaries.values())
    assert all(summary["latest_track_count"] == 1 for summary in summaries.values())
    assert observed_query_count <= 2


def test_list_camera_result_statuses_batches_batch_frame_and_version_queries(
    configured_db: str,
) -> None:
    del configured_db
    seeded_targets = [
        ("demo-01", "Demo 01"),
        ("demo-02", "Demo 02"),
        ("demo-03", "Demo 03"),
    ]
    camera_targets = [
        seed_runtime_objects_for_camera(slug=slug, name=name)
        for slug, name in seeded_targets
    ]
    camera_ids_by_slug = {
        slug: camera_id
        for (slug, _name), (camera_id, _stream_session_id) in zip(seeded_targets, camera_targets, strict=True)
    }

    result_version_ids_by_camera: dict[int, int] = {}
    runtime_snapshots: dict[int, RuntimeSnapshot] = {}
    for index, ((slug, _name), (camera_id, stream_session_id)) in enumerate(
        zip(seeded_targets, camera_targets, strict=True),
        start=1,
    ):
        payload = build_payload(
            camera_id,
            stream_session_id,
        ).model_copy(
            update={
                "camera_slug": slug,
                "dataset_slug": f"persisted-{slug}",
                "result_version_slug": f"realtime-{slug}",
                "batch_sequence": index,
            }
        )
        with SessionLocal() as session:
            ack = results_service.ingest_result_batch(session, payload)
            assert ack.result_version_id is not None
            result_version_ids_by_camera[camera_id] = int(ack.result_version_id)
            if index == 1:
                duplicate_ack = results_service.ingest_result_batch(session, payload)
                assert duplicate_ack.status == "duplicate_ignored"
        runtime_snapshots[camera_id] = RuntimeSnapshot(
            dataset_slug=f"runtime-{slug}",
            replay_state="running",
            publisher_active=True,
        )

    observed_query_count = 0

    def before_cursor_execute(
        _conn: object,
        _cursor: object,
        statement: str,
        _parameters: object,
        _context: object,
        _executemany: bool,
    ) -> None:
        nonlocal observed_query_count
        normalized = " ".join(statement.lower().split())
        tracked_tables = (
            " result_ingest_batches ",
            " frame_results ",
            " analysis_result_versions ",
        )
        if any(table_name in f" {normalized} " for table_name in tracked_tables):
            observed_query_count += 1

    camera_ids = [camera_id for camera_id, _stream_session_id in camera_targets]
    with SessionLocal() as session:
        bind = session.get_bind()
        assert bind is not None
        event.listen(bind, "before_cursor_execute", before_cursor_execute)
        try:
            statuses = results_service.list_camera_result_statuses(
                session,
                camera_ids,
                runtime_snapshots,
                result_version_ids_by_camera=result_version_ids_by_camera,
            )
        finally:
            event.remove(bind, "before_cursor_execute", before_cursor_execute)

    statuses_by_camera = {status.camera_id: status for status in statuses}
    assert set(statuses_by_camera) == set(camera_ids)
    for slug, _name in seeded_targets:
        camera_id = camera_ids_by_slug[slug]
        status = statuses_by_camera[camera_id]
        assert status.dataset_slug == f"runtime-{slug}"
        assert status.result_version_id == result_version_ids_by_camera[camera_id]
        assert status.result_version_slug == f"realtime-{slug}"
        assert status.last_successful_ingest_at is not None
        assert status.latest_frame_timestamp is not None
        assert status.latest_alignment_warning_count == 0
        assert status.alignment_warning_count_total == 0

    assert statuses_by_camera[camera_ids[0]].duplicate_delivery_count_total == 1
    assert all(statuses_by_camera[camera_id].duplicate_delivery_count_total == 0 for camera_id in camera_ids[1:])
    assert observed_query_count <= 5


def test_new_frames_earlier_than_persisted_timeline_are_rejected_as_conflict(configured_db: str) -> None:
    del configured_db
    camera_id, stream_session_id = seed_runtime_objects()

    with SessionLocal() as session:
        results_service.ingest_result_batch(
            session,
            build_payload(
                camera_id,
                stream_session_id,
                batch_sequence=1,
                frames=[
                    ResultFrameIngest(
                        frame_index=10,
                        frame_timestamp_ms=1000,
                        detections=[],
                        tracks=[],
                        track_points=[],
                        events=[],
                    )
                ],
            ),
        )

        with pytest.raises(results_service.ResultIngestConflictError, match="persisted result timeline"):
            results_service.ingest_result_batch(
                session,
                build_payload(
                    camera_id,
                    stream_session_id,
                    batch_sequence=2,
                    frames=[
                        ResultFrameIngest(
                            frame_index=1,
                            frame_timestamp_ms=40,
                            detections=[],
                            tracks=[],
                            track_points=[],
                            events=[],
                        )
                    ],
                ),
            )

    with SessionLocal() as session:
        frames = session.scalars(
            select(FrameResult)
            .where(FrameResult.camera_id == camera_id)
            .order_by(FrameResult.source_frame_index.asc())
        ).all()
        assert [frame.source_frame_index for frame in frames] == [10]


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
    original_persist_track_points = results_service._persist_track_points

    def explode(*args, **kwargs):
        del args, kwargs
        raise RuntimeError("track point persistence failed")

    monkeypatch.setattr(results_service, "_persist_track_points", explode)

    with SessionLocal() as session:
        with pytest.raises(RuntimeError, match="track point persistence failed"):
            results_service.ingest_result_batch(session, build_payload(camera_id, stream_session_id))

    with SessionLocal() as session:
        batches = session.scalars(select(ResultIngestBatch)).all()
        assert len(batches) == 1
        assert batches[0].status == "failed"
        assert batches[0].failed_delivery_count == 1
        assert batches[0].last_error_detail == "track point persistence failed"
        assert session.scalars(select(FrameResult)).all() == []

    monkeypatch.setattr(results_service, "_persist_track_points", original_persist_track_points)

    with SessionLocal() as session:
        ack = results_service.ingest_result_batch(session, build_payload(camera_id, stream_session_id))

    assert ack.status == "accepted"

    with SessionLocal() as session:
        batches = session.scalars(select(ResultIngestBatch)).all()
        assert len(batches) == 1
        assert batches[0].status == "accepted"
        assert batches[0].failed_delivery_count == 1
        assert batches[0].last_error_detail is None
        assert session.scalars(select(FrameResult)).all()


def test_result_status_keeps_last_successful_ingest_after_failed_retry(
    configured_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    del configured_db
    camera_id, stream_session_id = seed_runtime_objects()

    with SessionLocal() as session:
        accepted = results_service.ingest_result_batch(session, build_payload(camera_id, stream_session_id))

    def explode(*args, **kwargs):
        del args, kwargs
        raise RuntimeError("track point persistence failed")

    monkeypatch.setattr(results_service, "_persist_track_points", explode)

    with SessionLocal() as session:
        with pytest.raises(RuntimeError, match="track point persistence failed"):
            results_service.ingest_result_batch(
                session,
                build_payload(
                    camera_id,
                    stream_session_id,
                    batch_sequence=2,
                    frames=[
                        ResultFrameIngest(
                            frame_index=2,
                            frame_timestamp_ms=80,
                            detections=[],
                            tracks=[],
                            track_points=[ResultTrackPointIngest(track_id=7, anchor_x=0.1, anchor_y=0.2)],
                            events=[],
                        )
                    ],
                ),
            )

    with SessionLocal() as session:
        statuses = results_service.list_camera_result_statuses(session, [camera_id], {})

    assert statuses[0].latest_batch_sequence == 2
    assert statuses[0].last_successful_ingest_at == accepted.last_received_at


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
    alignment_warning_count: int = 0


@dataclass(frozen=True)
class SeededProcessingJob:
    camera_id: int
    camera_slug: str
    stream_session_id: int
    job_id: int
    target_result_version_id: int
    target_result_version_slug: str
    lease: analysis_worker.AnalysisJobLease


def seed_processing_job(*, camera_slug: str, session_suffix: str) -> SeededProcessingJob:
    with SessionLocal() as session:
        edge_node = EdgeNode(
            slug=f"{camera_slug}-node",
            name=f"{camera_slug} node",
            node_type="single_machine",
        )
        camera = Camera(
            slug=camera_slug,
            name=camera_slug,
            edge_node=edge_node,
            source_type="file",
            source_uri=f"{camera_slug}.mp4",
        )
        target_version = AnalysisResultVersion(
            slug=f"realtime-{camera_slug}-session-{session_suffix}",
            source_type="realtime",
            display_name=f"Realtime {camera_slug} Session {session_suffix}",
            is_active=False,
        )
        session.add_all([edge_node, camera, target_version])
        session.flush()

        job = AnalysisJob(
            requested_by_user_id=None,
            job_type="auto_startup",
            status="queued",
            primary_camera_id=camera.id,
            requested_camera_ids=[camera.id],
            requested_anchor_at=datetime.now(UTC),
            window_start=datetime.now(UTC),
            window_end=datetime.now(UTC) + timedelta(seconds=1),
            base_result_version_id=None,
            target_result_version_id=target_version.id,
            progress_percent=0,
            requested_note="auto_startup:pending",
        )
        session.add(job)
        session.flush()

        stream_session = StreamSession(
            camera_id=camera.id,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=1,
            normalized_source={"resolved_uri": f"{camera_slug}.mp4"},
            analysis_state="starting_analysis",
            analysis_origin="auto_startup",
            active_result_version_id=target_version.id,
            active_analysis_job_id=job.id,
            analysis_failure_stage="bootstrap",
            analysis_failure_reason="stale bootstrap error",
        )
        session.add(stream_session)
        session.flush()
        job.requested_note = f"auto_startup:{stream_session.id}"
        session.commit()
        camera_id = camera.id
        resolved_camera_slug = camera.slug
        stream_session_id = stream_session.id
        job_id = job.id
        target_result_version_id = target_version.id
        target_result_version_slug = target_version.slug

    with SessionLocal() as session:
        lease = analysis_worker._claim_next_analysis_job(session, worker_id="worker-a")
        assert lease is not None
        assert lease.job_id == job_id
        return SeededProcessingJob(
            camera_id=camera_id,
            camera_slug=resolved_camera_slug,
            stream_session_id=stream_session_id,
            job_id=job_id,
            target_result_version_id=target_result_version_id,
            target_result_version_slug=target_result_version_slug,
            lease=lease,
        )


def seed_processing_job_for_existing_camera(
    *,
    camera_id: int,
    camera_slug: str,
    session_suffix: str,
) -> SeededProcessingJob:
    with SessionLocal() as session:
        target_version = AnalysisResultVersion(
            slug=f"realtime-{camera_slug}-session-{session_suffix}",
            source_type="realtime",
            display_name=f"Realtime {camera_slug} Session {session_suffix}",
            is_active=False,
        )
        session.add(target_version)
        session.flush()

        job = AnalysisJob(
            requested_by_user_id=None,
            job_type="auto_startup",
            status="queued",
            primary_camera_id=camera_id,
            requested_camera_ids=[camera_id],
            requested_anchor_at=datetime.now(UTC),
            window_start=datetime.now(UTC),
            window_end=datetime.now(UTC) + timedelta(seconds=1),
            base_result_version_id=None,
            target_result_version_id=target_version.id,
            progress_percent=0,
            requested_note="auto_startup:pending",
        )
        session.add(job)
        session.flush()

        stream_session = StreamSession(
            camera_id=camera_id,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=1,
            normalized_source={"resolved_uri": f"{camera_slug}.mp4"},
            analysis_state="starting_analysis",
            analysis_origin="auto_startup",
            active_result_version_id=target_version.id,
            active_analysis_job_id=job.id,
            analysis_failure_stage="bootstrap",
            analysis_failure_reason="stale bootstrap error",
        )
        session.add(stream_session)
        session.flush()
        job.requested_note = f"auto_startup:{stream_session.id}"
        session.commit()

        job_id = job.id
        stream_session_id = stream_session.id
        target_result_version_id = target_version.id
        target_result_version_slug = target_version.slug

    with SessionLocal() as session:
        lease = analysis_worker._claim_next_analysis_job(session, worker_id="worker-a")
        assert lease is not None
        assert lease.job_id == job_id
        return SeededProcessingJob(
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            job_id=job_id,
            target_result_version_id=target_result_version_id,
            target_result_version_slug=target_result_version_slug,
            lease=lease,
        )


def mark_processing_job_succeeded(seeded_job: SeededProcessingJob) -> None:
    with SessionLocal() as session:
        job = session.get(AnalysisJob, seeded_job.job_id)
        assert job is not None
        job.status = "succeeded"
        job.progress_percent = 100
        session.commit()


def ingest_processing_job_result_coverage(
    seeded_job: SeededProcessingJob,
    *,
    rebind_live_realtime_overlay: bool = True,
    dataset_started_at: datetime | None = None,
) -> None:
    with SessionLocal() as session:
        results_service.ingest_result_batch(
            session,
            ResultIngestBatchCreate(
                camera_id=seeded_job.camera_id,
                camera_slug=seeded_job.camera_slug,
                stream_session_id=seeded_job.stream_session_id,
                dataset_slug=f"{seeded_job.camera_slug}-auto-startup",
                dataset_started_at=dataset_started_at or datetime(2026, 4, 4, 8, 0, tzinfo=UTC),
                result_source_type="realtime",
                result_version_slug=seeded_job.target_result_version_slug,
                rebind_live_realtime_overlay=rebind_live_realtime_overlay,
                channel_offset_ms=0,
                batch_sequence=1,
                frames=[
                    ResultFrameIngest(
                        frame_index=1,
                        frame_timestamp_ms=0,
                        detections=[{"bbox": [10, 20, 30, 40], "score": 0.96, "class_id": 0}],
                        tracks=[
                            ResultTrackIngest(
                                track_id=seeded_job.stream_session_id,
                                bbox=[10, 20, 30, 40],
                                score=0.93,
                                class_id=0,
                            )
                        ],
                        track_points=[
                            ResultTrackPointIngest(
                                track_id=seeded_job.stream_session_id,
                                anchor_x=20.0,
                                anchor_y=40.0,
                            )
                        ],
                        events=[],
                    )
                ],
            ),
        )


def test_auto_startup_ingest_does_not_rebind_starting_analysis_when_live_rebind_disabled(
    configured_db: str,
) -> None:
    del configured_db
    seeded_job = seed_processing_job(camera_slug="worker-auto-startup-no-rebind-cam", session_suffix="41")

    ingest_processing_job_result_coverage(
        seeded_job,
        rebind_live_realtime_overlay=False,
    )

    with SessionLocal() as session:
        stream_session = session.get(StreamSession, seeded_job.stream_session_id)
        assert stream_session is not None
        assert stream_session.analysis_state == "starting_analysis"
        assert stream_session.analysis_origin == "auto_startup"
        assert stream_session.active_analysis_job_id == seeded_job.job_id
        assert stream_session.active_result_version_id == seeded_job.target_result_version_id
        assert stream_session.analysis_failure_stage == "bootstrap"
        assert stream_session.analysis_failure_reason == "stale bootstrap error"


def test_auto_startup_failed_terminal_after_partial_ingest_stays_on_auto_startup_binding_when_live_rebind_disabled(
    configured_db: str,
) -> None:
    del configured_db
    seeded_job = seed_processing_job(camera_slug="worker-auto-startup-terminal-cam", session_suffix="42")

    ingest_processing_job_result_coverage(
        seeded_job,
        rebind_live_realtime_overlay=False,
    )

    assert (
        analysis_worker._mark_job_terminal(
            lease=seeded_job.lease,
            status="failed",
            failure_reason="history media provider unavailable",
            failure_stage="runner_preparation",
            activate_target_version=False,
        )
        is True
    )

    with SessionLocal() as session:
        stream_session = session.get(StreamSession, seeded_job.stream_session_id)
        assert stream_session is not None
        assert stream_session.analysis_state == "video_only_degraded"
        assert stream_session.analysis_origin == "auto_startup"
        assert stream_session.active_analysis_job_id is None
        assert stream_session.active_result_version_id == seeded_job.target_result_version_id
        assert stream_session.analysis_failure_stage == "runner_preparation"
        assert stream_session.analysis_failure_reason == "history media provider unavailable"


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
                    dataset_slug="phase8-demo14-boxmot-baseline",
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
        coverage = results_service.query_camera_result_coverage(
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
    assert coverage.result_version_slug == "realtime"
    assert coverage.frame_count == 1
    assert coverage.aligned_frame_count == 1
    assert coverage.unaligned_frame_count == 0
    assert coverage.first_frame_timestamp == datetime(2026, 3, 30, 8, 30, 0, 40000, tzinfo=UTC)
    assert coverage.last_frame_timestamp == datetime(2026, 3, 30, 8, 30, 0, 40000, tzinfo=UTC)


def test_result_status_does_not_double_count_runtime_alignment_warning_snapshot(configured_db: str) -> None:
    del configured_db
    camera_id, stream_session_id = seed_runtime_objects()
    warning_payload = build_payload(camera_id, stream_session_id).model_copy(
        update={"dataset_started_at": datetime(2026, 3, 30, 9, 30, tzinfo=UTC)}
    )

    with SessionLocal() as session:
        acknowledged = results_service.ingest_result_batch(session, warning_payload)
        statuses = results_service.list_camera_result_statuses(
            session,
            [camera_id],
            {
                camera_id: RuntimeSnapshot(
                    dataset_slug="phase8-demo14-boxmot-baseline",
                    replay_state="running",
                    publisher_active=True,
                    alignment_warning_count=acknowledged.alignment_warning_count,
                )
            },
        )

    assert acknowledged.alignment_warning_count == 1
    assert statuses[0].alignment_warning_count_total == 1


def test_conflicting_duplicate_resend_increments_conflict_diagnostics(configured_db: str) -> None:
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
        acknowledged = results_service.ingest_result_batch(session, build_payload(camera_id, stream_session_id))
        with pytest.raises(results_service.ResultIngestConflictError, match="conflicts with an existing checksum"):
            results_service.ingest_result_batch(session, conflicting_payload)

    with SessionLocal() as session:
        batch = session.scalars(select(ResultIngestBatch)).one()
        assert batch.status == "accepted"
        assert batch.conflict_count == 1
        assert "conflicts with an existing checksum" in (batch.last_error_detail or "")
        assert batch.last_received_at.replace(tzinfo=UTC) == acknowledged.last_received_at


def test_ingest_result_batch_supports_distinct_version_slugs_with_same_source_type(configured_db: str) -> None:
    del configured_db
    camera_id, stream_session_id = seed_runtime_objects()

    with SessionLocal() as session:
        v1_ack = results_service.ingest_result_batch(
            session,
            build_payload(
                camera_id,
                stream_session_id,
                result_source_type="offline_reanalysis",
                result_version_slug="offline-reanalysis-v1",
            ),
        )
        v2_ack = results_service.ingest_result_batch(
            session,
            build_payload(
                camera_id,
                stream_session_id,
                result_source_type="offline_reanalysis",
                result_version_slug="offline-reanalysis-v2",
                frames=[
                    ResultFrameIngest(
                        frame_index=1,
                        frame_timestamp_ms=40,
                        detections=[],
                        tracks=[ResultTrackIngest(track_id=99, bbox=[1, 2, 3, 4], score=0.5, class_id=0)],
                        track_points=[],
                        events=[],
                    )
                ],
            ),
        )

    assert v1_ack.result_version_slug == "offline-reanalysis-v1"
    assert v2_ack.result_version_slug == "offline-reanalysis-v2"
    assert v1_ack.result_version_id != v2_ack.result_version_id

    with SessionLocal() as session:
        versions = session.scalars(select(AnalysisResultVersion).order_by(AnalysisResultVersion.slug.asc())).all()

    offline_versions = [version for version in versions if version.slug.startswith("offline-reanalysis-")]

    assert [version.slug for version in offline_versions] == ["offline-reanalysis-v1", "offline-reanalysis-v2"]
    assert all(version.source_type == "offline_reanalysis" for version in offline_versions)


def test_default_status_and_overlay_queries_stay_pinned_to_realtime_version(configured_db: str) -> None:
    del configured_db
    camera_id, stream_session_id = seed_runtime_objects()

    with SessionLocal() as session:
        results_service.ingest_result_batch(
            session,
            build_payload(
                camera_id,
                stream_session_id,
                result_source_type="offline_reanalysis",
                result_version_slug="offline-reanalysis-v1",
            ),
        )
        results_service.ingest_result_batch(
            session,
            build_payload(
                camera_id,
                stream_session_id,
                result_source_type="offline_reanalysis",
                result_version_slug="offline-reanalysis-v1",
            ),
        )
        new_ack = results_service.ingest_result_batch(
            session,
            build_payload(
                camera_id,
                stream_session_id,
                result_source_type="offline_reanalysis",
                result_version_slug="offline-reanalysis-v2",
                batch_sequence=2,
                dataset_started_at=datetime(2026, 3, 30, 8, 30, 10, tzinfo=UTC),
                frames=[
                    ResultFrameIngest(
                        frame_index=11,
                        frame_timestamp_ms=40,
                        detections=[],
                        tracks=[ResultTrackIngest(track_id=88, bbox=[11, 12, 13, 14], score=0.7, class_id=0)],
                        track_points=[],
                        events=[],
                    )
                ],
            ),
        )
        statuses = results_service.list_camera_result_statuses(session, [camera_id], {})
        overlay = results_service.query_camera_result_overlay(
            session,
            camera_id,
            start=datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
            end=datetime(2026, 3, 30, 8, 31, tzinfo=UTC),
        )
        explicit_offline_statuses = results_service.list_camera_result_statuses(
            session,
            [camera_id],
            {},
            result_version_id=new_ack.result_version_id,
        )
        explicit_offline_overlay = results_service.query_camera_result_overlay(
            session,
            camera_id,
            start=datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
            end=datetime(2026, 3, 30, 8, 31, tzinfo=UTC),
            result_version_id=new_ack.result_version_id,
        )

    assert statuses[0].result_version_slug == "realtime"
    assert statuses[0].latest_batch_sequence is None
    assert statuses[0].duplicate_delivery_count_total == 0
    assert overlay.result_version_slug == "realtime"
    assert overlay.frames == []
    assert explicit_offline_statuses[0].result_version_slug == "offline-reanalysis-v2"
    assert explicit_offline_statuses[0].latest_batch_sequence == 2
    assert explicit_offline_overlay.result_version_slug == "offline-reanalysis-v2"
    assert len(explicit_offline_overlay.frames) == 1
    assert explicit_offline_overlay.frames[0].tracks[0].track_id == 88


def test_query_realtime_overlay_uses_active_stream_session_result_version(configured_db: str) -> None:
    del configured_db

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="overlay-node", name="Overlay Node", node_type="single_machine")
        camera = Camera(
            slug="overlay-cam-01",
            name="Overlay Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri="video.mp4",
        )
        canonical_version = session.scalar(
            select(AnalysisResultVersion).where(AnalysisResultVersion.slug == "realtime")
        )
        assert canonical_version is not None
        active_version = AnalysisResultVersion(
            slug="realtime-overlay-cam-01-session-1",
            source_type="realtime",
            display_name="Realtime Overlay Camera 01 Session 1",
            is_active=True,
        )
        session.add_all([edge_node, camera, active_version])
        session.flush()

        stream_session = StreamSession(
            camera_id=camera.id,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=1,
            normalized_source={"resolved_uri": "video.mp4"},
            analysis_state="ready_with_overlay",
            analysis_origin="auto_startup",
            active_result_version_id=active_version.id,
            active_analysis_job_id=None,
        )
        session.add(stream_session)
        session.flush()

        frame_timestamp = datetime(2026, 3, 30, 8, 30, tzinfo=UTC)
        results_service.ingest_result_batch(
            session,
            ResultIngestBatchCreate(
                camera_id=camera.id,
                camera_slug=camera.slug,
                stream_session_id=stream_session.id,
                dataset_slug="phase8-demo14-boxmot-baseline",
                dataset_started_at=frame_timestamp,
                result_source_type="realtime",
                result_version_slug=active_version.slug,
                channel_offset_ms=0,
                batch_sequence=1,
                frames=[
                    ResultFrameIngest(
                        frame_index=1,
                        frame_timestamp_ms=0,
                        detections=[],
                        tracks=[ResultTrackIngest(track_id=77, bbox=[11, 21, 31, 41], score=0.93, class_id=0)],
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
                dataset_slug="phase8-demo14-boxmot-baseline",
                dataset_started_at=frame_timestamp,
                result_source_type="realtime",
                result_version_slug=canonical_version.slug,
                channel_offset_ms=0,
                batch_sequence=1,
                frames=[
                    ResultFrameIngest(
                        frame_index=1,
                        frame_timestamp_ms=0,
                        detections=[],
                        tracks=[ResultTrackIngest(track_id=7, bbox=[10, 20, 30, 40], score=0.88, class_id=0)],
                        track_points=[],
                        events=[],
                    )
                ],
            ),
        )

        overlay = query_realtime_overlay(
            session,
            camera_id=camera.id,
            start=frame_timestamp - timedelta(seconds=1),
            end=frame_timestamp + timedelta(seconds=1),
        )

    assert overlay.result_version_id == active_version.id
    assert overlay.result_version_slug == active_version.slug
    assert len(overlay.frames) == 1
    assert overlay.frames[0].tracks[0].track_id == 77


def test_query_camera_result_overlay_defaults_to_canonical_realtime_even_when_binding_points_elsewhere(
    configured_db: str,
) -> None:
    del configured_db
    camera_id, stream_session_id = seed_runtime_objects()

    with SessionLocal() as session:
        stream_session = session.get(StreamSession, stream_session_id)
        canonical_version = session.scalar(
            select(AnalysisResultVersion).where(AnalysisResultVersion.slug == "realtime")
        )
        alternate_version = AnalysisResultVersion(
            slug="realtime-overlay-alt",
            source_type="realtime",
            display_name="Realtime Overlay Alt",
            is_active=True,
        )
        assert stream_session is not None
        assert canonical_version is not None
        session.add(alternate_version)
        session.flush()

        results_service.ingest_result_batch(
            session,
            build_payload(
                camera_id,
                stream_session_id,
                frames=[
                    ResultFrameIngest(
                        frame_index=1,
                        frame_timestamp_ms=40,
                        detections=[],
                        tracks=[ResultTrackIngest(track_id=7, bbox=[10, 20, 30, 40], score=0.88, class_id=0)],
                        track_points=[],
                        events=[],
                    )
                ],
            ),
        )
        results_service.ingest_result_batch(
            session,
            build_payload(
                camera_id,
                stream_session_id,
                result_version_slug=alternate_version.slug,
                frames=[
                    ResultFrameIngest(
                        frame_index=1,
                        frame_timestamp_ms=40,
                        detections=[],
                        tracks=[ResultTrackIngest(track_id=77, bbox=[11, 21, 31, 41], score=0.93, class_id=0)],
                        track_points=[],
                        events=[],
                    )
                ],
            ),
        )
        upsert_stream_analysis_binding(
            session,
            stream_session_id=stream_session_id,
            active_result_version_id=alternate_version.id,
            active_analysis_job_id=None,
            binding_source="auto_startup",
            binding_status="ready_with_overlay",
            failure_stage=None,
            failure_reason=None,
        )
        session.flush()

        overlay = results_service.query_camera_result_overlay(
            session,
            camera_id,
            start=datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
            end=datetime(2026, 3, 30, 8, 31, tzinfo=UTC),
        )

    assert overlay.result_version_id == canonical_version.id
    assert overlay.result_version_slug == canonical_version.slug
    assert len(overlay.frames) == 1
    assert overlay.frames[0].tracks[0].track_id == 7


def test_realtime_ingest_keeps_failed_auto_startup_binding_when_live_results_arrive(
    configured_db: str,
) -> None:
    del configured_db

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="recover-node", name="Recover Node", node_type="single_machine")
        camera = Camera(
            slug="recover-cam-01",
            name="Recover Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri="video.mp4",
        )
        canonical_version = session.scalar(
            select(AnalysisResultVersion).where(AnalysisResultVersion.slug == "realtime")
        )
        assert canonical_version is not None
        failed_auto_startup_version = AnalysisResultVersion(
            slug="realtime-recover-cam-01-session-1",
            source_type="realtime",
            display_name="Realtime Recover Camera 01 Session 1",
            is_active=True,
        )
        session.add_all([edge_node, camera, failed_auto_startup_version])
        session.flush()

        stream_session = StreamSession(
            camera_id=camera.id,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=1,
            normalized_source={"resolved_uri": "video.mp4"},
            analysis_state="video_only_degraded",
            analysis_origin="auto_startup",
            active_result_version_id=failed_auto_startup_version.id,
            active_analysis_job_id=None,
            analysis_failure_stage="runner_preparation",
            analysis_failure_reason="History media provider did not resolve a stream session",
        )
        session.add(stream_session)
        session.flush()

        frame_timestamp = datetime(2026, 3, 30, 8, 30, tzinfo=UTC)
        results_service.ingest_result_batch(
            session,
            ResultIngestBatchCreate(
                camera_id=camera.id,
                camera_slug=camera.slug,
                stream_session_id=stream_session.id,
                dataset_slug="city-demo-recover",
                dataset_started_at=frame_timestamp,
                result_source_type="realtime",
                result_version_slug=canonical_version.slug,
                channel_offset_ms=0,
                batch_sequence=1,
                frames=[
                    ResultFrameIngest(
                        frame_index=1,
                        frame_timestamp_ms=0,
                        detections=[],
                        tracks=[ResultTrackIngest(track_id=88, bbox=[11, 21, 31, 41], score=0.93, class_id=0)],
                        track_points=[],
                        events=[],
                    )
                ],
            ),
        )
        session.expire_all()
        refreshed_session = session.get(StreamSession, stream_session.id)
        assert refreshed_session is not None

        overlay = query_realtime_overlay(
            session,
            camera_id=camera.id,
            start=frame_timestamp - timedelta(seconds=1),
            end=frame_timestamp + timedelta(seconds=1),
        )

    assert refreshed_session.analysis_state == "video_only_degraded"
    assert refreshed_session.analysis_origin == "auto_startup"
    assert refreshed_session.active_result_version_id == failed_auto_startup_version.id
    assert refreshed_session.analysis_failure_stage == "runner_preparation"
    assert (
        refreshed_session.analysis_failure_reason
        == "History media provider did not resolve a stream session"
    )
    assert overlay.result_version_id == failed_auto_startup_version.id
    assert overlay.result_version_slug == failed_auto_startup_version.slug
    assert len(overlay.frames) == 0


def test_realtime_ingest_keeps_existing_binding_owner_and_failure_state_even_when_live_rebind_is_requested(
    configured_db: str,
) -> None:
    del configured_db

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="binding-owner-node", name="Binding Owner Node", node_type="single_machine")
        camera = Camera(
            slug="binding-owner-cam-01",
            name="Binding Owner Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri="video.mp4",
        )
        canonical_version = session.scalar(
            select(AnalysisResultVersion).where(AnalysisResultVersion.slug == "realtime")
        )
        assert canonical_version is not None
        canonical_version_id = canonical_version.id
        session.add_all([edge_node, camera])
        session.flush()

        stream_session = StreamSession(
            camera_id=camera.id,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=1,
            normalized_source={"resolved_uri": "video.mp4"},
        )
        session.add(stream_session)
        session.flush()

        sync_stream_session_analysis_binding(
            session,
            stream_session=stream_session,
            active_result_version_id=canonical_version.id,
            active_analysis_job_id=None,
            binding_source="auto_startup",
            binding_status="video_only_degraded",
            failure_stage="runner_preparation",
            failure_reason="history media provider unavailable",
        )
        session.flush()

        frame_timestamp = datetime(2026, 3, 30, 8, 30, tzinfo=UTC)
        results_service.ingest_result_batch(
            session,
            ResultIngestBatchCreate(
                camera_id=camera.id,
                camera_slug=camera.slug,
                stream_session_id=stream_session.id,
                dataset_slug="city-demo-binding-owner",
                dataset_started_at=frame_timestamp,
                result_source_type="realtime",
                result_version_slug=canonical_version.slug,
                rebind_live_realtime_overlay=True,
                channel_offset_ms=0,
                batch_sequence=1,
                frames=[
                    ResultFrameIngest(
                        frame_index=1,
                        frame_timestamp_ms=0,
                        detections=[],
                        tracks=[ResultTrackIngest(track_id=101, bbox=[11, 21, 31, 41], score=0.93, class_id=0)],
                        track_points=[],
                        events=[],
                    )
                ],
            ),
        )
        session.expire_all()
        refreshed_session = session.get(StreamSession, stream_session.id)
        assert refreshed_session is not None
        refreshed_binding = resolve_stream_analysis_binding(session, stream_session=refreshed_session)

    assert refreshed_session.analysis_state == "video_only_degraded"
    assert refreshed_session.analysis_origin == "auto_startup"
    assert refreshed_session.active_result_version_id == canonical_version_id
    assert refreshed_session.analysis_failure_stage == "runner_preparation"
    assert refreshed_session.analysis_failure_reason == "history media provider unavailable"
    assert refreshed_binding.sourced_from_binding is True
    assert refreshed_binding.analysis_state == "video_only_degraded"
    assert refreshed_binding.analysis_origin == "auto_startup"
    assert refreshed_binding.active_result_version_id == canonical_version_id
    assert refreshed_binding.analysis_failure_stage == "runner_preparation"
    assert refreshed_binding.analysis_failure_reason == "history media provider unavailable"


def test_realtime_ingest_keeps_failed_auto_startup_binding_with_partial_coverage_when_live_results_arrive(
    configured_db: str,
) -> None:
    del configured_db

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="recover-partial-node", name="Recover Partial Node", node_type="single_machine")
        camera = Camera(
            slug="recover-partial-cam-01",
            name="Recover Partial Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri="video.mp4",
        )
        canonical_version = session.scalar(
            select(AnalysisResultVersion).where(AnalysisResultVersion.slug == "realtime")
        )
        assert canonical_version is not None
        failed_auto_startup_version = AnalysisResultVersion(
            slug="realtime-recover-partial-cam-01-session-1",
            source_type="realtime",
            display_name="Realtime Recover Partial Camera 01 Session 1",
            is_active=True,
        )
        session.add_all([edge_node, camera, failed_auto_startup_version])
        session.flush()

        stream_session = StreamSession(
            camera_id=camera.id,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=1,
            normalized_source={"resolved_uri": "video.mp4"},
        )
        session.add(stream_session)
        session.flush()

        sync_stream_session_analysis_binding(
            session,
            stream_session=stream_session,
            active_result_version_id=failed_auto_startup_version.id,
            active_analysis_job_id=None,
            binding_source="auto_startup",
            binding_status="video_only_degraded",
            failure_stage="runner_preparation",
            failure_reason="history media provider unavailable",
        )
        session.flush()

        frame_timestamp = datetime(2026, 3, 30, 8, 30, tzinfo=UTC)
        results_service.ingest_result_batch(
            session,
            ResultIngestBatchCreate(
                camera_id=camera.id,
                camera_slug=camera.slug,
                stream_session_id=stream_session.id,
                dataset_slug="city-demo-recover-partial-auto-startup",
                dataset_started_at=frame_timestamp,
                result_source_type="realtime",
                result_version_slug=failed_auto_startup_version.slug,
                rebind_live_realtime_overlay=False,
                channel_offset_ms=0,
                batch_sequence=1,
                frames=[
                    ResultFrameIngest(
                        frame_index=1,
                        frame_timestamp_ms=0,
                        detections=[],
                        tracks=[ResultTrackIngest(track_id=44, bbox=[9, 19, 29, 39], score=0.91, class_id=0)],
                        track_points=[],
                        events=[],
                    )
                ],
            ),
        )
        session.expire_all()
        preserved_session = session.get(StreamSession, stream_session.id)
        assert preserved_session is not None
        preserved_binding = resolve_stream_analysis_binding(session, stream_session=preserved_session)
        assert preserved_binding.analysis_origin == "auto_startup"
        assert preserved_binding.analysis_state == "video_only_degraded"
        assert preserved_binding.active_result_version_id == failed_auto_startup_version.id

        results_service.ingest_result_batch(
            session,
            ResultIngestBatchCreate(
                camera_id=camera.id,
                camera_slug=camera.slug,
                stream_session_id=stream_session.id,
                dataset_slug="city-demo-recover-partial-live",
                dataset_started_at=frame_timestamp,
                result_source_type="realtime",
                result_version_slug=canonical_version.slug,
                channel_offset_ms=0,
                batch_sequence=2,
                frames=[
                    ResultFrameIngest(
                        frame_index=1,
                        frame_timestamp_ms=0,
                        detections=[],
                        tracks=[ResultTrackIngest(track_id=99, bbox=[11, 21, 31, 41], score=0.93, class_id=0)],
                        track_points=[],
                        events=[],
                    )
                ],
            ),
        )
        session.expire_all()
        refreshed_session = session.get(StreamSession, stream_session.id)
        assert refreshed_session is not None
        refreshed_binding = resolve_stream_analysis_binding(session, stream_session=refreshed_session)

        overlay = query_realtime_overlay(
            session,
            camera_id=camera.id,
            start=frame_timestamp - timedelta(seconds=1),
            end=frame_timestamp + timedelta(seconds=1),
        )

    assert refreshed_session.analysis_state == "video_only_degraded"
    assert refreshed_session.analysis_origin == "auto_startup"
    assert refreshed_session.active_result_version_id == failed_auto_startup_version.id
    assert refreshed_binding.sourced_from_binding is True
    assert refreshed_binding.analysis_state == "video_only_degraded"
    assert refreshed_binding.analysis_origin == "auto_startup"
    assert refreshed_binding.active_result_version_id == failed_auto_startup_version.id
    assert refreshed_binding.analysis_failure_stage == "runner_preparation"
    assert refreshed_binding.analysis_failure_reason == "history media provider unavailable"
    assert overlay.result_version_id == failed_auto_startup_version.id
    assert overlay.result_version_slug == failed_auto_startup_version.slug
    assert len(overlay.frames) == 1
    assert overlay.frames[0].tracks[0].track_id == 44


def test_realtime_ingest_keeps_ready_but_empty_auto_startup_binding_when_live_results_arrive(
    configured_db: str,
) -> None:
    del configured_db

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="recover-empty-node", name="Recover Empty Node", node_type="single_machine")
        camera = Camera(
            slug="recover-empty-cam-01",
            name="Recover Empty Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri="video.mp4",
        )
        canonical_version = session.scalar(
            select(AnalysisResultVersion).where(AnalysisResultVersion.slug == "realtime")
        )
        empty_auto_startup_version = AnalysisResultVersion(
            slug="realtime-recover-empty-cam-01-session-1",
            source_type="realtime",
            display_name="Realtime Recover Empty Camera 01 Session 1",
            is_active=True,
        )
        session.add_all([edge_node, camera, empty_auto_startup_version])
        session.flush()

        stream_session = StreamSession(
            camera_id=camera.id,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=1,
            normalized_source={"resolved_uri": "video.mp4"},
        )
        session.add(stream_session)
        session.flush()
        assert canonical_version is not None

        sync_stream_session_analysis_binding(
            session,
            stream_session=stream_session,
            active_result_version_id=empty_auto_startup_version.id,
            active_analysis_job_id=None,
            binding_source="auto_startup",
            binding_status="ready_with_overlay",
            failure_stage=None,
            failure_reason=None,
        )
        session.flush()

        frame_timestamp = datetime(2026, 3, 30, 8, 30, tzinfo=UTC)
        results_service.ingest_result_batch(
            session,
            ResultIngestBatchCreate(
                camera_id=camera.id,
                camera_slug=camera.slug,
                stream_session_id=stream_session.id,
                dataset_slug="city-demo-recover-empty",
                dataset_started_at=frame_timestamp,
                result_source_type="realtime",
                result_version_slug=canonical_version.slug,
                channel_offset_ms=0,
                batch_sequence=1,
                frames=[
                    ResultFrameIngest(
                        frame_index=1,
                        frame_timestamp_ms=0,
                        detections=[],
                        tracks=[ResultTrackIngest(track_id=99, bbox=[11, 21, 31, 41], score=0.93, class_id=0)],
                        track_points=[],
                        events=[],
                    )
                ],
            ),
        )
        session.expire_all()
        refreshed_session = session.get(StreamSession, stream_session.id)
        assert refreshed_session is not None
        refreshed_binding = resolve_stream_analysis_binding(session, stream_session=refreshed_session)

        overlay = query_realtime_overlay(
            session,
            camera_id=camera.id,
            start=frame_timestamp - timedelta(seconds=1),
            end=frame_timestamp + timedelta(seconds=1),
        )

    assert refreshed_session.analysis_state == "ready_with_overlay"
    assert refreshed_session.analysis_origin == "auto_startup"
    assert refreshed_session.active_result_version_id == empty_auto_startup_version.id
    assert refreshed_binding.sourced_from_binding is True
    assert refreshed_binding.analysis_state == "ready_with_overlay"
    assert refreshed_binding.analysis_origin == "auto_startup"
    assert refreshed_binding.active_result_version_id == empty_auto_startup_version.id
    assert refreshed_binding.analysis_failure_stage is None
    assert refreshed_binding.analysis_failure_reason is None
    assert overlay.result_version_id == empty_auto_startup_version.id
    assert overlay.result_version_slug == empty_auto_startup_version.slug
    assert len(overlay.frames) == 0


def test_query_realtime_overlay_translates_wall_clock_window_for_live_replay(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del configured_db
    camera_id, stream_session_id = seed_runtime_objects()
    dataset_started_at = datetime(2026, 3, 30, 8, 30, tzinfo=UTC)
    wall_clock_started_at = datetime(2026, 4, 5, 3, 9, tzinfo=UTC)

    class FakeRuntimeManager:
        def translate_wall_clock_to_recording_timestamp(
            self,
            camera_id: int,
            at: datetime,
        ) -> datetime:
            assert camera_id == seeded_camera_id
            return dataset_started_at + (at - wall_clock_started_at)

    seeded_camera_id = camera_id
    monkeypatch.setattr(
        "apps.api.realtime.service.get_ingestion_runtime_manager",
        lambda: FakeRuntimeManager(),
    )

    with SessionLocal() as session:
        realtime_version = session.scalar(
            select(AnalysisResultVersion).where(AnalysisResultVersion.slug == "realtime")
        )
        stream_session = session.get(StreamSession, stream_session_id)
        assert realtime_version is not None
        assert stream_session is not None

        stream_session.analysis_state = "ready_with_overlay"
        stream_session.analysis_origin = "realtime"
        stream_session.active_result_version_id = realtime_version.id
        session.add(stream_session)

        results_service.ingest_result_batch(
            session,
            build_payload(
                camera_id,
                stream_session_id,
                dataset_started_at=dataset_started_at,
                frames=[
                    ResultFrameIngest(
                        frame_index=1,
                        frame_timestamp_ms=5000,
                        detections=[],
                        tracks=[ResultTrackIngest(track_id=17, bbox=[1, 2, 3, 4], score=0.8, class_id=0)],
                        track_points=[],
                        events=[],
                    )
                ],
            ),
        )

        overlay = query_realtime_overlay(
            session,
            camera_id=camera_id,
            start=wall_clock_started_at + timedelta(seconds=4),
            end=wall_clock_started_at + timedelta(seconds=6),
        )

    assert overlay.result_version_id == realtime_version.id
    assert overlay.result_version_slug == realtime_version.slug
    assert len(overlay.frames) == 1
    assert overlay.frames[0].tracks[0].track_id == 17


def test_query_realtime_overlay_clamps_ahead_of_replay_to_latest_available_window(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del configured_db
    camera_id, stream_session_id = seed_runtime_objects()
    dataset_started_at = datetime(2026, 3, 30, 8, 30, tzinfo=UTC)
    wall_clock_started_at = datetime(2026, 4, 5, 3, 9, tzinfo=UTC)

    class FakeRuntimeManager:
        def translate_wall_clock_to_recording_timestamp(
            self,
            camera_id: int,
            at: datetime,
        ) -> datetime:
            assert camera_id == seeded_camera_id
            return dataset_started_at + (at - wall_clock_started_at)

    seeded_camera_id = camera_id
    monkeypatch.setattr(
        "apps.api.realtime.service.get_ingestion_runtime_manager",
        lambda: FakeRuntimeManager(),
    )

    with SessionLocal() as session:
        realtime_version = session.scalar(
            select(AnalysisResultVersion).where(AnalysisResultVersion.slug == "realtime")
        )
        stream_session = session.get(StreamSession, stream_session_id)
        assert realtime_version is not None
        assert stream_session is not None

        stream_session.analysis_state = "ready_with_overlay"
        stream_session.analysis_origin = "realtime"
        stream_session.active_result_version_id = realtime_version.id
        session.add(stream_session)

        results_service.ingest_result_batch(
            session,
            build_payload(
                camera_id,
                stream_session_id,
                dataset_started_at=dataset_started_at,
                frames=[
                    ResultFrameIngest(
                        frame_index=1,
                        frame_timestamp_ms=5000,
                        detections=[],
                        tracks=[ResultTrackIngest(track_id=27, bbox=[1, 2, 3, 4], score=0.8, class_id=0)],
                        track_points=[],
                        events=[],
                    )
                ],
            ),
        )

        overlay = query_realtime_overlay(
            session,
            camera_id=camera_id,
            start=wall_clock_started_at + timedelta(seconds=20),
            end=wall_clock_started_at + timedelta(seconds=30),
        )

    assert overlay.result_version_id == realtime_version.id
    assert overlay.result_version_slug == realtime_version.slug
    assert len(overlay.frames) == 1
    assert overlay.frames[0].tracks[0].track_id == 27


def test_auto_startup_failure_does_not_clobber_live_realtime_overlay_binding(
    configured_db: str,
) -> None:
    del configured_db
    seeded_job = seed_processing_job(camera_slug="worker-live-realtime-cam", session_suffix="31")

    with SessionLocal() as session:
        realtime_version = session.scalar(
            select(AnalysisResultVersion).where(AnalysisResultVersion.slug == "realtime")
        )
        assert realtime_version is not None

        stream_session = session.get(StreamSession, seeded_job.stream_session_id)
        assert stream_session is not None
        sync_stream_session_analysis_binding(
            session,
            stream_session=stream_session,
            active_result_version_id=realtime_version.id,
            active_analysis_job_id=None,
            binding_source="realtime",
            binding_status="ready_with_overlay",
            failure_stage=None,
            failure_reason=None,
        )
        session.flush()
        results_service.ingest_result_batch(
            session,
            ResultIngestBatchCreate(
                camera_id=seeded_job.camera_id,
                camera_slug=seeded_job.camera_slug,
                stream_session_id=seeded_job.stream_session_id,
                dataset_slug="worker-live-realtime",
                dataset_started_at=datetime(2026, 4, 5, 3, 9, tzinfo=UTC),
                result_source_type="realtime",
                result_version_slug=realtime_version.slug,
                channel_offset_ms=0,
                batch_sequence=1,
                frames=[
                    ResultFrameIngest(
                        frame_index=1,
                        frame_timestamp_ms=0,
                        detections=[],
                        tracks=[ResultTrackIngest(track_id=55, bbox=[10, 20, 30, 40], score=0.95, class_id=0)],
                        track_points=[],
                        events=[],
                    )
                ],
            ),
        )
        session.commit()
        session.expire_all()
        rebound_session = session.get(StreamSession, seeded_job.stream_session_id)
        assert rebound_session is not None
        assert rebound_session.analysis_state == "ready_with_overlay"
        assert rebound_session.analysis_origin == "realtime"
        assert rebound_session.active_result_version_id == realtime_version.id

    assert (
        analysis_worker._mark_job_terminal(
            lease=seeded_job.lease,
            status="failed",
            failure_reason="history media provider unavailable",
            failure_stage="runner_preparation",
            activate_target_version=False,
        )
        is True
    )

    with SessionLocal() as session:
        stream_session = session.get(StreamSession, seeded_job.stream_session_id)
        assert stream_session is not None
        assert stream_session.analysis_state == "ready_with_overlay"
        assert stream_session.analysis_origin == "realtime"
        assert stream_session.active_analysis_job_id is None
        assert stream_session.analysis_failure_stage is None
        assert stream_session.analysis_failure_reason is None
        assert stream_session.active_result_version_id == realtime_version.id


def test_auto_startup_worker_terminal_updates_session_and_publishes_refresh(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del configured_db
    published_camera_ids: list[int] = []
    monkeypatch.setattr(
        analysis_worker,
        "publish_realtime_dashboard_refreshes",
        lambda camera_id: published_camera_ids.append(camera_id),
        raising=False,
    )
    success_job = seed_processing_job(
        camera_slug="worker-success-cam",
        session_suffix="1",
    )
    failed_job = seed_processing_job(
        camera_slug="worker-failed-cam",
        session_suffix="2",
    )

    assert (
        analysis_worker._mark_job_terminal(
            lease=success_job.lease,
            status="succeeded",
            activate_target_version=True,
        )
        is True
    )
    assert (
        analysis_worker._mark_job_terminal(
            lease=failed_job.lease,
            status="failed",
            failure_reason="tracker runtime failed",
            failure_stage="tracker_execution",
            activate_target_version=False,
        )
        is True
    )

    with SessionLocal() as session:
        success_session = session.get(StreamSession, success_job.stream_session_id)
        failed_session = session.get(StreamSession, failed_job.stream_session_id)
        assert success_session is not None
        assert failed_session is not None

        assert success_session.analysis_state == "ready_with_overlay"
        assert success_session.analysis_origin == "auto_startup"
        assert success_session.active_analysis_job_id is None
        assert success_session.analysis_failure_stage is None
        assert success_session.analysis_failure_reason is None

        assert failed_session.analysis_state == "video_only_degraded"
        assert failed_session.analysis_origin == "auto_startup"
        assert failed_session.active_analysis_job_id is None
        assert failed_session.analysis_failure_stage == "tracker_execution"
        assert failed_session.analysis_failure_reason == "tracker runtime failed"
        assert failed_session.active_result_version_id is not None

    assert published_camera_ids == [success_job.camera_id, failed_job.camera_id]


def test_auto_startup_success_materializes_canonical_demo_cache(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_ENABLED", "true")
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_CAMERA_IDS", '["demo-01"]')
    monkeypatch.setenv("CITYMOT_RESULTS_ROOT", str(tmp_path / "runtime/demo/results"))
    get_settings.cache_clear()

    published_camera_ids: list[int] = []
    monkeypatch.setattr(
        analysis_worker,
        "publish_realtime_dashboard_refreshes",
        lambda camera_id: published_camera_ids.append(camera_id),
        raising=False,
    )

    seeded_job = seed_processing_job(camera_slug="demo-01", session_suffix="11")
    ingest_processing_job_result_coverage(seeded_job)

    assert (
        analysis_worker._mark_job_terminal(
            lease=seeded_job.lease,
            status="succeeded",
            activate_target_version=True,
        )
        is True
    )

    with SessionLocal() as session:
        stream_session = session.get(StreamSession, seeded_job.stream_session_id)
        target_version = session.get(AnalysisResultVersion, seeded_job.target_result_version_id)
        canonical_version = session.scalar(
            select(AnalysisResultVersion).where(
                AnalysisResultVersion.slug == analysis_demo_cache.canonical_demo_cache_slug(seeded_job.camera_slug)
            )
        )
        old_version = session.scalar(
            select(AnalysisResultVersion).where(
                AnalysisResultVersion.slug == seeded_job.target_result_version_slug
            )
        )
        package = analysis_demo_cache.validate_demo_cache_package(
            session,
            camera_id=seeded_job.camera_id,
            camera_slug=seeded_job.camera_slug,
        )
        explicit_package = analysis_demo_cache.validate_demo_cache_package(
            session,
            camera_id=seeded_job.camera_id,
            camera_slug=seeded_job.camera_slug,
            result_version_id=seeded_job.target_result_version_id,
        )

        assert stream_session is not None
        assert target_version is not None
        assert canonical_version is not None
        assert package is not None
        assert explicit_package is not None
        assert old_version is None

        assert stream_session.analysis_state == "ready_with_overlay"
        assert stream_session.analysis_origin == "auto_startup"
        assert stream_session.active_analysis_job_id is None
        assert stream_session.active_result_version_id == seeded_job.target_result_version_id
        assert target_version.slug == analysis_demo_cache.canonical_demo_cache_slug(seeded_job.camera_slug)
        assert target_version.display_name == "demo-01 Demo Cache"
        assert canonical_version.id == seeded_job.target_result_version_id
        assert package.package_root.exists()
        assert package.result_path.exists()

        manifest_payload = json.loads(package.manifest_path.read_text(encoding="utf-8"))
        assert manifest_payload["source_metadata"]["materialized_from_result_version_slug"] == (
            analysis_demo_cache.canonical_demo_cache_slug(seeded_job.camera_slug)
        )

    assert published_camera_ids == [seeded_job.camera_id]


def test_auto_startup_demo_cache_export_fails_keeps_session_ready_and_skips_canonical_publication(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_ENABLED", "true")
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_CAMERA_IDS", '["demo-01"]')
    monkeypatch.setenv("CITYMOT_RESULTS_ROOT", str(tmp_path / "runtime/demo/results"))
    get_settings.cache_clear()

    published_camera_ids: list[int] = []
    monkeypatch.setattr(
        analysis_worker,
        "publish_realtime_dashboard_refreshes",
        lambda camera_id: published_camera_ids.append(camera_id),
        raising=False,
    )

    seeded_job = seed_processing_job(camera_slug="demo-01", session_suffix="12")
    ingest_processing_job_result_coverage(seeded_job)

    real_validate_demo_cache_package = analysis_demo_cache.validate_demo_cache_package
    explicit_validation_attempts = 0

    def fail_published_validation(db, *, camera_id: int, camera_slug: str, result_version_id: int | None = None):
        nonlocal explicit_validation_attempts
        package = real_validate_demo_cache_package(
            db,
            camera_id=camera_id,
            camera_slug=camera_slug,
            result_version_id=result_version_id,
        )
        if result_version_id == seeded_job.target_result_version_id and package is not None:
            explicit_validation_attempts += 1
            if explicit_validation_attempts == 2:
                raise RuntimeError("published demo cache validation failed")
        return package

    monkeypatch.setattr(
        analysis_demo_cache,
        "validate_demo_cache_package",
        fail_published_validation,
    )

    assert (
        analysis_worker._mark_job_terminal(
            lease=seeded_job.lease,
            status="succeeded",
            activate_target_version=True,
        )
        is True
    )

    with SessionLocal() as session:
        stream_session = session.get(StreamSession, seeded_job.stream_session_id)
        canonical_version = session.scalar(
            select(AnalysisResultVersion).where(
                AnalysisResultVersion.slug == analysis_demo_cache.canonical_demo_cache_slug(seeded_job.camera_slug)
            )
        )
        target_version = session.get(AnalysisResultVersion, seeded_job.target_result_version_id)
        explicit_package = real_validate_demo_cache_package(
            session,
            camera_id=seeded_job.camera_id,
            camera_slug=seeded_job.camera_slug,
            result_version_id=seeded_job.target_result_version_id,
        )

        assert stream_session is not None
        assert target_version is not None
        assert explicit_package is not None
        assert stream_session.analysis_state == "ready_with_overlay"
        assert stream_session.analysis_origin == "auto_startup"
        assert stream_session.active_analysis_job_id is None
        assert stream_session.active_result_version_id == seeded_job.target_result_version_id
        assert target_version.slug == seeded_job.target_result_version_slug
        assert canonical_version is None
        manifest_payload = json.loads(explicit_package.manifest_path.read_text(encoding="utf-8"))
        assert manifest_payload["source_metadata"]["materialized_from_result_version_slug"] == (
            seeded_job.target_result_version_slug
        )

    assert explicit_validation_attempts == 2
    assert published_camera_ids == [seeded_job.camera_id]


def test_publish_auto_startup_demo_cache_skips_when_different_canonical_already_exists(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_ENABLED", "true")
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_CAMERA_IDS", '["demo-01"]')
    monkeypatch.setenv("CITYMOT_RESULTS_ROOT", str(tmp_path / "runtime/demo/results"))
    get_settings.cache_clear()

    first_job = seed_processing_job(camera_slug="demo-01", session_suffix="21")
    ingest_processing_job_result_coverage(first_job)
    mark_processing_job_succeeded(first_job)

    with SessionLocal() as session:
        assert analysis_demo_cache.publish_auto_startup_demo_cache(session, job_id=first_job.job_id) is True
        canonical_package = analysis_demo_cache.validate_demo_cache_package(
            session,
            camera_id=first_job.camera_id,
            camera_slug=first_job.camera_slug,
        )
        assert canonical_package is not None
        published_manifest_text = canonical_package.manifest_path.read_text(encoding="utf-8")
        published_result_text = canonical_package.result_path.read_text(encoding="utf-8")

    second_job = seed_processing_job_for_existing_camera(
        camera_id=first_job.camera_id,
        camera_slug=first_job.camera_slug,
        session_suffix="22",
    )
    ingest_processing_job_result_coverage(second_job)
    mark_processing_job_succeeded(second_job)

    with SessionLocal() as session:
        assert analysis_demo_cache.publish_auto_startup_demo_cache(session, job_id=second_job.job_id) is False

        canonical_version = session.scalar(
            select(AnalysisResultVersion).where(
                AnalysisResultVersion.slug == analysis_demo_cache.canonical_demo_cache_slug(first_job.camera_slug)
            )
        )
        losing_version = session.get(AnalysisResultVersion, second_job.target_result_version_id)
        canonical_package = analysis_demo_cache.validate_demo_cache_package(
            session,
            camera_id=first_job.camera_id,
            camera_slug=first_job.camera_slug,
        )

        assert canonical_version is not None
        assert canonical_version.id == first_job.target_result_version_id
        assert losing_version is not None
        assert losing_version.slug == second_job.target_result_version_slug
        assert canonical_package is not None
        assert canonical_package.manifest_path.read_text(encoding="utf-8") == published_manifest_text
        assert canonical_package.result_path.read_text(encoding="utf-8") == published_result_text


def test_publish_auto_startup_demo_cache_serializes_same_camera_concurrent_publication(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_ENABLED", "true")
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_CAMERA_IDS", '["demo-01"]')
    monkeypatch.setenv("CITYMOT_RESULTS_ROOT", str(tmp_path / "runtime/demo/results"))
    get_settings.cache_clear()

    first_job = seed_processing_job(camera_slug="demo-01", session_suffix="31")
    ingest_processing_job_result_coverage(first_job)
    mark_processing_job_succeeded(first_job)

    second_job = seed_processing_job_for_existing_camera(
        camera_id=first_job.camera_id,
        camera_slug=first_job.camera_slug,
        session_suffix="32",
    )
    ingest_processing_job_result_coverage(second_job)
    mark_processing_job_succeeded(second_job)

    real_materialize_demo_cache_package = analysis_demo_cache.materialize_demo_cache_package
    first_materialization_started = threading.Event()
    release_first_materialization = threading.Event()

    def gate_first_materialization(db, *, camera_id: int, result_version_id: int) -> Path:
        if result_version_id == first_job.target_result_version_id and not first_materialization_started.is_set():
            first_materialization_started.set()
            assert release_first_materialization.wait(timeout=5)
        return real_materialize_demo_cache_package(
            db,
            camera_id=camera_id,
            result_version_id=result_version_id,
        )

    monkeypatch.setattr(
        analysis_demo_cache,
        "materialize_demo_cache_package",
        gate_first_materialization,
    )

    publish_results: dict[str, bool] = {}
    publish_errors: list[BaseException] = []

    def publish_in_thread(label: str, job_id: int) -> None:
        try:
            with SessionLocal() as session:
                publish_results[label] = analysis_demo_cache.publish_auto_startup_demo_cache(session, job_id=job_id)
        except BaseException as error:  # pragma: no cover - assertion surfaced below
            publish_errors.append(error)

    first_thread = threading.Thread(target=publish_in_thread, args=("first", first_job.job_id))
    second_thread = threading.Thread(target=publish_in_thread, args=("second", second_job.job_id))

    first_thread.start()
    assert first_materialization_started.wait(timeout=5)
    second_thread.start()
    release_first_materialization.set()
    first_thread.join(timeout=5)
    second_thread.join(timeout=5)

    assert not first_thread.is_alive()
    assert not second_thread.is_alive()
    assert not publish_errors
    assert publish_results == {"first": True, "second": False}

    with SessionLocal() as session:
        canonical_version = session.scalar(
            select(AnalysisResultVersion).where(
                AnalysisResultVersion.slug == analysis_demo_cache.canonical_demo_cache_slug(first_job.camera_slug)
            )
        )
        losing_version = session.get(AnalysisResultVersion, second_job.target_result_version_id)
        canonical_package = analysis_demo_cache.validate_demo_cache_package(
            session,
            camera_id=first_job.camera_id,
            camera_slug=first_job.camera_slug,
        )

        assert canonical_version is not None
        assert canonical_version.id == first_job.target_result_version_id
        assert losing_version is not None
        assert losing_version.slug == second_job.target_result_version_slug
        assert canonical_package is not None

        result_frame = ResultFrameIngest.model_validate_json(canonical_package.result_path.read_text(encoding="utf-8").strip())
        assert result_frame.tracks[0].track_id == first_job.stream_session_id


def test_list_analysis_result_versions_returns_version_truthfulness_states(configured_db: str) -> None:
    del configured_db
    camera_id, stream_session_id = seed_runtime_objects()

    with SessionLocal() as session:
        realtime = results_service.ingest_result_batch(session, build_payload(camera_id, stream_session_id))
        operator = User(
            email="operator@citymot.io",
            display_name="Monitoring Operator",
            password_hash="phase8-results-service",
        )
        session.add(operator)
        session.flush()
        offline = results_service.ingest_result_batch(
            session,
            build_payload(
                camera_id,
                stream_session_id,
                result_source_type="offline_reanalysis",
                result_version_slug="offline-phase8-v1",
                batch_sequence=2,
            ),
        )
        failed_inactive = results_service.ingest_result_batch(
            session,
            build_payload(
                camera_id,
                stream_session_id,
                result_source_type="offline_reanalysis",
                result_version_slug="offline-phase8-failed-inactive",
                batch_sequence=4,
            ),
        )
        degraded_job = AnalysisJob(
            requested_by_user_id=operator.id,
            job_type="offline_reanalysis",
            status="failed",
            primary_camera_id=camera_id,
            requested_camera_ids=[camera_id],
            requested_anchor_at=datetime(2026, 3, 30, 8, 30, 12, tzinfo=UTC),
            window_start=datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
            window_end=datetime(2026, 3, 30, 8, 30, 30, tzinfo=UTC),
            base_result_version_id=None,
            target_result_version_id=realtime.result_version_id,
            progress_percent=70,
            failure_reason="partial ingest failure",
            failure_stage="result_ingest",
        )
        failed_inactive_job = AnalysisJob(
            requested_by_user_id=operator.id,
            job_type="offline_reanalysis",
            status="failed",
            primary_camera_id=camera_id,
            requested_camera_ids=[camera_id],
            requested_anchor_at=datetime(2026, 3, 30, 8, 30, 12, tzinfo=UTC),
            window_start=datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
            window_end=datetime(2026, 3, 30, 8, 30, 30, tzinfo=UTC),
            base_result_version_id=None,
            target_result_version_id=failed_inactive.result_version_id,
            progress_percent=35,
            failure_reason="job failed without activating version",
            failure_stage="tracker_execution",
        )
        session.add(degraded_job)
        session.add(failed_inactive_job)
        session.flush()
        failed_empty_version = AnalysisResultVersion(
            slug="offline-phase8-failed-empty",
            source_type="offline_reanalysis",
            display_name="Offline Phase8 Failed Empty",
            is_active=False,
        )
        session.add(failed_empty_version)
        session.flush()
        session.add(
            AnalysisJob(
                requested_by_user_id=operator.id,
                job_type="offline_reanalysis",
                status="failed",
                primary_camera_id=camera_id,
                requested_camera_ids=[camera_id],
                requested_anchor_at=datetime(2026, 3, 30, 8, 30, 12, tzinfo=UTC),
                window_start=datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
                window_end=datetime(2026, 3, 30, 8, 30, 30, tzinfo=UTC),
                base_result_version_id=None,
                target_result_version_id=failed_empty_version.id,
                progress_percent=10,
                failure_reason="no frames were persisted",
                failure_stage="result_ingest",
            )
        )
        inactive_version = session.get(AnalysisResultVersion, failed_inactive.result_version_id)
        assert inactive_version is not None
        inactive_version.is_active = False
        session.commit()

        versions = results_service.list_analysis_result_versions(
            session,
            camera_id=camera_id,
            window_start=datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
            window_end=datetime(2026, 3, 30, 8, 30, 30, tzinfo=UTC),
        )
        selected_inactive = results_service.list_analysis_result_versions(
            session,
            camera_id=camera_id,
            window_start=datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
            window_end=datetime(2026, 3, 30, 8, 30, 30, tzinfo=UTC),
            include_selected_version_id=failed_inactive.result_version_id,
        )
        selected_failed_empty = results_service.list_analysis_result_versions(
            session,
            camera_id=camera_id,
            window_start=datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
            window_end=datetime(2026, 3, 30, 8, 30, 30, tzinfo=UTC),
            include_selected_version_id=failed_empty_version.id,
        )

    states_by_slug = {version.slug: version.availability_state for version in versions}
    assert states_by_slug["offline-phase8-v1"] == "covered"
    assert states_by_slug["realtime"] == "degraded"
    selected_states_by_slug = {version.slug: version.availability_state for version in selected_inactive}
    assert selected_states_by_slug["offline-phase8-failed-inactive"] == "degraded"
    selected_empty_states_by_slug = {version.slug: version.availability_state for version in selected_failed_empty}
    assert selected_empty_states_by_slug["offline-phase8-failed-empty"] == "degraded"


def test_list_analysis_result_versions_scopes_job_truthfulness_to_requested_window(configured_db: str) -> None:
    del configured_db
    camera_id, stream_session_id = seed_runtime_objects()

    with SessionLocal() as session:
        operator = User(
            email="window-scope@citymot.io",
            display_name="Window Scope Operator",
            password_hash="phase8-window-scope",
        )
        session.add(operator)
        session.flush()
        offline = results_service.ingest_result_batch(
            session,
            build_payload(
                camera_id,
                stream_session_id,
                result_source_type="offline_reanalysis",
                result_version_slug="offline-window-scoped",
                batch_sequence=9,
            ),
        )
        session.add(
            AnalysisJob(
                requested_by_user_id=operator.id,
                job_type="offline_reanalysis",
                status="failed",
                primary_camera_id=camera_id,
                requested_camera_ids=[camera_id],
                requested_anchor_at=datetime(2026, 3, 30, 8, 29, 0, tzinfo=UTC),
                window_start=datetime(2026, 3, 30, 8, 29, 0, tzinfo=UTC),
                window_end=datetime(2026, 3, 30, 8, 29, 10, tzinfo=UTC),
                base_result_version_id=None,
                target_result_version_id=offline.result_version_id,
                progress_percent=50,
                failure_reason="failed outside requested window",
                failure_stage="tracker_execution",
            )
        )
        session.commit()

        versions = results_service.list_analysis_result_versions(
            session,
            camera_id=camera_id,
            window_start=datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
            window_end=datetime(2026, 3, 30, 8, 30, 30, tzinfo=UTC),
        )

    states_by_slug = {version.slug: version.availability_state for version in versions}
    assert states_by_slug["offline-window-scoped"] == "covered"


def test_list_analysis_result_versions_counts_frames_at_exact_window_end(configured_db: str) -> None:
    del configured_db
    camera_id, stream_session_id = seed_runtime_objects()
    dataset_started_at = datetime(2026, 3, 30, 8, 30, tzinfo=UTC)
    exact_end = dataset_started_at + timedelta(milliseconds=40)

    with SessionLocal() as session:
        results_service.ingest_result_batch(
            session,
            build_payload(
                camera_id,
                stream_session_id,
                dataset_started_at=dataset_started_at,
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
            ),
        )
        overlay = results_service.query_camera_result_overlay(
            session,
            camera_id,
            start=dataset_started_at,
            end=exact_end,
        )
        versions = results_service.list_analysis_result_versions(
            session,
            camera_id=camera_id,
            window_start=dataset_started_at,
            window_end=exact_end,
        )

    assert len(overlay.frames) == 1
    states_by_slug = {version.slug: version.availability_state for version in versions}
    assert states_by_slug["realtime"] == "covered"


@pytest.mark.parametrize(
    ("session_status", "stopped_at"),
    [
        ("stopped", None),
        ("running", datetime(2026, 3, 30, 8, 31, tzinfo=UTC)),
    ],
)
def test_ingest_result_batch_rejects_stopped_stream_sessions(
    configured_db: str,
    session_status: str,
    stopped_at: datetime | None,
) -> None:
    del configured_db
    camera_id, stream_session_id = seed_runtime_objects()
    with SessionLocal() as session:
        stream_session = session.get(StreamSession, stream_session_id)
        assert stream_session is not None
        stream_session.status = session_status
        stream_session.stopped_at = stopped_at
        session.commit()

    with SessionLocal() as session:
        with pytest.raises(
            results_service.ResultIngestConflictError,
            match=f"Stream session {stream_session_id} is not active for result ingest",
        ):
            results_service.ingest_result_batch(session, build_payload(camera_id, stream_session_id))
        assert session.scalars(select(ResultIngestBatch)).all() == []
        assert session.scalars(select(FrameResult)).all() == []


@pytest.mark.parametrize(
    ("session_status", "stopped_at"),
    [
        ("stopped", None),
        ("running", datetime(2026, 3, 30, 8, 31, tzinfo=UTC)),
    ],
)
def test_ingest_result_batch_accepts_offline_reanalysis_for_stopped_stream_sessions(
    configured_db: str,
    session_status: str,
    stopped_at: datetime | None,
) -> None:
    del configured_db
    camera_id, stream_session_id = seed_runtime_objects()
    with SessionLocal() as session:
        stream_session = session.get(StreamSession, stream_session_id)
        assert stream_session is not None
        stream_session.status = session_status
        stream_session.stopped_at = stopped_at
        session.commit()

    with SessionLocal() as session:
        acknowledged = results_service.ingest_result_batch(
            session,
            build_payload(
                camera_id,
                stream_session_id,
                result_source_type="offline_reanalysis",
                result_version_slug="offline-history-stopped-session",
                batch_sequence=8,
            ),
        )

        assert acknowledged.status == "accepted"
        assert acknowledged.result_version_slug == "offline-history-stopped-session"
        assert session.scalars(select(ResultIngestBatch)).all()
        assert session.scalars(select(FrameResult)).all()


def test_batch_race_recovery_returns_duplicate_ignored_instead_of_integrity_error(
    configured_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    del configured_db
    camera_id, stream_session_id = seed_runtime_objects()
    payload = build_payload(
        camera_id,
        stream_session_id,
        result_source_type="offline_reanalysis",
        result_version_slug="offline-reanalysis-race",
        batch_sequence=7,
    )
    original_insert = results_service._insert_batch_row
    race_injected = {"done": False}

    def inject_batch_race(db, batch):
        if not race_injected["done"]:
            race_injected["done"] = True
            with SessionLocal() as competing_session:
                version = results_service.ensure_analysis_result_version(
                    competing_session,
                    payload.result_source_type,
                    payload.result_version_slug,
                )
                competing_session.add(
                    ResultIngestBatch(
                        analysis_result_version_id=version.id,
                        camera_id=batch.camera_id,
                        stream_session_id=batch.stream_session_id,
                        dataset_slug=batch.dataset_slug,
                        batch_sequence=batch.batch_sequence,
                        payload_checksum=batch.payload_checksum,
                        dataset_started_at=batch.dataset_started_at,
                        frame_count=batch.frame_count,
                        duplicate_frame_count=0,
                        duplicate_delivery_count=0,
                        alignment_warning_count=0,
                        status="accepted",
                        last_received_at=datetime(2026, 3, 30, 8, 30, 20, tzinfo=UTC),
                    )
                )
                competing_session.commit()
            raise IntegrityError("insert", {}, Exception("simulated batch race"))
        return original_insert(db, batch)

    monkeypatch.setattr(results_service, "_insert_batch_row", inject_batch_race)

    with SessionLocal() as session:
        ack = results_service.ingest_result_batch(session, payload)

    assert ack.status == "duplicate_ignored"
    assert ack.result_version_slug == "offline-reanalysis-race"
    assert ack.duplicate_delivery_count == 1


def test_frame_race_recovery_counts_duplicate_frame_and_accepts_new_frames(
    configured_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    del configured_db
    camera_id, stream_session_id = seed_runtime_objects()
    payload = build_payload(
        camera_id,
        stream_session_id,
        result_source_type="offline_reanalysis",
        result_version_slug="offline-reanalysis-frame-race",
        batch_sequence=3,
        frames=[
            ResultFrameIngest(frame_index=1, frame_timestamp_ms=40, detections=[], tracks=[], track_points=[], events=[]),
            ResultFrameIngest(frame_index=2, frame_timestamp_ms=80, detections=[], tracks=[], track_points=[], events=[]),
        ],
    )
    original_insert = results_service._insert_frame_row
    race_injected = {"done": False}

    def inject_frame_race(db, frame_row):
        if not race_injected["done"] and frame_row.source_frame_index == 1:
            race_injected["done"] = True
            original_insert(db, frame_row)
            raise IntegrityError("insert", {}, Exception("simulated frame race"))
        return original_insert(db, frame_row)

    monkeypatch.setattr(results_service, "_insert_frame_row", inject_frame_race)

    with SessionLocal() as session:
        ack = results_service.ingest_result_batch(session, payload)

    assert ack.status == "accepted"
    assert ack.duplicate_frame_count == 1

    with SessionLocal() as session:
        frames = session.scalars(
            select(FrameResult)
            .where(FrameResult.camera_id == camera_id)
            .order_by(FrameResult.source_frame_index.asc())
        ).all()

    assert [frame.source_frame_index for frame in frames] == [1, 2]
