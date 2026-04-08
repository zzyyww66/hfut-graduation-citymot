import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
import time

import numpy as np
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite

from apps.api.main import create_app
from apps.api.db.models import AnalysisJob, AnalysisResultVersion, FrameResult, ResultIngestBatch
from apps.api.db.models.devices import Camera, EdgeNode, StreamSession
from apps.api.db.session import SessionLocal, configure_session_local
from apps.api.devices import adapters as device_adapters
from apps.api.devices import runtime as device_runtime
from apps.api.devices import session_service
from apps.api.devices.runtime import get_ingestion_runtime_manager, reset_ingestion_runtime_manager
from apps.api.devices.session_service import start_stream_session, stop_stream_session
from apps.api.settings import get_settings


def make_frame() -> np.ndarray:
    return np.zeros((8, 8, 3), dtype=np.uint8)


def patch_endless_frame_loader(monkeypatch: pytest.MonkeyPatch) -> None:
    class EndlessFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            while True:
                yield make_frame()

    monkeypatch.setattr(device_adapters, "LazyDataLoader", EndlessFrameLoader)


def write_result_manifest(root: Path, *, channels: list[dict[str, object]]) -> Path:
    manifest_path = root / "manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(
            {
                "dataset_slug": "phase8-demo14-boxmot-baseline",
                "dataset_start_at": "2026-03-30T08:00:00Z",
                "channels": channels,
            }
        ),
        encoding="utf-8",
    )
    return manifest_path


