from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, select, text

from apps.api.analysis import service as analysis_service
from apps.api.analysis import worker as analysis_worker
from apps.api.analysis.binding_service import sync_stream_session_analysis_binding
from apps.api.analysis.bootstrap import bootstrap_stream_session_analysis
from apps.api.db.models import AnalysisJob, AnalysisResultVersion, Camera, EdgeNode, StreamAnalysisBinding, StreamSession
from apps.api.db.session import SessionLocal, configure_session_local
from apps.api.realtime.service import query_realtime_overlay
from apps.api.results.schemas import ResultFrameIngest, ResultIngestBatchCreate, ResultTrackIngest
from apps.api.results.service import ingest_result_batch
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
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase8_analysis_binding.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    command.upgrade(Config("alembic.ini"), "head")
    configure_session_local(database_url)
    return database_url


def _seed_camera_and_stream_session(*, slug: str) -> tuple[int, int]:
    with SessionLocal() as session:
        edge_node = EdgeNode(slug=f"{slug}-node", name=f"{slug} node", node_type="single_machine")
        camera = Camera(
            slug=slug,
            name=f"{slug} camera",
            edge_node=edge_node,
            source_type="file",
            source_uri=f"{slug}.mp4",
        )
        stream_session = StreamSession(
            camera=camera,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={
                "source_type": "file",
                "resolved_uri": f"{slug}.mp4",
                "health_state": "healthy",
                "last_error": None,
            },
        )
        session.add_all([edge_node, camera, stream_session])
        session.commit()
        return camera.id, stream_session.id


def _build_realtime_payload(
    *,
    camera_id: int,
    camera_slug: str,
    stream_session_id: int,
    result_version_slug: str,
    frame_timestamp: datetime,
) -> ResultIngestBatchCreate:
    return ResultIngestBatchCreate(
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        dataset_slug=f"{camera_slug}-dataset",
        dataset_started_at=frame_timestamp,
        result_source_type="realtime",
        result_version_slug=result_version_slug,
        channel_offset_ms=0,
        batch_sequence=1,
        frames=[
            ResultFrameIngest(
                frame_index=1,
                frame_timestamp_ms=0,
                detections=[],
                tracks=[ResultTrackIngest(track_id=42, bbox=[10, 20, 30, 40], score=0.98, class_id=0)],
                track_points=[],
                events=[],
            )
        ],
    )


