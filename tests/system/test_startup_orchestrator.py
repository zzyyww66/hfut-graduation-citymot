from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import cv2
import numpy as np
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select

from apps.api.analysis import runner as analysis_runner
from apps.api.analysis import worker as analysis_worker
from apps.api.analysis.binding_service import sync_stream_session_analysis_binding
from apps.api.analysis.service import create_auto_startup_analysis_job
from apps.api.analysis.worker import run_analysis_queue_once
from apps.api.db.models import (
    AnalysisJob,
    AnalysisResultVersion,
    Camera,
    EdgeNode,
    RecordingSegment,
    StreamSession,
)
from apps.api.db.session import SessionLocal, configure_session_local
from apps.api.devices import adapters as device_adapters
from apps.api.devices.runtime import reset_ingestion_runtime_manager
from apps.api.devices.session_service import start_stream_session
from apps.api.media.live_session_provider import get_live_session_media_provider
from apps.api.settings import get_settings
from tests.system.test_stream_sessions import write_demo_cache_package


def _make_frame() -> np.ndarray:
    return np.zeros((8, 8, 3), dtype=np.uint8)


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


def _write_segment_frames(
    segment_dir: Path,
    *,
    camera_id: int,
    stream_session_id: int,
    segment_index: int,
    start_timestamp: datetime,
    end_timestamp: datetime,
    status: str,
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


def _patch_endless_frame_loader(monkeypatch: pytest.MonkeyPatch) -> None:
    class EndlessFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            while True:
                yield _make_frame()

    monkeypatch.setattr(device_adapters, "LazyDataLoader", EndlessFrameLoader)


def _write_replay_dataset_manifest(root: Path, *, camera_slug: str) -> Path:
    manifest_path = root / "manifest.json"
    videos_root = root / "videos"
    results_root = root / "results"
    videos_root.mkdir(parents=True, exist_ok=True)
    results_root.mkdir(parents=True, exist_ok=True)
    (videos_root / f"{camera_slug}.mp4").write_bytes(b"fake-video")
    (results_root / f"{camera_slug}.jsonl").write_text(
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
    manifest_path.write_text(
        json.dumps(
            {
                "dataset_slug": "city-demo-14",
                "dataset_start_at": "2026-04-06T08:00:00Z",
                "channels": [
                    {
                        "camera_slug": camera_slug,
                        "video_relpath": f"videos/{camera_slug}.mp4",
                        "result_relpath": f"results/{camera_slug}.jsonl",
                        "offset_ms": 0,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    return manifest_path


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
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase8_startup_orchestrator.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    command.upgrade(Config("alembic.ini"), "head")
    configure_session_local(database_url)
    return database_url


def test_demo_camera_prefers_replay_dataset_reuse_over_auto_startup_job(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    manifest_path = _write_replay_dataset_manifest(tmp_path / "runtime/demo/results", camera_slug="demo-01")
    monkeypatch.setenv("CITYMOT_RESULT_MANIFEST_PATH", str(manifest_path))
    _patch_endless_frame_loader(monkeypatch)
    video_file = tmp_path / "demo-01-source.mp4"
    video_file.write_bytes(b"fake-video")

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="replay-node", name="Replay Node", node_type="single_machine")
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

        assert stream_session.analysis_state == "ready_with_overlay"
        assert stream_session.analysis_origin == "replay_dataset"
        assert stream_session.active_analysis_job_id is None
        assert stream_session.active_result_version_id is not None
        assert session.scalars(select(AnalysisJob)).all() == []


def test_replay_dataset_reuse_takes_priority_over_demo_cache(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    manifest_path = _write_replay_dataset_manifest(tmp_path / "runtime/demo/results", camera_slug="demo-01")
    monkeypatch.setenv("CITYMOT_RESULT_MANIFEST_PATH", str(manifest_path))
    monkeypatch.setenv("CITYMOT_RESULTS_ROOT", str(tmp_path / "runtime/demo/results"))
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_ENABLED", "true")
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_CAMERA_IDS", '["demo-01"]')
    _patch_endless_frame_loader(monkeypatch)
    video_file = tmp_path / "demo-01-priority.mp4"
    video_file.write_bytes(b"fake-video")

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="priority-node", name="Priority Node", node_type="single_machine")
        camera = Camera(
            slug="demo-01",
            name="Demo 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(video_file),
        )
        demo_cache_version = AnalysisResultVersion(
            slug="demo-01-demo-cache",
            source_type="realtime",
            display_name="Demo 01 Demo Cache",
            is_active=True,
        )
        session.add_all([edge_node, camera, demo_cache_version])
        session.flush()

        stopped_session = StreamSession(
            camera_id=camera.id,
            status="stopped",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"resolved_uri": str(video_file)},
            analysis_state="ready_with_overlay",
            analysis_origin="demo_fixed_camera",
            active_result_version_id=demo_cache_version.id,
            active_analysis_job_id=None,
            stopped_at=datetime.now(UTC),
        )
        session.add(stopped_session)
        session.commit()

        write_demo_cache_package(
            tmp_path / "runtime/demo/cache/demo-01",
            camera_slug=camera.slug,
            materialized_from_result_version_slug=demo_cache_version.slug,
        )

        stream_session = start_stream_session(session, camera.id)
        session.refresh(stream_session)

        assert stream_session.analysis_state == "ready_with_overlay"
        assert stream_session.analysis_origin == "replay_dataset"
        assert stream_session.active_analysis_job_id is None
        assert stream_session.active_result_version_id is not None
        assert stream_session.active_result_version_id != demo_cache_version.id
        assert session.scalars(select(AnalysisJob)).all() == []


def test_auto_startup_runner_does_not_call_history_provider_for_live_session(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del configured_db
    history_provider_called = {"value": False}
    live_runner_calls: list[int] = []

    def boom_history_provider():
        history_provider_called["value"] = True
        raise AssertionError("history provider should not be used for auto_startup")

    def fake_run_live_startup_analysis_job(
        *,
        db,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int,
        target_result_version_id: int,
        analysis_job_run_id: int | None = None,
    ):
        del db, target_result_version_id, analysis_job_run_id
        live_runner_calls.append(stream_session_id)
        return [
            analysis_runner.ReanalysisBatch(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                dataset_slug=f"live-{camera_slug}",
                dataset_started_at=datetime(2026, 4, 6, 8, 0, tzinfo=UTC),
                batch_sequence=1,
                frames=[
                    analysis_runner.ReanalysisFrameRecord(
                        frame_index=1,
                        frame_timestamp_ms=0,
                        detections=[],
                        tracks=[],
                        track_points=[],
                        events=[],
                    )
                ],
            )
        ]

    monkeypatch.setattr(analysis_runner, "get_history_media_provider", boom_history_provider)
    monkeypatch.setattr(analysis_runner, "run_live_startup_analysis_job", fake_run_live_startup_analysis_job)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="live-node", name="Live Node", node_type="single_machine")
        camera = Camera(
            slug="live-cam-01",
            name="Live Cam 01",
            edge_node=edge_node,
            source_type="file",
            source_uri="live-cam-01.mp4",
        )
        stream_session = StreamSession(
            camera=camera,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={
                "source_type": "file",
                "resolved_uri": "live-cam-01.mp4",
                "health_state": "healthy",
                "last_error": None,
            },
        )
        session.add_all([edge_node, camera, stream_session])
        session.flush()

        auto_job_read = create_auto_startup_analysis_job(
            session,
            camera_id=camera.id,
            camera_slug=camera.slug,
            stream_session_id=stream_session.id,
        )
        auto_job = session.get(AnalysisJob, auto_job_read.id)
        assert auto_job is not None
        sync_stream_session_analysis_binding(
            session,
            stream_session=stream_session,
            active_result_version_id=auto_job.target_result_version_id,
            active_analysis_job_id=auto_job.id,
            binding_source="auto_startup",
            binding_status="starting_analysis",
            failure_stage=None,
            failure_reason=None,
        )
        session.commit()
        stream_session_id = stream_session.id
        auto_job_id = auto_job.id

    assert run_analysis_queue_once(worker_id="startup-orchestrator-test-worker") == 1

    with SessionLocal() as session:
        refreshed_job = session.get(AnalysisJob, auto_job_id)
        refreshed_session = session.get(StreamSession, stream_session_id)
        assert refreshed_job is not None
        assert refreshed_session is not None
        assert refreshed_job.status == "succeeded"
        assert refreshed_session.analysis_state == "ready_with_overlay"
        assert refreshed_session.analysis_origin == "auto_startup"

    assert history_provider_called["value"] is False
    assert live_runner_calls == [stream_session_id]


def test_auto_startup_worker_ingest_disables_live_rebind_for_realtime_batches(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del configured_db
    captured_payloads = []
    original_ingest_result_batch = analysis_worker.ingest_result_batch

    def fake_run_live_startup_analysis_job(
        *,
        db,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int,
        target_result_version_id: int,
        analysis_job_run_id: int | None = None,
    ):
        del db, target_result_version_id, analysis_job_run_id
        return [
            analysis_runner.ReanalysisBatch(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                dataset_slug=f"live-{camera_slug}",
                dataset_started_at=datetime(2026, 4, 6, 8, 0, tzinfo=UTC),
                batch_sequence=1,
                frames=[
                    analysis_runner.ReanalysisFrameRecord(
                        frame_index=1,
                        frame_timestamp_ms=0,
                        detections=[],
                        tracks=[],
                        track_points=[],
                        events=[],
                    )
                ],
            )
        ]

    def capture_ingest_result_batch(db, payload):
        captured_payloads.append(payload.model_copy(deep=True))
        return original_ingest_result_batch(db, payload)

    monkeypatch.setattr(analysis_runner, "run_live_startup_analysis_job", fake_run_live_startup_analysis_job)
    monkeypatch.setattr(analysis_worker, "ingest_result_batch", capture_ingest_result_batch)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="capture-node", name="Capture Node", node_type="single_machine")
        camera = Camera(
            slug="capture-cam-01",
            name="Capture Cam 01",
            edge_node=edge_node,
            source_type="file",
            source_uri="capture-cam-01.mp4",
        )
        stream_session = StreamSession(
            camera=camera,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={
                "source_type": "file",
                "resolved_uri": "capture-cam-01.mp4",
                "health_state": "healthy",
                "last_error": None,
            },
        )
        session.add_all([edge_node, camera, stream_session])
        session.flush()

        auto_job_read = create_auto_startup_analysis_job(
            session,
            camera_id=camera.id,
            camera_slug=camera.slug,
            stream_session_id=stream_session.id,
        )
        auto_job = session.get(AnalysisJob, auto_job_read.id)
        assert auto_job is not None
        sync_stream_session_analysis_binding(
            session,
            stream_session=stream_session,
            active_result_version_id=auto_job.target_result_version_id,
            active_analysis_job_id=auto_job.id,
            binding_source="auto_startup",
            binding_status="starting_analysis",
            failure_stage=None,
            failure_reason=None,
        )
        session.commit()

    assert run_analysis_queue_once(worker_id="startup-orchestrator-ingest-flag-test-worker") == 1
    assert len(captured_payloads) == 1
    assert captured_payloads[0].result_source_type == "realtime"
    assert captured_payloads[0].rebind_live_realtime_overlay is False


def test_live_session_provider_materializes_file_backed_session_without_finalized_segments(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    get_settings.cache_clear()

    source_path = tmp_path / "live-file-cam-01.mp4"
    _write_source_video(source_path, fps=12.0, frame_count=36)
    started_at = datetime.now(UTC) - timedelta(seconds=5)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="file-live-node", name="File Live Node", node_type="single_machine")
        camera = Camera(
            slug="live-file-cam-01",
            name="Live File Cam 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(source_path),
        )
        stream_session = StreamSession(
            camera=camera,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"source_type": "file", "resolved_uri": str(source_path)},
            started_at=started_at,
            last_heartbeat_at=started_at + timedelta(seconds=1),
        )
        session.add_all([edge_node, camera, stream_session])
        session.commit()

        media_window = get_live_session_media_provider().materialize_session_window(
            session,
            camera_id=camera.id,
            camera_slug=camera.slug,
            stream_session_id=stream_session.id,
        )

    assert media_window.playlist_path.exists()
    assert media_window.playlist_path.read_text(encoding="utf-8").startswith("#EXTM3U")
    assert media_window.media_start_at >= started_at
    assert media_window.latest_segment_end is not None
    assert media_window.latest_segment_end > media_window.media_start_at


def test_live_session_provider_materializes_recorder_backed_writing_segment(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    get_settings.cache_clear()

    started_at = datetime(2026, 4, 6, 8, 0, tzinfo=UTC)
    segment_start = started_at + timedelta(seconds=1)
    segment_end = segment_start + timedelta(seconds=2)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="rtsp-live-node", name="RTSP Live Node", node_type="single_machine")
        camera = Camera(
            slug="live-rtsp-cam-01",
            name="Live RTSP Cam 01",
            edge_node=edge_node,
            source_type="rtsp",
            source_uri="rtsp://example.test/live",
        )
        stream_session = StreamSession(
            camera=camera,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"source_type": "rtsp", "resolved_uri": "rtsp://example.test/live"},
            started_at=started_at,
            last_heartbeat_at=segment_end,
        )
        session.add_all([edge_node, camera, stream_session])
        session.flush()

        segment_dir = (
            tmp_path
            / "recordings"
            / camera.slug
            / segment_start.strftime("%Y/%m/%d/%H")
            / str(stream_session.id)
            / "segment-000000"
        )
        _write_segment_frames(
            segment_dir,
            camera_id=camera.id,
            stream_session_id=stream_session.id,
            segment_index=0,
            start_timestamp=segment_start,
            end_timestamp=segment_end,
            status="writing",
            frame_count=4,
            fps=2.0,
        )
        session.add(
            RecordingSegment(
                camera_id=camera.id,
                stream_session_id=stream_session.id,
                segment_index=0,
                start_timestamp=segment_start,
                end_timestamp=segment_end,
                local_path=str(segment_dir),
                container="jpeg_sequence",
                codec="jpeg",
                fps=2.0,
                frame_count=4,
                duration_seconds=2.0,
                status="writing",
                integrity_flag="ok",
            )
        )
        session.commit()

        media_window = get_live_session_media_provider().materialize_session_window(
            session,
            camera_id=camera.id,
            camera_slug=camera.slug,
            stream_session_id=stream_session.id,
        )

    assert media_window.playlist_path.exists()
    assert media_window.playlist_path.read_text(encoding="utf-8").startswith("#EXTM3U")
    assert media_window.media_start_at >= started_at
    assert media_window.latest_segment_end == segment_end