def write_demo_cache_package(
    root: Path,
    *,
    camera_slug: str,
    materialized_from_result_version_slug: str,
    result_relpath: str | None = None,
) -> Path:
    manifest_path = root / "manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    resolved_result_relpath = result_relpath or f"results/{camera_slug}.jsonl"
    manifest_path.write_text(
        json.dumps(
            {
                "dataset_slug": f"{camera_slug}-demo-cache",
                "dataset_start_at": "2026-04-04T08:00:00Z",
                "channels": [
                    {
                        "camera_slug": camera_slug,
                        "video_relpath": f"videos/{camera_slug}.mp4",
                        "result_relpath": resolved_result_relpath,
                        "offset_ms": 0,
                    }
                ],
                "source_metadata": {
                    "analysis_origin": "auto_startup",
                    "materialized_from_result_version_slug": materialized_from_result_version_slug,
                },
            }
        ),
        encoding="utf-8",
    )
    result_path = root / resolved_result_relpath
    result_path.parent.mkdir(parents=True, exist_ok=True)
    result_path.write_text(
        json.dumps(
            {
                "frame_index": 1,
                "frame_timestamp_ms": 0,
                "detections": [],
                "tracks": [],
                "track_points": [],
                "events": [],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    return manifest_path


def disable_replay_dataset_startup_reuse(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(
        "CITYMOT_RESULT_MANIFEST_PATH",
        str(tmp_path / "missing-results-manifest.json"),
    )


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


@pytest.fixture
def configured_db(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase3_sessions.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    command.upgrade(Config("alembic.ini"), "head")
    configure_session_local(database_url)
    return database_url


def wait_for_stream_session(
    stream_session_id: int,
    predicate,
    *,
    timeout_seconds: float = 1.0,
) -> StreamSession:
    deadline = time.monotonic() + timeout_seconds
    last_seen: StreamSession | None = None

    while time.monotonic() < deadline:
        with SessionLocal() as session:
            current = session.scalar(select(StreamSession).where(StreamSession.id == stream_session_id))
            if current is not None:
                last_seen = current
                if predicate(current):
                    return current
        time.sleep(0.01)

    raise AssertionError(f"Timed out waiting for stream session {stream_session_id}: {last_seen!r}")


@pytest.mark.parametrize(
    ("dialect_name", "dialect", "expects_for_update"),
    [
        ("postgresql", postgresql.dialect(), True),
        ("sqlite", sqlite.dialect(), False),
    ],
)
def test_camera_mutation_selector_uses_parent_row_lock_when_supported(
    dialect_name: str, dialect: object, expects_for_update: bool
) -> None:
    class FakeBind:
        class FakeDialect:
            name = dialect_name

        dialect = FakeDialect()

    class FakeSession:
        @staticmethod
        def get_bind() -> FakeBind:
            return FakeBind()

    statement = session_service._select_camera_for_mutation(123, FakeSession())
    compiled_sql = str(statement.compile(dialect=dialect))

    assert ("FOR UPDATE" in compiled_sql) is expects_for_update


def test_file_camera_session_starts_running(configured_db: str, tmp_path: Path) -> None:
    class EndlessFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            while True:
                yield make_frame()

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(device_adapters, "LazyDataLoader", EndlessFrameLoader)
    video_file = tmp_path / "demo-01.mp4"
    video_file.write_bytes(b"fake-video")

    try:
        with SessionLocal() as session:
            edge_node = EdgeNode(slug="lab-node", name="Lab Node", node_type="single_machine")
            camera = Camera(
                slug="lab-cam-01",
                name="Lab Camera 01",
                edge_node=edge_node,
                source_type="file",
                source_uri=str(video_file),
            )
            session.add_all([edge_node, camera])
            session.commit()

            stream_session = start_stream_session(session, camera.id)

            assert stream_session.status == "running"
            assert stream_session.health_state == "healthy"
            assert stream_session.reconnect_attempts == 0
            assert stream_session.reconnect_backoff_seconds == 5
            assert stream_session.normalized_source["source_type"] == "file"
            assert stream_session.normalized_source["resolved_uri"] == str(video_file)
            assert stream_session.normalized_source["last_error"] is None
    finally:
        monkeypatch.undo()


def test_start_stream_session_uses_legacy_analysis_fields_when_binding_table_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase3_sessions_legacy_binding.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    command.upgrade(Config("alembic.ini"), "20260403_0013")
    configure_session_local(database_url)
    patch_endless_frame_loader(monkeypatch)

    video_file = tmp_path / "legacy-binding-start.mp4"
    video_file.write_bytes(b"fake-video")

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="legacy-binding-node", name="Legacy Binding Node", node_type="single_machine")
        camera = Camera(
            slug="legacy-binding-cam-01",
            name="Legacy Binding Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(video_file),
        )
        session.add_all([edge_node, camera])
        session.commit()

        stream_session = start_stream_session(session, camera.id)

        assert stream_session.status in {"starting", "running"}
        assert stream_session.analysis_state == "starting_analysis"
        assert stream_session.analysis_origin == "auto_startup"
        assert stream_session.active_result_version_id is not None
        assert stream_session.active_analysis_job_id is not None


def test_repeated_start_returns_existing_active_session(configured_db: str, tmp_path: Path) -> None:
    class EndlessFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            while True:
                yield make_frame()

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(device_adapters, "LazyDataLoader", EndlessFrameLoader)
    video_file = tmp_path / "demo-01-retry.mp4"
    video_file.write_bytes(b"fake-video")

    try:
        with SessionLocal() as session:
            edge_node = EdgeNode(slug="retry-node", name="Retry Node", node_type="single_machine")
            camera = Camera(
                slug="retry-cam-01",
                name="Retry Camera 01",
                edge_node=edge_node,
                source_type="file",
                source_uri=str(video_file),
            )
            session.add_all([edge_node, camera])
            session.commit()

            first = start_stream_session(session, camera.id)
            second = start_stream_session(session, camera.id)

            assert first.id == second.id
            sessions = session.scalars(select(StreamSession).where(StreamSession.camera_id == camera.id)).all()
            assert len(sessions) == 1
            assert sessions[0].stopped_at is None
            assert sessions[0].status == "running"
    finally:
        monkeypatch.undo()


def test_start_stream_session_returns_persisted_session_when_runtime_initial_state_times_out_but_worker_stays_active(
    configured_db: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del configured_db

    class TimeoutButActiveRuntimeManager:
        def __init__(self) -> None:
            self._active_camera_ids: set[int] = set()

        def start_session(self, descriptor) -> None:
            self._active_camera_ids.add(int(descriptor.camera_id))
            raise TimeoutError(
                f"Timed out waiting for runtime session {descriptor.stream_session_id} to start"
            )

        def has_active_session(self, camera_id: int) -> bool:
            return camera_id in self._active_camera_ids

        def stop_session(self, camera_id: int) -> None:
            self._active_camera_ids.discard(camera_id)

    monkeypatch.setattr(
        session_service,
        "get_ingestion_runtime_manager",
        lambda: TimeoutButActiveRuntimeManager(),
    )

    video_file = tmp_path / "timeout-active-runtime.mp4"
    video_file.write_bytes(b"fake-video")

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="timeout-runtime-node", name="Timeout Runtime Node", node_type="single_machine")
        camera = Camera(
            slug="timeout-runtime-cam-01",
            name="Timeout Runtime Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(video_file),
        )
        session.add_all([edge_node, camera])
        session.commit()

        started = start_stream_session(session, camera.id)
        session.refresh(started)

        assert started.camera_id == camera.id
        assert started.status == "starting"
        assert started.stopped_at is None
        assert started.analysis_state == "starting_analysis"
        assert started.active_analysis_job_id is not None


def test_repeated_start_releases_noop_bootstrap_transaction_for_existing_active_session(
    configured_db: str,
    tmp_path: Path,
) -> None:
    class EndlessFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            while True:
                yield make_frame()

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(device_adapters, "LazyDataLoader", EndlessFrameLoader)
    video_file = tmp_path / "demo-01-noop-bootstrap.mp4"
    video_file.write_bytes(b"fake-video")

    try:
        with SessionLocal() as session:
            edge_node = EdgeNode(slug="noop-node", name="Noop Node", node_type="single_machine")
            camera = Camera(
                slug="noop-cam-01",
                name="Noop Camera 01",
                edge_node=edge_node,
                source_type="file",
                source_uri=str(video_file),
            )
            session.add_all([edge_node, camera])
            session.commit()

            first = start_stream_session(session, camera.id)
            session.commit()
            assert not session.in_transaction()

            second = start_stream_session(session, camera.id)

            assert not session.in_transaction()
            assert second.id == first.id
            assert second.analysis_state == "starting_analysis"
            assert second.active_analysis_job_id == first.active_analysis_job_id
    finally:
        monkeypatch.undo()


def test_start_stream_session_binds_fixed_demo_cache_without_creating_auto_job(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_ENABLED", "true")
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_CAMERA_IDS", '["demo-01"]')
    monkeypatch.setenv("CITYMOT_RESULTS_ROOT", str(tmp_path / "runtime/demo/results"))
    disable_replay_dataset_startup_reuse(monkeypatch, tmp_path)
    get_settings.cache_clear()
    patch_endless_frame_loader(monkeypatch)
    video_file = tmp_path / "demo-01-cache.mp4"
    video_file.write_bytes(b"fake-video")

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="demo-cache-node", name="Demo Cache Node", node_type="single_machine")
        camera = Camera(
            slug="demo-01",
            name="Demo 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(video_file),
        )
        cache_version = AnalysisResultVersion(
            slug="demo-01-demo-cache",
            source_type="realtime",
            display_name="Demo 01 Demo Cache",
            is_active=True,
        )
        session.add_all([edge_node, camera, cache_version])
        session.flush()
        cache_stream_session = StreamSession(
            camera_id=camera.id,
            status="stopped",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"resolved_uri": str(video_file)},
            analysis_state="ready_with_overlay",
            analysis_origin="demo_fixed_camera",
            active_result_version_id=cache_version.id,
            active_analysis_job_id=None,
            stopped_at=datetime.now(UTC),
        )
        session.add(cache_stream_session)
        session.flush()

        ingest_batch = ResultIngestBatch(
            analysis_result_version_id=cache_version.id,
            camera_id=camera.id,
            stream_session_id=cache_stream_session.id,
            dataset_slug="demo-cache-session-01",
            batch_sequence=1,
            payload_checksum="demo-cache-checksum",
            dataset_started_at=datetime.now(UTC),
            frame_count=1,
            status="accepted",
        )
        session.add(ingest_batch)
        session.flush()
        session.add(
            FrameResult(
                analysis_result_version_id=cache_version.id,
                ingest_batch_id=ingest_batch.id,
                camera_id=camera.id,
                stream_session_id=cache_stream_session.id,
                dataset_slug="demo-cache-session-01",
                source_frame_index=1,
                source_timestamp_ms=0,
                absolute_timestamp=datetime.now(UTC),
                alignment_status="aligned",
                raw_detections=[],
                raw_events=[],
            )
        )
        session.commit()

        write_demo_cache_package(
            tmp_path / "runtime/demo/cache/demo-01",
            camera_slug=camera.slug,
            materialized_from_result_version_slug="realtime-demo-01-session-42",
        )

        stream_session = start_stream_session(session, camera.id)
        session.refresh(stream_session)

        assert stream_session.analysis_state == "ready_with_overlay"
        assert stream_session.analysis_origin == "demo_fixed_camera"
        assert stream_session.active_result_version_id == cache_version.id
        assert stream_session.active_analysis_job_id is None
        assert session.scalars(select(AnalysisJob)).all() == []


def test_start_stream_session_queues_auto_startup_when_fixed_demo_cache_package_is_missing(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    from apps.api.analysis.bootstrap import bootstrap_stream_session_analysis

    monkeypatch.setenv("CITYMOT_DEMO_CACHE_ENABLED", "true")
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_CAMERA_IDS", '["demo-01"]')
    monkeypatch.setenv("CITYMOT_RESULTS_ROOT", str(tmp_path / "runtime/demo/results"))
    disable_replay_dataset_startup_reuse(monkeypatch, tmp_path)
    get_settings.cache_clear()
    patch_endless_frame_loader(monkeypatch)
    video_file = tmp_path / "demo-01-reuse-missing-package.mp4"
    video_file.write_bytes(b"fake-video")

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="reuse-missing-node", name="Reuse Missing Node", node_type="single_machine")
        camera = Camera(
            slug="demo-01",
            name="Demo 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(video_file),
        )
        fixed_cache_version = AnalysisResultVersion(
            slug="demo-01-demo-cache",
            source_type="realtime",
            display_name="Demo 01 Demo Cache",
            is_active=True,
        )
        reusable_version = AnalysisResultVersion(
            slug="realtime-demo-01-session-9",
            source_type="realtime",
            display_name="Realtime Demo 01 Session 9",
            is_active=True,
        )
        session.add_all([edge_node, camera, fixed_cache_version, reusable_version])
        session.flush()

        prior_stream_session = StreamSession(
            camera_id=camera.id,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"resolved_uri": str(video_file)},
            analysis_state="ready_with_overlay",
            analysis_origin="auto_startup",
            active_result_version_id=reusable_version.id,
            active_analysis_job_id=None,
        )
        session.add(prior_stream_session)
        session.flush()

        fixed_cache_batch = ResultIngestBatch(
            analysis_result_version_id=fixed_cache_version.id,
            camera_id=camera.id,
            stream_session_id=prior_stream_session.id,
            dataset_slug="demo-cache-session-missing-package-reuse",
            batch_sequence=1,
            payload_checksum="demo-cache-missing-package-reuse",
            dataset_started_at=datetime.now(UTC),
            frame_count=1,
            status="accepted",
        )
        reusable_batch = ResultIngestBatch(
            analysis_result_version_id=reusable_version.id,
            camera_id=camera.id,
            stream_session_id=prior_stream_session.id,
            dataset_slug="realtime-session-reuse",
            batch_sequence=1,
            payload_checksum="realtime-reuse",
            dataset_started_at=datetime.now(UTC),
            frame_count=1,
            status="accepted",
        )
        session.add_all([fixed_cache_batch, reusable_batch])
        session.flush()
        session.add_all(
            [
                FrameResult(
                    analysis_result_version_id=fixed_cache_version.id,
                    ingest_batch_id=fixed_cache_batch.id,
                    camera_id=camera.id,
                    stream_session_id=prior_stream_session.id,
                    dataset_slug="demo-cache-session-missing-package-reuse",
                    source_frame_index=1,
                    source_timestamp_ms=0,
                    absolute_timestamp=datetime.now(UTC),
                    alignment_status="aligned",
                    raw_detections=[],
                    raw_events=[],
                ),
                FrameResult(
                    analysis_result_version_id=reusable_version.id,
                    ingest_batch_id=reusable_batch.id,
                    camera_id=camera.id,
                    stream_session_id=prior_stream_session.id,
                    dataset_slug="realtime-session-reuse",
                    source_frame_index=1,
                    source_timestamp_ms=0,
                    absolute_timestamp=datetime.now(UTC),
                    alignment_status="aligned",
                    raw_detections=[],
                    raw_events=[],
                ),
            ]
        )
        session.commit()

        next_stream_session = StreamSession(
            camera_id=camera.id,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"resolved_uri": str(video_file)},
            analysis_state="stopped",
            analysis_origin=None,
            active_result_version_id=None,
            active_analysis_job_id=None,
        )
        session.add(next_stream_session)
        session.commit()

        bootstrap_stream_session_analysis(
            session,
            camera=camera,
            stream_session=next_stream_session,
        )
        session.refresh(next_stream_session)
        auto_job = session.get(AnalysisJob, next_stream_session.active_analysis_job_id)

        assert next_stream_session.analysis_state == "starting_analysis"
        assert next_stream_session.analysis_origin == "auto_startup"
        assert next_stream_session.active_analysis_job_id is not None
        assert next_stream_session.active_result_version_id is not None
        assert next_stream_session.active_result_version_id not in {
            fixed_cache_version.id,
            reusable_version.id,
        }
        assert auto_job is not None
        assert auto_job.job_type == "auto_startup"
        assert auto_job.target_result_version_id == next_stream_session.active_result_version_id
        assert len(session.scalars(select(AnalysisJob)).all()) == 1


def test_start_stream_session_skips_fixed_demo_cache_when_disk_package_is_missing(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_ENABLED", "true")
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_CAMERA_IDS", '["demo-01"]')
    monkeypatch.setenv("CITYMOT_RESULTS_ROOT", str(tmp_path / "runtime/demo/results"))
    disable_replay_dataset_startup_reuse(monkeypatch, tmp_path)
    get_settings.cache_clear()
    patch_endless_frame_loader(monkeypatch)
    video_file = tmp_path / "demo-01-missing-package.mp4"
    video_file.write_bytes(b"fake-video")

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="missing-demo-cache-node", name="Missing Demo Cache Node", node_type="single_machine")
        camera = Camera(
            slug="demo-01",
            name="Demo 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(video_file),
        )
        cache_version = AnalysisResultVersion(
            slug="demo-01-demo-cache",
            source_type="realtime",
            display_name="Demo 01 Demo Cache",
            is_active=True,
        )
        session.add_all([edge_node, camera, cache_version])
        session.flush()
        cache_stream_session = StreamSession(
            camera_id=camera.id,
            status="stopped",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"resolved_uri": str(video_file)},
            analysis_state="ready_with_overlay",
            analysis_origin="demo_fixed_camera",
            active_result_version_id=cache_version.id,
            active_analysis_job_id=None,
            stopped_at=datetime.now(UTC),
        )
        session.add(cache_stream_session)
        session.flush()

        ingest_batch = ResultIngestBatch(
            analysis_result_version_id=cache_version.id,
            camera_id=camera.id,
            stream_session_id=cache_stream_session.id,
            dataset_slug="demo-cache-session-missing-package",
            batch_sequence=1,
            payload_checksum="demo-cache-missing-package",
            dataset_started_at=datetime.now(UTC),
            frame_count=1,
            status="accepted",
        )
        session.add(ingest_batch)
        session.flush()
        session.add(
            FrameResult(
                analysis_result_version_id=cache_version.id,
                ingest_batch_id=ingest_batch.id,
                camera_id=camera.id,
                stream_session_id=cache_stream_session.id,
                dataset_slug="demo-cache-session-missing-package",
                source_frame_index=1,
                source_timestamp_ms=0,
                absolute_timestamp=datetime.now(UTC),
                alignment_status="aligned",
                raw_detections=[],
                raw_events=[],
            )
        )
        session.commit()

        stream_session = start_stream_session(session, camera.id)
        session.refresh(stream_session)
        auto_job = session.get(AnalysisJob, stream_session.active_analysis_job_id)

        assert stream_session.analysis_state == "starting_analysis"
        assert stream_session.analysis_origin == "auto_startup"
        assert stream_session.active_analysis_job_id is not None
        assert stream_session.active_result_version_id is not None
        assert stream_session.active_result_version_id != cache_version.id
        assert auto_job is not None
        assert auto_job.job_type == "auto_startup"