def _set_binding_state(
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


def test_bootstrap_stream_session_analysis_creates_binding_row(configured_db: str) -> None:
    del configured_db
    camera_id, stream_session_id = _seed_camera_and_stream_session(slug="binding-bootstrap")

    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        stream_session = session.get(StreamSession, stream_session_id)
        assert camera is not None
        assert stream_session is not None

        bootstrap_stream_session_analysis(
            session,
            camera=camera,
            stream_session=stream_session,
        )
        session.expire_all()

        rebound_session = session.get(StreamSession, stream_session_id)
        binding = session.get(StreamAnalysisBinding, stream_session_id)

    assert rebound_session is not None
    assert rebound_session.analysis_state == "starting_analysis"
    assert rebound_session.analysis_origin == "auto_startup"
    assert rebound_session.active_result_version_id is not None
    assert rebound_session.active_analysis_job_id is not None
    assert rebound_session.analysis_failure_stage is None
    assert rebound_session.analysis_failure_reason is None
    assert binding is not None
    assert binding.stream_session_id == stream_session_id
    assert binding.binding_status == rebound_session.analysis_state
    assert binding.binding_source == rebound_session.analysis_origin
    assert binding.active_result_version_id == rebound_session.active_result_version_id
    assert binding.active_analysis_job_id == rebound_session.active_analysis_job_id
    assert binding.failure_stage == rebound_session.analysis_failure_stage
    assert binding.failure_reason == rebound_session.analysis_failure_reason


def test_query_realtime_overlay_prefers_binding_active_result_version(configured_db: str) -> None:
    del configured_db
    camera_id, stream_session_id = _seed_camera_and_stream_session(slug="binding-overlay")
    frame_timestamp = datetime(2026, 4, 6, 12, 0, tzinfo=UTC)

    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        stream_session = session.get(StreamSession, stream_session_id)
        assert camera is not None
        assert stream_session is not None

        legacy_version = AnalysisResultVersion(
            slug="binding-overlay-legacy",
            source_type="realtime",
            display_name="Binding Overlay Legacy",
            is_active=True,
        )
        session.add(legacy_version)
        session.flush()

        ingest_result_batch(
            session,
            _build_realtime_payload(
                camera_id=camera.id,
                camera_slug=camera.slug,
                stream_session_id=stream_session.id,
                result_version_slug="binding-overlay-live",
                frame_timestamp=frame_timestamp,
            ),
        )
        live_version = session.scalar(
            select(AnalysisResultVersion).where(AnalysisResultVersion.slug == "binding-overlay-live")
        )
        assert live_version is not None

        sync_stream_session_analysis_binding(
            session,
            stream_session=stream_session,
            active_result_version_id=live_version.id,
            active_analysis_job_id=None,
            binding_source="realtime",
            binding_status="ready_with_overlay",
            failure_stage=None,
            failure_reason=None,
        )
        session.flush()
        binding = session.get(StreamAnalysisBinding, stream_session.id)
        assert binding is not None

        stream_session.analysis_state = "ready_with_overlay"
        stream_session.analysis_origin = "realtime"
        stream_session.active_result_version_id = legacy_version.id
        session.commit()

        overlay = query_realtime_overlay(
            session,
            camera_id=camera.id,
            start=frame_timestamp - timedelta(seconds=1),
            end=frame_timestamp + timedelta(seconds=1),
        )

    assert overlay.result_version_id == live_version.id
    assert overlay.result_version_slug == live_version.slug
    assert len(overlay.frames) == 1
    assert overlay.frames[0].tracks[0].track_id == 42


def test_resolve_auto_startup_stream_session_prefers_binding_job_link_over_legacy_fields(
    configured_db: str,
) -> None:
    del configured_db
    camera_id, stream_session_id = _seed_camera_and_stream_session(slug="binding-worker")

    with SessionLocal() as session:
        stream_session = session.get(StreamSession, stream_session_id)
        assert stream_session is not None

        bound_version = AnalysisResultVersion(
            slug="binding-worker-bound",
            source_type="realtime",
            display_name="Binding Worker Bound",
            is_active=True,
        )
        stale_version = AnalysisResultVersion(
            slug="binding-worker-stale",
            source_type="realtime",
            display_name="Binding Worker Stale",
            is_active=True,
        )
        session.add_all([bound_version, stale_version])
        session.flush()

        stale_job = AnalysisJob(
            requested_by_user_id=None,
            job_type="auto_startup",
            status="queued",
            primary_camera_id=camera_id,
            requested_camera_ids=[camera_id],
            requested_anchor_at=datetime(2026, 4, 6, 12, 0, tzinfo=UTC),
            window_start=datetime(2026, 4, 6, 12, 0, tzinfo=UTC),
            window_end=datetime(2026, 4, 6, 12, 0, 1, tzinfo=UTC),
            base_result_version_id=None,
            target_result_version_id=stale_version.id,
            requested_note=f"auto_startup:{stream_session_id}",
            progress_percent=0,
            failure_reason=None,
            failure_stage=None,
        )
        bound_job = AnalysisJob(
            requested_by_user_id=None,
            job_type="auto_startup",
            status="processing",
            primary_camera_id=camera_id,
            requested_camera_ids=[camera_id],
            requested_anchor_at=datetime(2026, 4, 6, 12, 1, tzinfo=UTC),
            window_start=datetime(2026, 4, 6, 12, 1, tzinfo=UTC),
            window_end=datetime(2026, 4, 6, 12, 1, 1, tzinfo=UTC),
            base_result_version_id=None,
            target_result_version_id=bound_version.id,
            requested_note="auto_startup:99999",
            progress_percent=0,
            failure_reason=None,
            failure_stage=None,
        )
        session.add_all([stale_job, bound_job])
        session.flush()

        _set_binding_state(
            session,
            stream_session=stream_session,
            analysis_state="starting_analysis",
            analysis_origin="auto_startup",
            active_result_version_id=bound_version.id,
            active_analysis_job_id=bound_job.id,
            analysis_failure_stage=None,
            analysis_failure_reason=None,
        )
        stream_session.active_result_version_id = stale_version.id
        stream_session.active_analysis_job_id = stale_job.id
        session.commit()

        resolved_stream_session = analysis_worker._resolve_auto_startup_stream_session(
            session,
            job=bound_job,
        )

    assert resolved_stream_session is not None
    assert resolved_stream_session.id == stream_session_id


def test_find_reusable_active_monitoring_result_version_prefers_binding_over_stale_session_fields(
    configured_db: str,
) -> None:
    del configured_db
    camera_id, stream_session_id = _seed_camera_and_stream_session(slug="binding-reuse")
    frame_timestamp = datetime(2026, 4, 6, 12, 0, tzinfo=UTC)

    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        stream_session = session.get(StreamSession, stream_session_id)
        assert camera is not None
        assert stream_session is not None

        stale_version = AnalysisResultVersion(
            slug="binding-reuse-stale",
            source_type="realtime",
            display_name="Binding Reuse Stale",
            is_active=True,
        )
        session.add(stale_version)
        session.flush()

        ingest_result_batch(
            session,
            _build_realtime_payload(
                camera_id=camera.id,
                camera_slug=camera.slug,
                stream_session_id=stream_session.id,
                result_version_slug="binding-reuse-live",
                frame_timestamp=frame_timestamp,
            ),
        )
        live_version = session.scalar(
            select(AnalysisResultVersion).where(AnalysisResultVersion.slug == "binding-reuse-live")
        )
        assert live_version is not None

        _set_binding_state(
            session,
            stream_session=stream_session,
            analysis_state="ready_with_overlay",
            analysis_origin="reused_realtime",
            active_result_version_id=live_version.id,
            active_analysis_job_id=None,
            analysis_failure_stage=None,
            analysis_failure_reason=None,
        )
        stream_session.analysis_state = "stopped"
        stream_session.analysis_origin = None
        stream_session.active_result_version_id = stale_version.id
        stream_session.active_analysis_job_id = None
        session.commit()

        reusable_version = analysis_service.find_reusable_active_monitoring_result_version(
            session,
            camera_id=camera.id,
        )

    assert reusable_version is not None
    assert reusable_version.id == live_version.id


def test_stream_analysis_binding_migration_backfills_stream_session_analysis_state(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase8_analysis_binding_migration.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    get_settings.cache_clear()

    alembic_config = Config("alembic.ini")
    command.upgrade(alembic_config, "20260403_0013")

    engine = create_engine(database_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO cameras (slug, name, source_type, source_uri)
                    VALUES (:slug, :name, :source_type, :source_uri)
                    """
                ),
                {
                    "slug": "binding-migration-camera",
                    "name": "binding migration camera",
                    "source_type": "file",
                    "source_uri": "binding-migration.mp4",
                },
            )
            connection.execute(
                text(
                    """
                    INSERT INTO analysis_result_versions (slug, source_type, display_name, is_active)
                    VALUES (:slug, :source_type, :display_name, :is_active)
                    """
                ),
                {
                    "slug": "binding-migration-realtime",
                    "source_type": "realtime",
                    "display_name": "Binding Migration Realtime",
                    "is_active": True,
                },
            )
            connection.execute(
                text(
                    """
                    INSERT INTO analysis_jobs (
                        requested_by_user_id,
                        job_type,
                        status,
                        primary_camera_id,
                        requested_camera_ids,
                        requested_anchor_at,
                        window_start,
                        window_end,
                        base_result_version_id,
                        target_result_version_id,
                        requested_note,
                        progress_percent,
                        failure_reason,
                        failure_stage
                    )
                    VALUES (
                        NULL,
                        :job_type,
                        :status,
                        :primary_camera_id,
                        :requested_camera_ids,
                        :requested_anchor_at,
                        :window_start,
                        :window_end,
                        NULL,
                        :target_result_version_id,
                        :requested_note,
                        0,
                        NULL,
                        NULL
                    )
                    """
                ),
                {
                    "job_type": "auto_startup",
                    "status": "processing",
                    "primary_camera_id": 1,
                    "requested_camera_ids": "[1]",
                    "requested_anchor_at": "2026-04-06 12:00:00+00:00",
                    "window_start": "2026-04-06 12:00:00+00:00",
                    "window_end": "2026-04-06 12:00:01+00:00",
                    "target_result_version_id": 1,
                    "requested_note": "auto_startup:1",
                },
            )
            connection.execute(
                text(
                    """
                    INSERT INTO stream_sessions (
                        camera_id,
                        status,
                        health_state,
                        reconnect_backoff_seconds,
                        normalized_source,
                        analysis_state,
                        analysis_origin,
                        active_result_version_id,
                        active_analysis_job_id,
                        analysis_failure_stage,
                        analysis_failure_reason
                    )
                    VALUES (
                        :camera_id,
                        :status,
                        :health_state,
                        :reconnect_backoff_seconds,
                        :normalized_source,
                        :analysis_state,
                        :analysis_origin,
                        :active_result_version_id,
                        :active_analysis_job_id,
                        :analysis_failure_stage,
                        :analysis_failure_reason
                    )
                    """
                ),
                {
                    "camera_id": 1,
                    "status": "running",
                    "health_state": "healthy",
                    "reconnect_backoff_seconds": 5,
                    "normalized_source": '{"resolved_uri": "binding-migration.mp4"}',
                    "analysis_state": "video_only_degraded",
                    "analysis_origin": "auto_startup",
                    "active_result_version_id": 1,
                    "active_analysis_job_id": 1,
                    "analysis_failure_stage": "result_ingest",
                    "analysis_failure_reason": "publisher stalled",
                },
            )

        command.upgrade(alembic_config, "head")

        inspector = inspect(engine)
        assert "stream_analysis_bindings" in inspector.get_table_names()
        binding_columns = {column["name"] for column in inspector.get_columns("stream_analysis_bindings")}
        assert {
            "stream_session_id",
            "active_result_version_id",
            "active_analysis_job_id",
            "binding_source",
            "binding_status",
            "failure_stage",
            "failure_reason",
        } <= binding_columns

        with engine.connect() as connection:
            binding_row = connection.execute(
                text(
                    """
                    SELECT
                        stream_session_id,
                        active_result_version_id,
                        active_analysis_job_id,
                        binding_source,
                        binding_status,
                        failure_stage,
                        failure_reason
                    FROM stream_analysis_bindings
                    """
                )
            ).mappings().one()

        assert binding_row["stream_session_id"] == 1
        assert binding_row["active_result_version_id"] == 1
        assert binding_row["active_analysis_job_id"] == 1
        assert binding_row["binding_source"] == "auto_startup"
        assert binding_row["binding_status"] == "video_only_degraded"
        assert binding_row["failure_stage"] == "result_ingest"
        assert binding_row["failure_reason"] == "publisher stalled"
    finally:
        engine.dispose()
        get_settings.cache_clear()