def test_start_stream_session_queues_auto_startup_when_fixed_demo_cache_package_is_invalid(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    from apps.api.analysis.bootstrap import bootstrap_stream_session_analysis

    monkeypatch.setenv("CITYMOT_DEMO_CACHE_ENABLED", "true")
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_CAMERA_IDS", '["demo-01"]')
    monkeypatch.setenv("CITYMOT_RESULTS_ROOT", str(tmp_path / "runtime/demo/results"))
    disable_replay_dataset_startup_reuse(monkeypatch, tmp_path)
    get_settings.cache_clear()
    patch_endless_frame_loader(monkeypatch)
    video_file = tmp_path / "demo-01-reuse-invalid-package.mp4"
    video_file.write_bytes(b"fake-video")

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="reuse-invalid-node", name="Reuse Invalid Node", node_type="single_machine")
        camera = Camera(
            slug="demo-01",
            name="Demo 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(video_file),
        )
        fixed_cache_version = AnalysisResultVersion(
            slug="demo-01-demo-cache",
            source_type="realtime",
            display_name="Demo 01 Demo Cache",
            is_active=True,
        )
        reusable_version = AnalysisResultVersion(
            slug="realtime-demo-01-session-10",
            source_type="realtime",
            display_name="Realtime Demo 01 Session 10",
            is_active=True,
        )
        session.add_all([edge_node, camera, fixed_cache_version, reusable_version])
        session.flush()

        prior_stream_session = StreamSession(
            camera_id=camera.id,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"resolved_uri": str(video_file)},
            analysis_state="ready_with_overlay",
            analysis_origin="auto_startup",
            active_result_version_id=reusable_version.id,
            active_analysis_job_id=None,
        )
        session.add(prior_stream_session)
        session.flush()

        fixed_cache_batch = ResultIngestBatch(
            analysis_result_version_id=fixed_cache_version.id,
            camera_id=camera.id,
            stream_session_id=prior_stream_session.id,
            dataset_slug="demo-cache-session-invalid-package-reuse",
            batch_sequence=1,
            payload_checksum="demo-cache-invalid-package-reuse",
            dataset_started_at=datetime.now(UTC),
            frame_count=1,
            status="accepted",
        )
        reusable_batch = ResultIngestBatch(
            analysis_result_version_id=reusable_version.id,
            camera_id=camera.id,
            stream_session_id=prior_stream_session.id,
            dataset_slug="realtime-session-reuse-invalid",
            batch_sequence=1,
            payload_checksum="realtime-reuse-invalid",
            dataset_started_at=datetime.now(UTC),
            frame_count=1,
            status="accepted",
        )
        session.add_all([fixed_cache_batch, reusable_batch])
        session.flush()
        session.add_all(
            [
                FrameResult(
                    analysis_result_version_id=fixed_cache_version.id,
                    ingest_batch_id=fixed_cache_batch.id,
                    camera_id=camera.id,
                    stream_session_id=prior_stream_session.id,
                    dataset_slug="demo-cache-session-invalid-package-reuse",
                    source_frame_index=1,
                    source_timestamp_ms=0,
                    absolute_timestamp=datetime.now(UTC),
                    alignment_status="aligned",
                    raw_detections=[],
                    raw_events=[],
                ),
                FrameResult(
                    analysis_result_version_id=reusable_version.id,
                    ingest_batch_id=reusable_batch.id,
                    camera_id=camera.id,
                    stream_session_id=prior_stream_session.id,
                    dataset_slug="realtime-session-reuse-invalid",
                    source_frame_index=1,
                    source_timestamp_ms=0,
                    absolute_timestamp=datetime.now(UTC),
                    alignment_status="aligned",
                    raw_detections=[],
                    raw_events=[],
                ),
            ]
        )
        session.commit()

        write_demo_cache_package(
            tmp_path / "runtime/demo/cache/demo-01",
            camera_slug=camera.slug,
            materialized_from_result_version_slug="broken-export-session",
            result_relpath="../outside/demo-01.jsonl",
        )

        next_stream_session = StreamSession(
            camera_id=camera.id,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"resolved_uri": str(video_file)},
            analysis_state="stopped",
            analysis_origin=None,
            active_result_version_id=None,
            active_analysis_job_id=None,
        )
        session.add(next_stream_session)
        session.commit()

        bootstrap_stream_session_analysis(
            session,
            camera=camera,
            stream_session=next_stream_session,
        )
        session.refresh(next_stream_session)
        auto_job = session.get(AnalysisJob, next_stream_session.active_analysis_job_id)

        assert next_stream_session.analysis_state == "starting_analysis"
        assert next_stream_session.analysis_origin == "auto_startup"
        assert next_stream_session.active_analysis_job_id is not None
        assert next_stream_session.active_result_version_id is not None
        assert next_stream_session.active_result_version_id not in {
            fixed_cache_version.id,
            reusable_version.id,
        }
        assert auto_job is not None
        assert auto_job.job_type == "auto_startup"
        assert auto_job.target_result_version_id == next_stream_session.active_result_version_id
        assert len(session.scalars(select(AnalysisJob)).all()) == 1


def test_start_stream_session_skips_fixed_demo_cache_when_disk_package_is_invalid(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_ENABLED", "true")
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_CAMERA_IDS", '["demo-01"]')
    monkeypatch.setenv("CITYMOT_RESULTS_ROOT", str(tmp_path / "runtime/demo/results"))
    disable_replay_dataset_startup_reuse(monkeypatch, tmp_path)
    get_settings.cache_clear()
    patch_endless_frame_loader(monkeypatch)
    video_file = tmp_path / "demo-01-invalid-package.mp4"
    video_file.write_bytes(b"fake-video")

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="invalid-demo-cache-node", name="Invalid Demo Cache Node", node_type="single_machine")
        camera = Camera(
            slug="demo-01",
            name="Demo 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(video_file),
        )
        cache_version = AnalysisResultVersion(
            slug="demo-01-demo-cache",
            source_type="realtime",
            display_name="Demo 01 Demo Cache",
            is_active=True,
        )
        session.add_all([edge_node, camera, cache_version])
        session.flush()
        cache_stream_session = StreamSession(
            camera_id=camera.id,
            status="stopped",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"resolved_uri": str(video_file)},
            analysis_state="ready_with_overlay",
            analysis_origin="demo_fixed_camera",
            active_result_version_id=cache_version.id,
            active_analysis_job_id=None,
            stopped_at=datetime.now(UTC),
        )
        session.add(cache_stream_session)
        session.flush()

        ingest_batch = ResultIngestBatch(
            analysis_result_version_id=cache_version.id,
            camera_id=camera.id,
            stream_session_id=cache_stream_session.id,
            dataset_slug="demo-cache-session-invalid-package",
            batch_sequence=1,
            payload_checksum="demo-cache-invalid-package",
            dataset_started_at=datetime.now(UTC),
            frame_count=1,
            status="accepted",
        )
        session.add(ingest_batch)
        session.flush()
        session.add(
            FrameResult(
                analysis_result_version_id=cache_version.id,
                ingest_batch_id=ingest_batch.id,
                camera_id=camera.id,
                stream_session_id=cache_stream_session.id,
                dataset_slug="demo-cache-session-invalid-package",
                source_frame_index=1,
                source_timestamp_ms=0,
                absolute_timestamp=datetime.now(UTC),
                alignment_status="aligned",
                raw_detections=[],
                raw_events=[],
            )
        )
        session.commit()

        write_demo_cache_package(
            tmp_path / "runtime/demo/cache/demo-01",
            camera_slug=camera.slug,
            materialized_from_result_version_slug="stale-demo-cache-version",
            result_relpath="../outside/demo-01.jsonl",
        )

        stream_session = start_stream_session(session, camera.id)
        session.refresh(stream_session)
        auto_job = session.get(AnalysisJob, stream_session.active_analysis_job_id)

        assert stream_session.analysis_state == "starting_analysis"
        assert stream_session.analysis_origin == "auto_startup"
        assert stream_session.active_analysis_job_id is not None
        assert stream_session.active_result_version_id is not None
        assert stream_session.active_result_version_id != cache_version.id
        assert auto_job is not None
        assert auto_job.job_type == "auto_startup"


def test_start_stream_session_queues_auto_startup_for_non_demo_camera_when_fixed_demo_cache_exists(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    from apps.api.analysis.bootstrap import bootstrap_stream_session_analysis

    monkeypatch.setenv("CITYMOT_DEMO_CACHE_ENABLED", "true")
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_CAMERA_IDS", '["demo-01"]')
    monkeypatch.setenv("CITYMOT_RESULTS_ROOT", str(tmp_path / "runtime/demo/results"))
    disable_replay_dataset_startup_reuse(monkeypatch, tmp_path)
    get_settings.cache_clear()
    patch_endless_frame_loader(monkeypatch)
    video_file = tmp_path / "lab-cam-01-non-demo.mp4"
    video_file.write_bytes(b"fake-video")

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="non-demo-node", name="Non Demo Node", node_type="single_machine")
        camera = Camera(
            slug="lab-cam-01",
            name="Lab Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(video_file),
        )
        fixed_cache_version = AnalysisResultVersion(
            slug="lab-cam-01-demo-cache",
            source_type="realtime",
            display_name="Lab Camera 01 Demo Cache",
            is_active=True,
        )
        reusable_version = AnalysisResultVersion(
            slug="realtime-lab-cam-01-session-5",
            source_type="realtime",
            display_name="Realtime Lab Cam 01 Session 5",
            is_active=True,
        )
        session.add_all([edge_node, camera, fixed_cache_version, reusable_version])
        session.flush()

        prior_stream_session = StreamSession(
            camera_id=camera.id,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"resolved_uri": str(video_file)},
            analysis_state="ready_with_overlay",
            analysis_origin="auto_startup",
            active_result_version_id=reusable_version.id,
            active_analysis_job_id=None,
        )
        session.add(prior_stream_session)
        session.flush()

        fixed_cache_batch = ResultIngestBatch(
            analysis_result_version_id=fixed_cache_version.id,
            camera_id=camera.id,
            stream_session_id=prior_stream_session.id,
            dataset_slug="lab-cam-fixed-cache",
            batch_sequence=1,
            payload_checksum="lab-cam-fixed-cache",
            dataset_started_at=datetime.now(UTC),
            frame_count=1,
            status="accepted",
        )
        reusable_batch = ResultIngestBatch(
            analysis_result_version_id=reusable_version.id,
            camera_id=camera.id,
            stream_session_id=prior_stream_session.id,
            dataset_slug="lab-cam-realtime",
            batch_sequence=1,
            payload_checksum="lab-cam-realtime",
            dataset_started_at=datetime.now(UTC),
            frame_count=1,
            status="accepted",
        )
        session.add_all([fixed_cache_batch, reusable_batch])
        session.flush()
        session.add_all(
            [
                FrameResult(
                    analysis_result_version_id=fixed_cache_version.id,
                    ingest_batch_id=fixed_cache_batch.id,
                    camera_id=camera.id,
                    stream_session_id=prior_stream_session.id,
                    dataset_slug="lab-cam-fixed-cache",
                    source_frame_index=1,
                    source_timestamp_ms=0,
                    absolute_timestamp=datetime.now(UTC),
                    alignment_status="aligned",
                    raw_detections=[],
                    raw_events=[],
                ),
                FrameResult(
                    analysis_result_version_id=reusable_version.id,
                    ingest_batch_id=reusable_batch.id,
                    camera_id=camera.id,
                    stream_session_id=prior_stream_session.id,
                    dataset_slug="lab-cam-realtime",
                    source_frame_index=1,
                    source_timestamp_ms=0,
                    absolute_timestamp=datetime.now(UTC),
                    alignment_status="aligned",
                    raw_detections=[],
                    raw_events=[],
                ),
            ]
        )
        session.commit()

        write_demo_cache_package(
            tmp_path / "runtime/demo/cache/lab-cam-01",
            camera_slug=camera.slug,
            materialized_from_result_version_slug="realtime-lab-cam-01-session-1",
        )

        next_stream_session = StreamSession(
            camera_id=camera.id,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"resolved_uri": str(video_file)},
            analysis_state="stopped",
            analysis_origin=None,
            active_result_version_id=None,
            active_analysis_job_id=None,
        )
        session.add(next_stream_session)
        session.commit()

        bootstrap_stream_session_analysis(
            session,
            camera=camera,
            stream_session=next_stream_session,
        )
        session.refresh(next_stream_session)
        auto_job = session.get(AnalysisJob, next_stream_session.active_analysis_job_id)

        assert next_stream_session.analysis_state == "starting_analysis"
        assert next_stream_session.analysis_origin == "auto_startup"
        assert next_stream_session.active_analysis_job_id is not None
        assert next_stream_session.active_result_version_id is not None
        assert next_stream_session.active_result_version_id not in {
            fixed_cache_version.id,
            reusable_version.id,
        }
        assert auto_job is not None
        assert auto_job.job_type == "auto_startup"
        assert auto_job.target_result_version_id == next_stream_session.active_result_version_id
        assert len(session.scalars(select(AnalysisJob)).all()) == 1


def test_start_stream_session_skips_empty_fixed_demo_cache_and_queues_auto_job(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_ENABLED", "true")
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_CAMERA_IDS", '["demo-01"]')
    disable_replay_dataset_startup_reuse(monkeypatch, tmp_path)
    get_settings.cache_clear()
    patch_endless_frame_loader(monkeypatch)
    video_file = tmp_path / "demo-01-empty-cache.mp4"
    video_file.write_bytes(b"fake-video")

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="empty-demo-cache-node", name="Empty Demo Cache Node", node_type="single_machine")
        camera = Camera(
            slug="demo-01",
            name="Demo 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(video_file),
        )
        empty_cache_version = AnalysisResultVersion(
            slug="demo-01-demo-cache",
            source_type="realtime",
            display_name="Demo 01 Demo Cache",
            is_active=True,
        )
        session.add_all([edge_node, camera, empty_cache_version])
        session.commit()

        stream_session = start_stream_session(session, camera.id)
        session.refresh(stream_session)
        auto_job = session.get(AnalysisJob, stream_session.active_analysis_job_id)

        assert stream_session.analysis_state == "starting_analysis"
        assert stream_session.analysis_origin == "auto_startup"
        assert stream_session.active_analysis_job_id is not None
        assert stream_session.active_result_version_id is not None
        assert stream_session.active_result_version_id != empty_cache_version.id
        assert auto_job is not None
        assert auto_job.job_type == "auto_startup"


def test_bootstrap_stream_session_analysis_queues_auto_startup_when_current_monitoring_result_exists(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    from apps.api.analysis.bootstrap import bootstrap_stream_session_analysis

    disable_replay_dataset_startup_reuse(monkeypatch, tmp_path)
    get_settings.cache_clear()

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="reuse-node", name="Reuse Node", node_type="single_machine")
        camera = Camera(
            slug="lab-cam-01",
            name="Lab Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri="runtime/demo/streams/my14cams/2.mp4",
        )
        reusable_version = AnalysisResultVersion(
            slug="realtime-lab-cam-01-session-4",
            source_type="realtime",
            display_name="Realtime Lab Cam 01 Session 4",
            is_active=True,
        )
        session.add_all([edge_node, camera, reusable_version])
        session.flush()

        current_stream_session = StreamSession(
            camera_id=camera.id,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"resolved_uri": "runtime/demo/streams/my14cams/2.mp4"},
            analysis_state="ready_with_overlay",
            analysis_origin="auto_startup",
            active_result_version_id=reusable_version.id,
            active_analysis_job_id=None,
        )
        session.add(current_stream_session)
        session.flush()

        ingest_batch = ResultIngestBatch(
            analysis_result_version_id=reusable_version.id,
            camera_id=camera.id,
            stream_session_id=current_stream_session.id,
            dataset_slug="session-demo-01",
            batch_sequence=1,
            payload_checksum="checksum",
            dataset_started_at=datetime.now(UTC),
            frame_count=1,
            status="accepted",
        )
        session.add(ingest_batch)
        session.flush()
        session.add(
            FrameResult(
                analysis_result_version_id=reusable_version.id,
                ingest_batch_id=ingest_batch.id,
                camera_id=camera.id,
                stream_session_id=current_stream_session.id,
                dataset_slug="session-demo-01",
                source_frame_index=1,
                source_timestamp_ms=0,
                absolute_timestamp=datetime.now(UTC),
                alignment_status="aligned",
                raw_detections=[],
                raw_events=[],
            )
        )
        next_stream_session = StreamSession(
            camera_id=camera.id,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"resolved_uri": "runtime/demo/streams/my14cams/2.mp4"},
            analysis_state="stopped",
            analysis_origin=None,
            active_result_version_id=None,
            active_analysis_job_id=None,
        )
        session.add(next_stream_session)
        session.commit()

        bootstrap_stream_session_analysis(
            session,
            camera=camera,
            stream_session=next_stream_session,
        )
        session.refresh(next_stream_session)
        auto_job = session.get(AnalysisJob, next_stream_session.active_analysis_job_id)

        assert next_stream_session.analysis_state == "starting_analysis"
        assert next_stream_session.analysis_origin == "auto_startup"
        assert next_stream_session.active_analysis_job_id is not None
        assert next_stream_session.active_result_version_id is not None
        assert next_stream_session.active_result_version_id != reusable_version.id
        assert auto_job is not None
        assert auto_job.job_type == "auto_startup"
        assert auto_job.target_result_version_id == next_stream_session.active_result_version_id
        assert len(session.scalars(select(AnalysisJob)).all()) == 1


def test_start_stream_session_queues_auto_startup_job_when_replay_and_demo_cache_are_unavailable(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_ENABLED", "false")
    disable_replay_dataset_startup_reuse(monkeypatch, tmp_path)
    get_settings.cache_clear()
    patch_endless_frame_loader(monkeypatch)
    video_file = tmp_path / "auto-start.mp4"
    video_file.write_bytes(b"fake-video")

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="auto-node", name="Auto Node", node_type="single_machine")
        camera = Camera(
            slug="demo-01",
            name="Demo 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(video_file),
        )
        session.add_all([edge_node, camera])
        session.commit()

        stream_session = start_stream_session(session, camera.id)
        session.refresh(stream_session)
        auto_job = session.get(AnalysisJob, stream_session.active_analysis_job_id)

        assert stream_session.analysis_state == "starting_analysis"
        assert stream_session.analysis_origin == "auto_startup"
        assert stream_session.active_analysis_job_id is not None
        assert stream_session.active_result_version_id is not None
        assert auto_job is not None
        assert auto_job.job_type == "auto_startup"
        assert auto_job.requested_by_user_id is None
        assert auto_job.status == "queued"
        assert auto_job.requested_note == f"auto_startup:{stream_session.id}"


def test_bootstrap_stream_session_analysis_reuses_existing_queued_or_processing_job_for_same_active_session(
    configured_db: str,
) -> None:
    del configured_db
    from apps.api.analysis.bootstrap import bootstrap_stream_session_analysis

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="dedupe-node", name="Dedupe Node", node_type="single_machine")
        camera = Camera(
            slug="lab-cam-03",
            name="Lab Camera 03",
            edge_node=edge_node,
            source_type="file",
            source_uri="runtime/demo/streams/my14cams/4.mp4",
        )
        stream_session = StreamSession(
            camera=camera,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"resolved_uri": "runtime/demo/streams/my14cams/4.mp4"},
            analysis_state="stopped",
            analysis_origin=None,
            active_result_version_id=None,
            active_analysis_job_id=None,
        )
        session.add_all([edge_node, camera, stream_session])
        session.commit()

        bootstrap_stream_session_analysis(
            session,
            camera=camera,
            stream_session=stream_session,
        )
        session.refresh(stream_session)
        first_job_id = stream_session.active_analysis_job_id

        bootstrap_stream_session_analysis(
            session,
            camera=camera,
            stream_session=stream_session,
        )
        session.refresh(stream_session)

        assert stream_session.active_analysis_job_id == first_job_id

        existing_job = session.get(AnalysisJob, first_job_id)
        assert existing_job is not None
        existing_job.status = "processing"
        session.add(existing_job)
        session.commit()

        bootstrap_stream_session_analysis(
            session,
            camera=camera,
            stream_session=stream_session,
        )
        session.refresh(stream_session)

        assert stream_session.active_analysis_job_id == first_job_id
        assert len(session.scalars(select(AnalysisJob).where(AnalysisJob.primary_camera_id == camera.id)).all()) == 1


def test_bootstrap_stream_session_analysis_retry_after_terminal_auto_startup_job_creates_fresh_job(
    configured_db: str,
) -> None:
    del configured_db
    from apps.api.analysis.bootstrap import bootstrap_stream_session_analysis

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="retry-node", name="Retry Node", node_type="single_machine")
        camera = Camera(
            slug="realtime-demo-01",
            name="Realtime Demo 01",
            edge_node=edge_node,
            source_type="file",
            source_uri="runtime/demo/streams/my14cams/5.mp4",
        )
        stream_session = StreamSession(
            camera=camera,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"resolved_uri": "runtime/demo/streams/my14cams/5.mp4"},
            analysis_state="stopped",
            analysis_origin=None,
            active_result_version_id=None,
            active_analysis_job_id=None,
        )
        session.add_all([edge_node, camera, stream_session])
        session.commit()

        bootstrap_stream_session_analysis(
            session,
            camera=camera,
            stream_session=stream_session,
        )
        session.refresh(stream_session)
        first_job = session.get(AnalysisJob, stream_session.active_analysis_job_id)
        assert first_job is not None
        first_version = session.get(AnalysisResultVersion, first_job.target_result_version_id)
        assert first_version is not None

        first_job.status = "failed"
        first_job.failure_reason = "worker crashed"
        first_job.failure_stage = "bootstrap"
        first_job.finished_at = datetime.now(UTC)
        stream_session.analysis_state = "stopped"
        stream_session.analysis_origin = None
        stream_session.active_result_version_id = None
        stream_session.active_analysis_job_id = None
        session.add_all([first_job, stream_session])
        session.commit()

        bootstrap_stream_session_analysis(
            session,
            camera=camera,
            stream_session=stream_session,
        )
        session.refresh(stream_session)
        retry_job = session.get(AnalysisJob, stream_session.active_analysis_job_id)
        assert retry_job is not None
        retry_version = session.get(AnalysisResultVersion, retry_job.target_result_version_id)
        assert retry_version is not None

        assert stream_session.analysis_state == "starting_analysis"
        assert stream_session.analysis_origin == "auto_startup"
        assert retry_job.id != first_job.id
        assert retry_job.status == "queued"
        assert retry_job.requested_note == f"auto_startup:{stream_session.id}"
        assert retry_job.target_result_version_id != first_job.target_result_version_id
        assert retry_version.slug != first_version.slug
        assert stream_session.analysis_failure_stage is None
        assert stream_session.analysis_failure_reason is None
        assert (
            len(
                session.scalars(
                    select(AnalysisJob).where(
                        AnalysisJob.requested_note == retry_job.requested_note
                    )
                ).all()
            )
            == 2
        )


def test_bootstrap_stream_session_analysis_returns_persisted_starting_analysis_for_stale_session_object(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del configured_db
    import apps.api.analysis.bootstrap as bootstrap_module
    import apps.api.analysis.startup_orchestrator as startup_orchestrator_module

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="stale-node", name="Stale Node", node_type="single_machine")
        camera = Camera(
            slug="stale-cam-01",
            name="Stale Cam 01",
            edge_node=edge_node,
            source_type="file",
            source_uri="runtime/demo/streams/my14cams/8.mp4",
        )
        stream_session = StreamSession(
            camera=camera,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"resolved_uri": "runtime/demo/streams/my14cams/8.mp4"},
            analysis_state="stopped",
            analysis_origin=None,
            active_result_version_id=None,
            active_analysis_job_id=None,
        )
        session.add_all([edge_node, camera, stream_session])
        session.commit()
        stream_session_id = stream_session.id
        camera_id = camera.id

    with SessionLocal(expire_on_commit=False) as stale_session:
        stale_camera = stale_session.get(Camera, camera_id)
        stale_stream_session = stale_session.get(StreamSession, stream_session_id)
        assert stale_camera is not None
        assert stale_stream_session is not None
        assert stale_stream_session.analysis_state == "stopped"
        stale_session.commit()
        assert not stale_session.in_transaction()

        with SessionLocal() as writer_session:
            persisted_stream_session = writer_session.get(StreamSession, stream_session_id)
            assert persisted_stream_session is not None
            target_version = AnalysisResultVersion(
                slug="realtime-stale-cam-01-session-1",
                source_type="realtime",
                display_name="Realtime stale-cam-01 session 1",
                is_active=True,
            )
            writer_session.add(target_version)
            writer_session.flush()
            existing_job = AnalysisJob(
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
                requested_note=f"auto_startup:{stream_session_id}",
                progress_percent=0,
                failure_reason=None,
                failure_stage=None,
            )
            writer_session.add(existing_job)
            writer_session.flush()
            persisted_stream_session.analysis_state = "starting_analysis"
            persisted_stream_session.analysis_origin = "auto_startup"
            persisted_stream_session.active_result_version_id = target_version.id
            persisted_stream_session.active_analysis_job_id = existing_job.id
            persisted_stream_session.analysis_failure_stage = None
            persisted_stream_session.analysis_failure_reason = None
            writer_session.add_all([persisted_stream_session, existing_job])
            writer_session.commit()
            expected_job_id = existing_job.id
            expected_result_version_id = target_version.id

        stale_job_creation_calls = {"count": 0}

        def unexpected_auto_startup_job_creation(*args, **kwargs):
            stale_job_creation_calls["count"] += 1
            raise RuntimeError("should not create a new auto-startup job")

        monkeypatch.setattr(
            startup_orchestrator_module,
            "create_auto_startup_analysis_job",
            unexpected_auto_startup_job_creation,
        )

        bootstrap_module.bootstrap_stream_session_analysis(
            stale_session,
            camera=stale_camera,
            stream_session=stale_stream_session,
        )
        assert not stale_session.in_transaction()
        assert stale_job_creation_calls["count"] == 0

    with SessionLocal() as verify_session:
        persisted_stream_session = verify_session.get(StreamSession, stream_session_id)
        assert persisted_stream_session is not None

        assert persisted_stream_session.analysis_state == "starting_analysis"
        assert persisted_stream_session.analysis_origin == "auto_startup"
        assert persisted_stream_session.active_analysis_job_id == expected_job_id
        assert persisted_stream_session.active_result_version_id == expected_result_version_id
        assert persisted_stream_session.analysis_failure_stage is None
        assert persisted_stream_session.analysis_failure_reason is None
        assert (
            len(
                verify_session.scalars(
                    select(AnalysisJob).where(
                        AnalysisJob.requested_note == f"auto_startup:{stream_session_id}"
                    )
                ).all()
            )
            == 1
        )


def test_bootstrap_stream_session_analysis_preserves_bound_session_after_race_failure(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del configured_db
    import apps.api.analysis.bootstrap as bootstrap_module
    import apps.api.analysis.startup_orchestrator as startup_orchestrator_module

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="race-node", name="Race Node", node_type="single_machine")
        camera = Camera(
            slug="race-cam-01",
            name="Race Cam 01",
            edge_node=edge_node,
            source_type="file",
            source_uri="runtime/demo/streams/my14cams/9.mp4",
        )
        stream_session = StreamSession(
            camera=camera,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"resolved_uri": "runtime/demo/streams/my14cams/9.mp4"},
            analysis_state="stopped",
            analysis_origin=None,
            active_result_version_id=None,
            active_analysis_job_id=None,
        )
        session.add_all([edge_node, camera, stream_session])
        session.commit()
        camera_id = camera.id
        stream_session_id = stream_session.id

    with SessionLocal(expire_on_commit=False) as stale_session:
        stale_camera = stale_session.get(Camera, camera_id)
        stale_stream_session = stale_session.get(StreamSession, stream_session_id)
        assert stale_camera is not None
        assert stale_stream_session is not None
        stale_session.commit()
        assert not stale_session.in_transaction()

        def bind_in_other_session_and_fail(*args, **kwargs):
            with SessionLocal() as writer_session:
                persisted_stream_session = writer_session.get(StreamSession, stream_session_id)
                assert persisted_stream_session is not None
                target_version = AnalysisResultVersion(
                    slug="realtime-race-cam-01-session-1",
                    source_type="realtime",
                    display_name="Realtime race-cam-01 session 1",
                    is_active=True,
                )
                writer_session.add(target_version)
                writer_session.flush()
                winning_job = AnalysisJob(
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
                    requested_note=f"auto_startup:{stream_session_id}",
                    progress_percent=0,
                    failure_reason=None,
                    failure_stage=None,
                )
                writer_session.add(winning_job)
                writer_session.flush()
                persisted_stream_session.analysis_state = "starting_analysis"
                persisted_stream_session.analysis_origin = "auto_startup"
                persisted_stream_session.active_result_version_id = target_version.id
                persisted_stream_session.active_analysis_job_id = winning_job.id
                persisted_stream_session.analysis_failure_stage = None
                persisted_stream_session.analysis_failure_reason = None
                writer_session.add_all([persisted_stream_session, winning_job])
                writer_session.commit()
            raise RuntimeError("lost race after another request bound the session")

        monkeypatch.setattr(
            startup_orchestrator_module,
            "create_auto_startup_analysis_job",
            bind_in_other_session_and_fail,
        )
        bootstrap_module.bootstrap_stream_session_analysis(
            stale_session,
            camera=stale_camera,
            stream_session=stale_stream_session,
        )
        assert not stale_session.in_transaction()

    with SessionLocal() as verify_session:
        persisted_stream_session = verify_session.get(StreamSession, stream_session_id)
        assert persisted_stream_session is not None
        winning_job = verify_session.scalar(
            select(AnalysisJob).where(AnalysisJob.requested_note == f"auto_startup:{stream_session_id}")
        )
        assert winning_job is not None

        assert persisted_stream_session.analysis_state == "starting_analysis"
        assert persisted_stream_session.analysis_origin == "auto_startup"
        assert persisted_stream_session.active_analysis_job_id == winning_job.id
        assert persisted_stream_session.active_result_version_id == winning_job.target_result_version_id
        assert persisted_stream_session.analysis_failure_stage is None
        assert persisted_stream_session.analysis_failure_reason is None
        assert (
            len(
                verify_session.scalars(
                    select(AnalysisJob).where(
                        AnalysisJob.requested_note == f"auto_startup:{stream_session_id}"
                    )
                ).all()
            )
            == 1
        )


def test_start_stream_session_marks_video_only_degraded_when_bootstrap_job_creation_fails(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    disable_replay_dataset_startup_reuse(monkeypatch, tmp_path)
    get_settings.cache_clear()
    patch_endless_frame_loader(monkeypatch)
    video_file = tmp_path / "bootstrap-failure.mp4"
    video_file.write_bytes(b"fake-video")
    monkeypatch.setattr(
        "apps.api.analysis.startup_orchestrator.create_auto_startup_analysis_job",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("bootstrap failed")),
    )

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="failure-node", name="Failure Node", node_type="single_machine")
        camera = Camera(
            slug="lab-cam-02",
            name="Lab Camera 02",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(video_file),
        )
        session.add_all([edge_node, camera])
        session.commit()

        stream_session = start_stream_session(session, camera.id)
        session.refresh(stream_session)

        assert stream_session.status == "running"
        assert stream_session.analysis_state == "video_only_degraded"
        assert stream_session.analysis_origin == "bootstrap_failed"
        assert stream_session.active_result_version_id is None
        assert stream_session.active_analysis_job_id is None
        assert stream_session.analysis_failure_stage == "bootstrap"
        assert "bootstrap failed" in (stream_session.analysis_failure_reason or "")


def test_bootstrap_stream_session_analysis_rolls_back_auto_startup_job_when_binding_commit_fails(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del configured_db
    import apps.api.analysis.bootstrap as bootstrap_module
    import apps.api.analysis.startup_orchestrator as startup_orchestrator_module

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="rollback-node", name="Rollback Node", node_type="single_machine")
        camera = Camera(
            slug="rollback-cam-01",
            name="Rollback Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri="runtime/demo/streams/my14cams/6.mp4",
        )
        stream_session = StreamSession(
            camera=camera,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"resolved_uri": "runtime/demo/streams/my14cams/6.mp4"},
            analysis_state="stopped",
            analysis_origin=None,
            active_result_version_id=None,
            active_analysis_job_id=None,
        )
        session.add_all([edge_node, camera, stream_session])
        session.commit()

        original_create_auto_startup_analysis_job = (
            startup_orchestrator_module.create_auto_startup_analysis_job
        )
        original_commit = session.commit
        fail_binding_commit = {"armed": False}

        def create_auto_startup_analysis_job_and_fail_commit(*args, **kwargs):
            job = original_create_auto_startup_analysis_job(*args, **kwargs)
            fail_binding_commit["armed"] = True
            return job

        def flaky_commit() -> None:
            if fail_binding_commit["armed"]:
                fail_binding_commit["armed"] = False
                raise RuntimeError("binding commit failed")
            original_commit()

        monkeypatch.setattr(
            startup_orchestrator_module,
            "create_auto_startup_analysis_job",
            create_auto_startup_analysis_job_and_fail_commit,
        )
        monkeypatch.setattr(session, "commit", flaky_commit)

        stream_session = bootstrap_module.bootstrap_stream_session_analysis(
            session,
            camera=camera,
            stream_session=stream_session,
        )
        session.refresh(stream_session)

        assert stream_session.analysis_state == "video_only_degraded"
        assert stream_session.analysis_origin == "bootstrap_failed"
        assert stream_session.active_result_version_id is None
        assert stream_session.active_analysis_job_id is None
        assert stream_session.analysis_failure_stage == "bootstrap"
        assert "binding commit failed" in (stream_session.analysis_failure_reason or "")
        assert session.scalars(
            select(AnalysisJob).where(AnalysisJob.requested_note == f"auto_startup:{stream_session.id}")
        ).all() == []
        assert session.scalars(
            select(AnalysisResultVersion).where(AnalysisResultVersion.slug.like("realtime-rollback-cam-01%"))
        ).all() == []


def test_start_stream_session_returns_degraded_session_when_auto_startup_creation_hits_real_db_error(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    disable_replay_dataset_startup_reuse(monkeypatch, tmp_path)
    get_settings.cache_clear()
    patch_endless_frame_loader(monkeypatch)
    video_file = tmp_path / "slug-conflict.mp4"
    video_file.write_bytes(b"fake-video")

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="slug-conflict-node", name="Slug Conflict Node", node_type="single_machine")
        camera = Camera(
            slug="demo-01",
            name="Demo 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(video_file),
        )
        conflicting_version = AnalysisResultVersion(
            slug="realtime-demo-01-session-1",
            source_type="realtime",
            display_name="Conflicting Realtime Demo 01 Session 1",
            is_active=True,
        )
        session.add_all([edge_node, camera, conflicting_version])
        session.commit()

        stream_session = start_stream_session(session, camera.id)
        session.refresh(stream_session)

        assert stream_session.status == "running"
        assert stream_session.analysis_state == "video_only_degraded"
        assert stream_session.analysis_origin == "bootstrap_failed"
        assert stream_session.active_result_version_id is None
        assert stream_session.active_analysis_job_id is None
        assert stream_session.analysis_failure_stage == "bootstrap"
        assert "analysis_result_versions.slug" in (stream_session.analysis_failure_reason or "")


def test_bootstrap_stream_session_analysis_uses_length_safe_result_version_slug_for_long_camera_slug(
    configured_db: str,
) -> None:
    del configured_db
    from apps.api.analysis.bootstrap import bootstrap_stream_session_analysis

    long_camera_slug = f"cam-{'x' * 46}"
    assert len(long_camera_slug) == 50

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="long-slug-node", name="Long Slug Node", node_type="single_machine")
        camera = Camera(
            slug=long_camera_slug,
            name="Long Slug Camera",
            edge_node=edge_node,
            source_type="file",
            source_uri="runtime/demo/streams/my14cams/7.mp4",
        )
        stream_session = StreamSession(
            camera=camera,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"resolved_uri": "runtime/demo/streams/my14cams/7.mp4"},
            analysis_state="stopped",
            analysis_origin=None,
            active_result_version_id=None,
            active_analysis_job_id=None,
        )
        session.add_all([edge_node, camera, stream_session])
        session.commit()

        bootstrap_stream_session_analysis(
            session,
            camera=camera,
            stream_session=stream_session,
        )
        session.refresh(stream_session)
        auto_job = session.get(AnalysisJob, stream_session.active_analysis_job_id)
        assert auto_job is not None
        result_version = session.get(AnalysisResultVersion, auto_job.target_result_version_id)
        assert result_version is not None

        assert stream_session.analysis_state == "starting_analysis"
        assert stream_session.analysis_origin == "auto_startup"
        assert len(result_version.slug) <= 64
        assert result_version.slug.startswith("realtime-")
        assert f"session-{stream_session.id}" in result_version.slug


def test_start_repairs_duplicate_active_sessions(configured_db: str, tmp_path: Path) -> None:
    video_file = tmp_path / "demo-01-duplicate-start.mp4"
    video_file.write_bytes(b"fake-video")
    older_started_at = datetime.now(UTC) - timedelta(minutes=2)
    newer_started_at = older_started_at + timedelta(minutes=1)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="repair-node", name="Repair Node", node_type="single_machine")
        camera = Camera(
            slug="repair-cam-01",
            name="Repair Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(video_file),
            status="running",
        )
        session.add_all([edge_node, camera])
        session.flush()
        older_session = StreamSession(
            camera_id=camera.id,
            status="running",
            health_state="healthy",
            reconnect_backoff_seconds=5,
            normalized_source={"source_type": "file", "resolved_uri": str(video_file)},
            started_at=older_started_at,
        )
        newer_session = StreamSession(
            camera_id=camera.id,
            status="degraded",
            health_state="waiting_for_source",
            reconnect_attempts=1,
            reconnect_backoff_seconds=5,
            normalized_source={"source_type": "file", "resolved_uri": str(video_file)},
            last_error="stale duplicate",
            started_at=newer_started_at,
        )
        session.add_all([older_session, newer_session])
        session.commit()

        repaired = start_stream_session(session, camera.id)

        active_sessions = session.scalars(
            select(StreamSession)
            .where(StreamSession.camera_id == camera.id, StreamSession.stopped_at.is_(None))
            .order_by(StreamSession.id.asc())
        ).all()
        stopped_sessions = session.scalars(
            select(StreamSession)
            .where(StreamSession.camera_id == camera.id, StreamSession.stopped_at.is_not(None))
            .order_by(StreamSession.id.asc())
        ).all()

        assert repaired.id == newer_session.id
        assert repaired.id == active_sessions[0].id
        assert len(active_sessions) == 1
        assert active_sessions[0].id == newer_session.id
        assert len(stopped_sessions) == 1
        assert stopped_sessions[0].id == older_session.id


def test_missing_simulated_edge_source_starts_degraded_when_manifest_binding_is_unavailable(
    configured_db: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CITYMOT_SIMULATED_EDGE_ROOT", str(tmp_path / "demo"))
    monkeypatch.setenv(
        "CITYMOT_RESULT_MANIFEST_PATH",
        str(tmp_path / "missing-results-manifest.json"),
    )
    get_settings.cache_clear()

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="demo-node", name="Demo Node", node_type="simulated_edge")
        camera = Camera(
            slug="demo-01",
            name="Demo 01",
            edge_node=edge_node,
            source_type="simulated_edge",
            source_uri="demo-01.mp4",
        )
        session.add_all([edge_node, camera])
        session.commit()

        stream_session = start_stream_session(session, camera.id)

        assert stream_session.status == "degraded"
        assert stream_session.health_state == "waiting_for_source"
        assert stream_session.reconnect_attempts == 1
        assert stream_session.reconnect_backoff_seconds == 5
        assert "demo-01.mp4" in stream_session.last_error
        assert stream_session.normalized_source["source_type"] == "simulated_edge"


def test_simulated_edge_session_prefers_manifest_video_for_mapped_camera(
    configured_db: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    del configured_db
    dataset_root = tmp_path / "result-dataset"
    manifest_path = write_result_manifest(
        dataset_root,
        channels=[
            {
                "camera_slug": "demo-01",
                "video_relpath": "videos/demo-01.mp4",
                "result_relpath": "results/demo-01.jsonl",
                "offset_ms": 0,
            }
        ],
    )
    expected_video_path = dataset_root / "videos/demo-01.mp4"
    expected_video_path.parent.mkdir(parents=True, exist_ok=True)
    expected_video_path.write_bytes(b"video")
    (dataset_root / "results").mkdir(parents=True, exist_ok=True)
    (dataset_root / "results/demo-01.jsonl").write_text("", encoding="utf-8")
    monkeypatch.setenv("CITYMOT_SIMULATED_EDGE_ROOT", str(dataset_root))
    monkeypatch.setenv("CITYMOT_RESULT_MANIFEST_PATH", str(manifest_path))
    get_settings.cache_clear()

    class EndlessFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            while True:
                yield make_frame()

    monkeypatch.setattr(device_adapters, "LazyDataLoader", EndlessFrameLoader)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="manifest-node", name="Manifest Node", node_type="simulated_edge")
        camera = Camera(
            slug="demo-01",
            name="Demo 01",
            edge_node=edge_node,
            source_type="simulated_edge",
            source_uri="wrong/demo-01.mp4",
        )
        session.add_all([edge_node, camera])
        session.commit()

        stream_session = start_stream_session(session, camera.id)

        assert stream_session.status == "running"
        assert stream_session.health_state == "healthy"
        assert stream_session.normalized_source["resolved_uri"] == str(expected_video_path)


def test_existing_simulated_edge_session_repair_updates_persisted_manifest_video_source(
    configured_db: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    del configured_db
    dataset_root = tmp_path / "result-dataset"
    manifest_path = write_result_manifest(
        dataset_root,
        channels=[
            {
                "camera_slug": "demo-01",
                "video_relpath": "videos/demo-01.mp4",
                "result_relpath": "results/demo-01.jsonl",
                "offset_ms": 0,
            }
        ],
    )
    expected_video_path = dataset_root / "videos/demo-01.mp4"
    expected_video_path.parent.mkdir(parents=True, exist_ok=True)
    expected_video_path.write_bytes(b"video")
    (dataset_root / "results").mkdir(parents=True, exist_ok=True)
    (dataset_root / "results/demo-01.jsonl").write_text("", encoding="utf-8")
    monkeypatch.setenv("CITYMOT_SIMULATED_EDGE_ROOT", str(dataset_root))
    monkeypatch.setenv("CITYMOT_RESULT_MANIFEST_PATH", str(manifest_path))
    get_settings.cache_clear()

    class EndlessFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            while True:
                yield make_frame()

    monkeypatch.setattr(device_adapters, "LazyDataLoader", EndlessFrameLoader)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="manifest-node", name="Manifest Node", node_type="simulated_edge")
        camera = Camera(
            slug="demo-01",
            name="Demo 01",
            edge_node=edge_node,
            source_type="simulated_edge",
            source_uri="wrong/demo-01.mp4",
            status="running",
        )
        session.add_all([edge_node, camera])
        session.flush()
        existing_stream_session = StreamSession(
            camera_id=camera.id,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"source_type": "simulated_edge", "resolved_uri": "wrong/demo-01.mp4"},
            started_at=datetime.now(UTC),
        )
        session.add(existing_stream_session)
        session.commit()

        repaired_stream_session = start_stream_session(session, camera.id)

        assert repaired_stream_session.id == existing_stream_session.id
        assert repaired_stream_session.normalized_source["resolved_uri"] == str(expected_video_path)


def test_simulated_edge_session_falls_back_to_camera_source_when_manifest_has_no_channel_mapping(
    configured_db: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    del configured_db
    dataset_root = tmp_path / "result-dataset"
    manifest_path = write_result_manifest(
        dataset_root,
        channels=[
            {
                "camera_slug": "other-camera",
                "video_relpath": "videos/other-camera.mp4",
                "result_relpath": "results/other-camera.jsonl",
                "offset_ms": 0,
            }
        ],
    )
    fallback_video_path = dataset_root / "videos/demo-01.mp4"
    fallback_video_path.parent.mkdir(parents=True, exist_ok=True)
    fallback_video_path.write_bytes(b"video")
    (dataset_root / "videos/other-camera.mp4").write_bytes(b"video")
    (dataset_root / "results").mkdir(parents=True, exist_ok=True)
    (dataset_root / "results/other-camera.jsonl").write_text("", encoding="utf-8")
    monkeypatch.setenv("CITYMOT_SIMULATED_EDGE_ROOT", str(dataset_root))
    monkeypatch.setenv("CITYMOT_RESULT_MANIFEST_PATH", str(manifest_path))
    get_settings.cache_clear()

    class EndlessFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            while True:
                yield make_frame()

    monkeypatch.setattr(device_adapters, "LazyDataLoader", EndlessFrameLoader)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="fallback-node", name="Fallback Node", node_type="simulated_edge")
        camera = Camera(
            slug="demo-01",
            name="Demo 01",
            edge_node=edge_node,
            source_type="simulated_edge",
            source_uri="videos/demo-01.mp4",
        )
        session.add_all([edge_node, camera])
        session.commit()

        stream_session = start_stream_session(session, camera.id)

        assert stream_session.status == "running"
        assert stream_session.health_state == "healthy"
        assert stream_session.normalized_source["resolved_uri"] == str(fallback_video_path)


@pytest.mark.parametrize("unsafe_source_uri", ["/tmp/demo-unsafe.mp4", "../outside/demo-unsafe.mp4"])
def test_unsafe_simulated_edge_source_stays_within_configured_root(
    configured_db: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, unsafe_source_uri: str
) -> None:
    simulated_root = tmp_path / "demo"
    simulated_root.mkdir()
    monkeypatch.setenv("CITYMOT_SIMULATED_EDGE_ROOT", str(simulated_root))
    get_settings.cache_clear()
    case_slug = unsafe_source_uri.replace("/", "-").replace("..", "parent").strip("-")

    with SessionLocal() as session:
        edge_node = EdgeNode(
            slug=f"unsafe-node-{case_slug}",
            name=f"Unsafe Node {case_slug}",
            node_type="simulated_edge",
        )
        camera = Camera(
            slug=f"unsafe-cam-{case_slug}",
            name="Unsafe Camera",
            edge_node=edge_node,
            source_type="simulated_edge",
            source_uri=unsafe_source_uri,
        )
        session.add_all([edge_node, camera])
        session.commit()

        stream_session = start_stream_session(session, camera.id)

        assert stream_session.status == "degraded"
        assert stream_session.health_state == "invalid_source_path"
        assert str(stream_session.normalized_source["resolved_uri"]).startswith(str(simulated_root))
        assert unsafe_source_uri in stream_session.last_error


def test_rtsp_camera_session_normalizes_uri_and_timeout_metadata(
    configured_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CITYMOT_RTSP_CONNECT_TIMEOUT_SECONDS", "17")
    get_settings.cache_clear()

    class EndlessFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            while True:
                yield make_frame()

    monkeypatch.setattr(device_adapters, "LazyDataLoader", EndlessFrameLoader)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="edge-rtsp", name="RTSP Node", node_type="remote_edge")
        camera = Camera(
            slug="rtsp-cam-01",
            name="RTSP Camera 01",
            edge_node=edge_node,
            source_type="rtsp",
            source_uri="  rtsp://camera.example/live/main  ",
        )
        session.add_all([edge_node, camera])
        session.commit()

        stream_session = start_stream_session(session, camera.id)

        assert stream_session.status == "running"
        assert stream_session.health_state == "healthy"
        assert stream_session.reconnect_attempts == 0
        assert stream_session.normalized_source["source_type"] == "rtsp"
        assert stream_session.normalized_source["resolved_uri"] == "rtsp://camera.example/live/main"
        assert stream_session.normalized_source["connect_timeout_seconds"] == 17


def test_rtsp_camera_session_probe_respects_connect_timeout(
    configured_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CITYMOT_RTSP_CONNECT_TIMEOUT_SECONDS", "1")
    monkeypatch.setenv("CITYMOT_STREAM_HEALTH_POLL_INTERVAL_SECONDS", "0.01")
    get_settings.cache_clear()

    class SlowRtspLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            time.sleep(2.0)
            yield make_frame()

    monkeypatch.setattr(device_adapters, "LazyDataLoader", SlowRtspLoader)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="slow-rtsp-node", name="Slow RTSP Node", node_type="remote_edge")
        camera = Camera(
            slug="slow-rtsp-cam-01",
            name="Slow RTSP Camera 01",
            edge_node=edge_node,
            source_type="rtsp",
            source_uri="rtsp://camera.example/live/slow",
        )
        session.add_all([edge_node, camera])
        session.commit()

        started_at = time.monotonic()
        stream_session = start_stream_session(session, camera.id)
        elapsed_seconds = time.monotonic() - started_at

        assert elapsed_seconds < 1.5
        assert stream_session.status == "degraded"
        assert stream_session.health_state == "rtsp_unavailable"
        assert "timed out" in (stream_session.last_error or "")


def test_rtsp_runtime_reuses_inflight_probe_after_timeout_until_probe_finishes(
    configured_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CITYMOT_RTSP_CONNECT_TIMEOUT_SECONDS", "1")
    monkeypatch.setenv("CITYMOT_STREAM_RECONNECT_BACKOFF_SECONDS", "1")
    monkeypatch.setenv("CITYMOT_STREAM_HEALTH_POLL_INTERVAL_SECONDS", "0.01")
    get_settings.cache_clear()

    loader_attempts: list[str] = []
    release_probe = Event()

    class HangingRtspLoader:
        def __init__(self, source: str) -> None:
            loader_attempts.append(source)
            self.source = source

        def __iter__(self):
            release_probe.wait(timeout=5.0)
            if False:
                yield make_frame()

    monkeypatch.setattr(device_adapters, "LazyDataLoader", HangingRtspLoader)

    try:
        with SessionLocal() as session:
            edge_node = EdgeNode(slug="reprobe-rtsp-node", name="Reprobe RTSP Node", node_type="remote_edge")
            camera = Camera(
                slug="reprobe-rtsp-cam-01",
                name="Reprobe RTSP Camera 01",
                edge_node=edge_node,
                source_type="rtsp",
                source_uri="rtsp://camera.example/live/reprobe",
            )
            session.add_all([edge_node, camera])
            session.commit()

            stream_session = start_stream_session(session, camera.id)

            degraded = wait_for_stream_session(
                stream_session.id,
                lambda current: current.status == "degraded" and current.reconnect_attempts >= 2,
                timeout_seconds=3.0,
            )

            assert degraded.health_state == "rtsp_unavailable"
            assert len(loader_attempts) == 1
    finally:
        release_probe.set()


def test_stop_stream_session_preserves_last_failure_reason_and_logs_it(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    simulated_root = tmp_path / "demo"
    monkeypatch.setenv("CITYMOT_SIMULATED_EDGE_ROOT", str(simulated_root))
    monkeypatch.setenv("CITYMOT_STREAM_HEALTH_POLL_INTERVAL_SECONDS", "0.01")
    get_settings.cache_clear()
    warning_messages: list[str] = []

    def capture_warning(message: str, *args: object, **_: object) -> None:
        warning_messages.append(message % args if args else message)

    monkeypatch.setattr(device_runtime.LOGGER, "warning", capture_warning)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="demo-stop-node", name="Demo Stop Node", node_type="simulated_edge")
        camera = Camera(
            slug="demo-stop-cam-01",
            name="Demo Stop Camera 01",
            edge_node=edge_node,
            source_type="simulated_edge",
            source_uri="missing/demo-stop-cam-01.mp4",
        )
        session.add_all([edge_node, camera])
        session.commit()

        started = start_stream_session(session, camera.id)
        failure_reason = started.last_error

        assert started.status == "degraded"
        assert failure_reason is not None

        stopped = stop_stream_session(session, camera.id)
        session.refresh(stopped)
        session.refresh(camera)

        assert stopped.status == "stopped"
        assert stopped.last_error == failure_reason
        assert camera.last_error == failure_reason
        assert any(failure_reason in message for message in warning_messages)


def test_start_stream_session_launches_runtime_and_records_heartbeat(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_STREAM_HEALTH_POLL_INTERVAL_SECONDS", "0.01")
    get_settings.cache_clear()

    class EndlessFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            while True:
                yield make_frame()

    monkeypatch.setattr(device_adapters, "LazyDataLoader", EndlessFrameLoader)

    video_file = tmp_path / "runtime-heartbeat.mp4"
    video_file.write_bytes(b"fake-video")

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="runtime-node", name="Runtime Node", node_type="single_machine")
        camera = Camera(
            slug="runtime-cam-01",
            name="Runtime Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(video_file),
        )
        session.add_all([edge_node, camera])
        session.commit()

        started = start_stream_session(session, camera.id)

        first_heartbeat = wait_for_stream_session(
            started.id,
            lambda current: current.last_heartbeat_at is not None,
        )
        updated_heartbeat = wait_for_stream_session(
            started.id,
            lambda current: (
                current.last_heartbeat_at is not None
                and first_heartbeat.last_heartbeat_at is not None
                and current.last_heartbeat_at > first_heartbeat.last_heartbeat_at
            ),
        )

        assert started.id == first_heartbeat.id
        assert first_heartbeat.status == "running"
        assert first_heartbeat.health_state == "healthy"
        assert first_heartbeat.reconnect_attempts == 0
        assert first_heartbeat.last_error is None
        assert updated_heartbeat.last_heartbeat_at is not None
        assert get_ingestion_runtime_manager().has_active_session(camera.id)


def test_app_startup_recovers_active_runtime_sessions_from_database(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    monkeypatch.setenv("CITYMOT_STREAM_HEALTH_POLL_INTERVAL_SECONDS", "0.01")
    get_settings.cache_clear()
    patch_endless_frame_loader(monkeypatch)

    video_file = tmp_path / "startup-recovery.mp4"
    video_file.write_bytes(b"fake-video")

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="startup-node", name="Startup Node", node_type="single_machine")
        camera = Camera(
            slug="startup-cam-01",
            name="Startup Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(video_file),
            status="running",
        )
        stream_session = StreamSession(
            camera=camera,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={
                "source_type": "file",
                "resolved_uri": str(video_file),
                "health_state": "healthy",
                "last_error": None,
            },
            started_at=datetime.now(UTC) - timedelta(seconds=1),
        )
        session.add_all([edge_node, camera, stream_session])
        session.commit()
        camera_id = camera.id
        stale_stream_session_id = stream_session.id

    assert not get_ingestion_runtime_manager().has_active_session(camera_id)

    with TestClient(create_app()):
        stale_session = wait_for_stream_session(
            stale_stream_session_id,
            lambda current: current.stopped_at is not None and current.status == "stopped",
            timeout_seconds=2.0,
        )
        deadline = time.monotonic() + 2.0
        recovered: StreamSession | None = None
        while time.monotonic() < deadline:
            with SessionLocal() as session:
                recovered = session.scalar(
                    select(StreamSession)
                    .where(
                        StreamSession.camera_id == camera_id,
                        StreamSession.id != stale_stream_session_id,
                        StreamSession.stopped_at.is_(None),
                    )
                    .order_by(StreamSession.id.desc())
                )
                if recovered is not None and recovered.last_heartbeat_at is not None:
                    break
            time.sleep(0.01)

        assert recovered is not None
        assert get_ingestion_runtime_manager().has_active_session(camera_id)
        assert stale_session.id == stale_stream_session_id
        assert recovered.id != stale_stream_session_id
        assert recovered.status == "running"
        assert recovered.health_state == "healthy"


def test_runtime_updates_reconnect_state_when_a_started_source_runs_dry(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_STREAM_HEALTH_POLL_INTERVAL_SECONDS", "0.01")
    get_settings.cache_clear()

    open_counts: dict[str, int] = {}

    class FlakyLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            open_counts[self.source] = open_counts.get(self.source, 0) + 1
            if open_counts[self.source] == 1:
                yield make_frame()
                return
            if False:
                yield make_frame()

    monkeypatch.setattr(device_adapters, "LazyDataLoader", FlakyLoader)

    video_file = tmp_path / "runtime-flaky.mp4"
    video_file.write_bytes(b"fake-video")

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="flaky-node", name="Flaky Node", node_type="single_machine")
        camera = Camera(
            slug="flaky-cam-01",
            name="Flaky Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(video_file),
        )
        session.add_all([edge_node, camera])
        session.commit()

        started = start_stream_session(session, camera.id)

        degraded = wait_for_stream_session(
            started.id,
            lambda current: current.status == "degraded" and current.reconnect_attempts >= 1,
            timeout_seconds=2.0,
        )

        assert degraded.health_state in {"stream_exhausted", "source_unavailable"}
        assert degraded.last_error is not None
        assert get_ingestion_runtime_manager().has_active_session(camera.id)


def test_runtime_waits_for_reconnect_backoff_between_probe_attempts(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_STREAM_HEALTH_POLL_INTERVAL_SECONDS", "0.01")
    monkeypatch.setenv("CITYMOT_STREAM_RECONNECT_BACKOFF_SECONDS", "1")
    get_settings.cache_clear()

    probe_started_at: list[float] = []

    class NoFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            probe_started_at.append(time.monotonic())
            if False:
                yield make_frame()

    monkeypatch.setattr(device_adapters, "LazyDataLoader", NoFrameLoader)

    video_file = tmp_path / "runtime-backoff.mp4"
    video_file.write_bytes(b"fake-video")

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="backoff-node", name="Backoff Node", node_type="single_machine")
        camera = Camera(
            slug="backoff-cam-01",
            name="Backoff Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(video_file),
        )
        session.add_all([edge_node, camera])
        session.commit()

        started = start_stream_session(session, camera.id)
        retried = wait_for_stream_session(
            started.id,
            lambda current: current.status == "degraded" and current.reconnect_attempts >= 2,
            timeout_seconds=3.0,
        )

        assert retried.status == "degraded"
        assert len(probe_started_at) >= 2
        assert probe_started_at[1] - probe_started_at[0] >= 0.9


def test_stop_stream_session_marks_latest_running_session_stopped(
    configured_db: str, tmp_path: Path
) -> None:
    video_file = tmp_path / "demo-02.mp4"
    video_file.write_bytes(b"fake-video")

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="lab-node-stop", name="Lab Node Stop", node_type="single_machine")
        camera = Camera(
            slug="lab-cam-02",
            name="Lab Camera 02",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(video_file),
        )
        session.add_all([edge_node, camera])
        session.commit()

        started = start_stream_session(session, camera.id)
        stopped = stop_stream_session(session, camera.id)

        assert started.id == stopped.id
        assert stopped.status == "stopped"
        assert stopped.stopped_at is not None
        persisted = session.scalar(select(StreamSession).where(StreamSession.id == stopped.id))
        assert persisted is not None
        assert persisted.status == "stopped"
        assert session.scalar(select(Camera.status).where(Camera.id == camera.id)) == "stopped"


def test_stop_stream_session_closes_all_duplicate_active_rows(configured_db: str, tmp_path: Path) -> None:
    video_file = tmp_path / "demo-02-duplicate-stop.mp4"
    video_file.write_bytes(b"fake-video")
    older_started_at = datetime.now(UTC) - timedelta(minutes=2)
    newer_started_at = older_started_at + timedelta(minutes=1)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="stop-repair-node", name="Stop Repair Node", node_type="single_machine")
        camera = Camera(
            slug="stop-repair-cam-01",
            name="Stop Repair Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(video_file),
            status="running",
        )
        session.add_all([edge_node, camera])
        session.flush()
        older_session = StreamSession(
            camera_id=camera.id,
            status="running",
            health_state="healthy",
            reconnect_backoff_seconds=5,
            normalized_source={"source_type": "file", "resolved_uri": str(video_file)},
            started_at=older_started_at,
        )
        newer_session = StreamSession(
            camera_id=camera.id,
            status="degraded",
            health_state="waiting_for_source",
            reconnect_attempts=1,
            reconnect_backoff_seconds=5,
            normalized_source={"source_type": "file", "resolved_uri": str(video_file)},
            last_error="stale duplicate",
            started_at=newer_started_at,
        )
        session.add_all([older_session, newer_session])
        session.commit()

        stopped = stop_stream_session(session, camera.id)

        active_sessions = session.scalars(
            select(StreamSession).where(StreamSession.camera_id == camera.id, StreamSession.stopped_at.is_(None))
        ).all()
        all_sessions = session.scalars(
            select(StreamSession).where(StreamSession.camera_id == camera.id).order_by(StreamSession.id.asc())
        ).all()

        assert stopped.id == newer_session.id
        assert active_sessions == []
        assert len(all_sessions) == 2
        assert all(stream_session.status == "stopped" for stream_session in all_sessions)
        assert all(stream_session.stopped_at is not None for stream_session in all_sessions)
        assert {stream_session.id for stream_session in all_sessions} == {older_session.id, newer_session.id}
        assert session.scalar(select(Camera.status).where(Camera.id == camera.id)) == "stopped"


def test_stop_stream_session_stops_the_runtime_handle(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_STREAM_HEALTH_POLL_INTERVAL_SECONDS", "0.01")
    get_settings.cache_clear()

    class EndlessFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            while True:
                yield make_frame()

    monkeypatch.setattr(device_adapters, "LazyDataLoader", EndlessFrameLoader)

    video_file = tmp_path / "runtime-stop.mp4"
    video_file.write_bytes(b"fake-video")

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="stop-node", name="Stop Node", node_type="single_machine")
        camera = Camera(
            slug="stop-cam-runtime",
            name="Stop Runtime Camera",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(video_file),
        )
        session.add_all([edge_node, camera])
        session.commit()

        started = start_stream_session(session, camera.id)
        wait_for_stream_session(started.id, lambda current: current.last_heartbeat_at is not None)

        stopped = stop_stream_session(session, camera.id)
        persisted = wait_for_stream_session(
            stopped.id,
            lambda current: current.status == "stopped" and current.stopped_at is not None,
        )

        assert stopped.id == persisted.id
        assert persisted.status == "stopped"
        assert persisted.stopped_at is not None
        assert not get_ingestion_runtime_manager().has_active_session(camera.id)
