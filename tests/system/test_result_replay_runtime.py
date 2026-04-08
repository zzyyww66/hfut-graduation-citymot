import json
import threading
import time
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select

from apps.api.analysis.binding_service import resolve_stream_analysis_binding
from apps.api.db.models import Camera, EdgeNode, FrameResult, RecordingSegment, StreamSession
from apps.api.db.session import SessionLocal, configure_session_local
from apps.api.devices import adapters as device_adapters
from apps.api.devices.runtime import get_ingestion_runtime_manager, reset_ingestion_runtime_manager
from apps.api.devices.session_service import start_stream_session, stop_stream_session
from apps.api.main import create_app
from apps.api.results.publisher import build_result_ingest_publisher
from apps.api.results.schemas import ResultFrameIngest, ResultIngestBatchCreate
from apps.api.results.runtime import ReplayDatasetCoordinator, StructuredResultReplayer
from apps.api.settings import get_settings


def make_frame() -> np.ndarray:
    return np.zeros((8, 8, 3), dtype=np.uint8)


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
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase5_result_runtime.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    monkeypatch.setenv("CITYMOT_EDGE_INGEST_TOKEN", "phase5-edge-token")
    monkeypatch.setenv("CITYMOT_STREAM_HEALTH_POLL_INTERVAL_SECONDS", "0.01")
    command.upgrade(Config("alembic.ini"), "head")
    configure_session_local(database_url)
    return database_url


def write_manifest(root: Path) -> Path:
    (root / "videos").mkdir(parents=True, exist_ok=True)
    (root / "results").mkdir(parents=True, exist_ok=True)
    (root / "videos/demo-01.mp4").write_bytes(b"video")
    (root / "videos/demo-02.mp4").write_bytes(b"video")
    manifest_path = root / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "dataset_slug": "phase8-demo14-boxmot-baseline",
                "dataset_start_at": "2026-03-30T08:00:00Z",
                "channels": [
                    {
                        "camera_slug": "demo-01",
                        "video_relpath": "videos/demo-01.mp4",
                        "result_relpath": "results/demo-01.jsonl",
                        "offset_ms": 0,
                    },
                    {
                        "camera_slug": "demo-02",
                        "video_relpath": "videos/demo-02.mp4",
                        "result_relpath": "results/demo-02.jsonl",
                        "offset_ms": 100,
                        "fps": 10.0,
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    (root / "results/demo-01.jsonl").write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "frame_index": 1,
                        "frame_timestamp_ms": 40,
                        "detections": [{"bbox": [10, 20, 30, 40], "score": 0.9, "class_id": 0}],
                        "tracks": [{"track_id": 7, "bbox": [10, 20, 30, 40], "score": 0.88, "class_id": 0}],
                        "track_points": [{"track_id": 7, "anchor_x": 20.0, "anchor_y": 40.0}],
                        "events": [],
                    }
                ),
                json.dumps(
                    {
                        "frame_index": 2,
                        "frame_timestamp_ms": 1000,
                        "detections": [{"bbox": [14, 24, 34, 44], "score": 0.87, "class_id": 0}],
                        "tracks": [{"track_id": 7, "bbox": [14, 24, 34, 44], "score": 0.84, "class_id": 0}],
                        "track_points": [{"track_id": 7, "anchor_x": 24.0, "anchor_y": 44.0}],
                        "events": [],
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (root / "results/demo-02.jsonl").write_text(
        json.dumps(
            {
                "frame_index": 5,
                "detections": [{"bbox": [12, 22, 32, 42], "score": 0.91, "class_id": 0}],
                "tracks": [{"track_id": 9, "bbox": [12, 22, 32, 42], "score": 0.89, "class_id": 0}],
                "track_points": [{"track_id": 9, "anchor_x": 22.0, "anchor_y": 42.0}],
                "events": [],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    return manifest_path


def install_local_publisher(monkeypatch: pytest.MonkeyPatch) -> None:
    def build_local_publisher(**kwargs):
        return build_result_ingest_publisher(app=create_app(), **kwargs)

    monkeypatch.setattr("apps.api.devices.runtime.build_result_ingest_publisher", build_local_publisher)


def wait_for_frame_results(camera_id: int, *, expected_count: int, timeout_seconds: float = 5.0) -> list[FrameResult]:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        with SessionLocal() as session:
            rows = session.scalars(
                select(FrameResult)
                .where(FrameResult.camera_id == camera_id)
                .order_by(FrameResult.source_frame_index.asc(), FrameResult.id.asc())
            ).all()
            if len(rows) >= expected_count:
                return rows
        time.sleep(0.01)
    raise AssertionError(f"Timed out waiting for {expected_count} frame results for camera {camera_id}")


def wait_for_result_snapshot(camera_id: int, predicate, *, timeout_seconds: float = 5.0):
    deadline = time.monotonic() + timeout_seconds
    manager = get_ingestion_runtime_manager()
    last_seen = manager.get_result_snapshot(camera_id)
    while time.monotonic() < deadline:
        snapshot = manager.get_result_snapshot(camera_id)
        last_seen = snapshot
        if predicate(snapshot):
            return snapshot
        time.sleep(0.01)
    raise AssertionError(f"Timed out waiting for result snapshot for camera {camera_id}: {last_seen!r}")


def test_simulated_edge_sessions_replay_through_authenticated_ingest_api_with_shared_clock(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    manifest_path = write_manifest(tmp_path / "result-dataset")
    monkeypatch.setenv("CITYMOT_SIMULATED_EDGE_ROOT", str(manifest_path.parent))
    monkeypatch.setenv("CITYMOT_RESULT_MANIFEST_PATH", str(manifest_path))
    monkeypatch.setenv("CITYMOT_RESULT_REPLAY_TICK_SECONDS", "0.01")
    monkeypatch.setenv("CITYMOT_RESULT_REPLAY_BATCH_SIZE", "1")
    get_settings.cache_clear()
    install_local_publisher(monkeypatch)

    class EndlessFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            while True:
                yield make_frame()

    monkeypatch.setattr(device_adapters, "LazyDataLoader", EndlessFrameLoader)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="result-node", name="Result Node", node_type="simulated_edge")
        camera_one = Camera(
            slug="demo-01",
            name="Demo Camera 01",
            edge_node=edge_node,
            source_type="simulated_edge",
            source_uri="videos/demo-01.mp4",
        )
        camera_two = Camera(
            slug="demo-02",
            name="Demo Camera 02",
            edge_node=edge_node,
            source_type="simulated_edge",
            source_uri="videos/demo-02.mp4",
        )
        session.add_all([edge_node, camera_one, camera_two])
        session.commit()
        camera_one_id = camera_one.id
        camera_two_id = camera_two.id

        start_stream_session(session, camera_one_id)
        first_rows = wait_for_frame_results(camera_one_id, expected_count=1)

        time.sleep(0.45)
        started_second_at = time.monotonic()
        start_stream_session(session, camera_two_id)
        second_rows = wait_for_frame_results(camera_two_id, expected_count=1, timeout_seconds=0.3)
        elapsed_after_second_start = time.monotonic() - started_second_at

        first_snapshot = wait_for_result_snapshot(
            camera_one_id,
            lambda current: current is not None and (current.latest_batch_sequence or 0) >= 1,
        )
        second_snapshot = wait_for_result_snapshot(
            camera_two_id,
            lambda current: current is not None and (current.latest_batch_sequence or 0) >= 1,
        )

        stop_stream_session(session, camera_one_id)
        stop_stream_session(session, camera_two_id)

    with SessionLocal() as session:
        first_segments = session.scalars(
            select(RecordingSegment)
            .where(RecordingSegment.camera_id == camera_one_id)
            .order_by(RecordingSegment.segment_index.asc(), RecordingSegment.id.asc())
        ).all()
        second_segments = session.scalars(
            select(RecordingSegment)
            .where(RecordingSegment.camera_id == camera_two_id)
            .order_by(RecordingSegment.segment_index.asc(), RecordingSegment.id.asc())
        ).all()

    assert elapsed_after_second_start < 0.3
    assert first_rows[0].absolute_timestamp.replace(tzinfo=UTC) == datetime(2026, 3, 30, 8, 0, 0, 40000, tzinfo=UTC)
    assert second_rows[0].absolute_timestamp.replace(tzinfo=UTC) == datetime(
        2026, 3, 30, 8, 0, 0, 600000, tzinfo=UTC
    )
    assert first_rows[0].alignment_status == "aligned"
    assert second_rows[0].alignment_status == "aligned"
    assert first_snapshot.dataset_slug == "phase8-demo14-boxmot-baseline"
    assert second_snapshot.dataset_slug == "phase8-demo14-boxmot-baseline"
    assert first_snapshot.latest_batch_sequence == 1
    assert second_snapshot.latest_batch_sequence == 1
    assert first_snapshot.latest_frame_timestamp == datetime(2026, 3, 30, 8, 0, 0, 40000, tzinfo=UTC)
    assert second_snapshot.latest_frame_timestamp == datetime(2026, 3, 30, 8, 0, 0, 600000, tzinfo=UTC)
    assert first_snapshot.alignment_warning_count == 0
    assert second_snapshot.alignment_warning_count == 0
    assert any(
        segment.start_timestamp <= first_rows[0].absolute_timestamp <= segment.end_timestamp for segment in first_segments
    )
    assert any(
        segment.start_timestamp <= second_rows[0].absolute_timestamp <= segment.end_timestamp
        for segment in second_segments
    )


def test_manifest_mapped_file_sessions_replay_results_through_runtime(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    manifest_path = write_manifest(tmp_path / "result-dataset")
    monkeypatch.setenv("CITYMOT_RESULT_MANIFEST_PATH", str(manifest_path))
    monkeypatch.setenv("CITYMOT_RESULT_REPLAY_TICK_SECONDS", "0.01")
    monkeypatch.setenv("CITYMOT_RESULT_REPLAY_BATCH_SIZE", "1")
    get_settings.cache_clear()
    install_local_publisher(monkeypatch)

    class EndlessFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            while True:
                yield make_frame()

    monkeypatch.setattr(device_adapters, "LazyDataLoader", EndlessFrameLoader)
    video_file = tmp_path / "demo-01-source.mp4"
    video_file.write_bytes(b"fake-video")

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="result-node", name="Result Node", node_type="single_machine")
        camera = Camera(
            slug="demo-01",
            name="Demo Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(video_file),
        )
        session.add_all([edge_node, camera])
        session.commit()
        camera_id = camera.id

        stream_session = start_stream_session(session, camera_id)
        session.refresh(stream_session)

        assert stream_session.analysis_state == "ready_with_overlay"
        assert stream_session.analysis_origin == "replay_dataset"

        rows = wait_for_frame_results(camera_id, expected_count=1)
        snapshot = wait_for_result_snapshot(
            camera_id,
            lambda current: current is not None and (current.latest_batch_sequence or 0) >= 1,
        )
        session.expire_all()
        refreshed_session = session.get(StreamSession, stream_session.id)
        assert refreshed_session is not None
        refreshed_binding = resolve_stream_analysis_binding(session, stream_session=refreshed_session)

        stop_stream_session(session, camera_id)

    assert rows[0].source_frame_index == 1
    assert rows[0].absolute_timestamp.replace(tzinfo=UTC) == datetime(2026, 3, 30, 8, 0, 0, 40000, tzinfo=UTC)
    assert rows[0].alignment_status == "aligned"
    assert refreshed_session.analysis_origin == "replay_dataset"
    assert refreshed_binding.analysis_origin == "replay_dataset"
    assert refreshed_binding.analysis_state == "ready_with_overlay"
    assert snapshot.dataset_slug == "phase8-demo14-boxmot-baseline"
    assert snapshot.latest_batch_sequence == 1
    assert snapshot.latest_frame_timestamp == datetime(2026, 3, 30, 8, 0, 0, 40000, tzinfo=UTC)
    assert snapshot.alignment_warning_count == 0


def test_malformed_result_file_degrades_only_affected_channel(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    manifest_path = write_manifest(tmp_path / "result-dataset")
    (manifest_path.parent / "results/demo-02.jsonl").write_text("{broken json}\n", encoding="utf-8")
    monkeypatch.setenv("CITYMOT_SIMULATED_EDGE_ROOT", str(manifest_path.parent))
    monkeypatch.setenv("CITYMOT_RESULT_MANIFEST_PATH", str(manifest_path))
    monkeypatch.setenv("CITYMOT_RESULT_REPLAY_TICK_SECONDS", "0.01")
    monkeypatch.setenv("CITYMOT_RESULT_REPLAY_BATCH_SIZE", "1")
    get_settings.cache_clear()
    install_local_publisher(monkeypatch)

    class EndlessFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            while True:
                yield make_frame()

    monkeypatch.setattr(device_adapters, "LazyDataLoader", EndlessFrameLoader)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="result-node", name="Result Node", node_type="simulated_edge")
        camera_one = Camera(
            slug="demo-01",
            name="Demo Camera 01",
            edge_node=edge_node,
            source_type="simulated_edge",
            source_uri="videos/demo-01.mp4",
        )
        camera_two = Camera(
            slug="demo-02",
            name="Demo Camera 02",
            edge_node=edge_node,
            source_type="simulated_edge",
            source_uri="videos/demo-02.mp4",
        )
        session.add_all([edge_node, camera_one, camera_two])
        session.commit()

        start_stream_session(session, camera_one.id)
        start_stream_session(session, camera_two.id)
        good_rows = wait_for_frame_results(camera_one.id, expected_count=1)
        bad_snapshot = wait_for_result_snapshot(
            camera_two.id,
            lambda current: current is not None and current.replay_state == "degraded",
        )

        stop_stream_session(session, camera_one.id)
        stop_stream_session(session, camera_two.id)

    assert len(good_rows) == 1
    assert bad_snapshot.dataset_slug == "phase8-demo14-boxmot-baseline"
    assert bad_snapshot.publisher_active is False
    assert bad_snapshot.last_publish_error is not None
    assert "json" in bad_snapshot.last_publish_error.lower()


def test_out_of_order_replay_file_marks_channel_degraded_even_when_split_across_batches(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    manifest_path = write_manifest(tmp_path / "result-dataset")
    (manifest_path.parent / "results/demo-01.jsonl").write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "frame_index": 1,
                        "frame_timestamp_ms": 80,
                        "detections": [],
                        "tracks": [],
                        "track_points": [],
                        "events": [],
                    }
                ),
                json.dumps(
                    {
                        "frame_index": 2,
                        "frame_timestamp_ms": 40,
                        "detections": [],
                        "tracks": [],
                        "track_points": [],
                        "events": [],
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("CITYMOT_SIMULATED_EDGE_ROOT", str(manifest_path.parent))
    monkeypatch.setenv("CITYMOT_RESULT_MANIFEST_PATH", str(manifest_path))
    monkeypatch.setenv("CITYMOT_RESULT_REPLAY_TICK_SECONDS", "0.01")
    monkeypatch.setenv("CITYMOT_RESULT_REPLAY_BATCH_SIZE", "1")
    get_settings.cache_clear()
    install_local_publisher(monkeypatch)

    class EndlessFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            while True:
                yield make_frame()

    monkeypatch.setattr(device_adapters, "LazyDataLoader", EndlessFrameLoader)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="result-node", name="Result Node", node_type="simulated_edge")
        camera = Camera(
            slug="demo-01",
            name="Demo Camera 01",
            edge_node=edge_node,
            source_type="simulated_edge",
            source_uri="videos/demo-01.mp4",
        )
        session.add_all([edge_node, camera])
        session.commit()
        camera_id = camera.id

        start_stream_session(session, camera_id)
        degraded_snapshot = wait_for_result_snapshot(
            camera_id,
            lambda current: current is not None and current.replay_state == "degraded",
        )
        stop_stream_session(session, camera_id)

    with SessionLocal() as session:
        persisted_rows = session.scalars(select(FrameResult).where(FrameResult.camera_id == camera_id)).all()

    assert persisted_rows == []
    assert degraded_snapshot.last_publish_error is not None
    assert "out of order" in degraded_snapshot.last_publish_error.lower()


def test_result_replay_tick_publishes_while_frame_source_is_stalled(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    manifest_path = write_manifest(tmp_path / "result-dataset")
    monkeypatch.setenv("CITYMOT_SIMULATED_EDGE_ROOT", str(manifest_path.parent))
    monkeypatch.setenv("CITYMOT_RESULT_MANIFEST_PATH", str(manifest_path))
    monkeypatch.setenv("CITYMOT_RESULT_REPLAY_TICK_SECONDS", "0.01")
    monkeypatch.setenv("CITYMOT_RESULT_REPLAY_BATCH_SIZE", "1")
    get_settings.cache_clear()
    install_local_publisher(monkeypatch)

    class StalledFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            time.sleep(0.5)
            while True:
                yield make_frame()

    monkeypatch.setattr(device_adapters, "LazyDataLoader", StalledFrameLoader)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="result-node", name="Result Node", node_type="simulated_edge")
        camera = Camera(
            slug="demo-01",
            name="Demo Camera 01",
            edge_node=edge_node,
            source_type="simulated_edge",
            source_uri="videos/demo-01.mp4",
        )
        session.add_all([edge_node, camera])
        session.commit()
        camera_id = camera.id

        started_at = time.monotonic()
        start_stream_session(session, camera_id)
        rows = wait_for_frame_results(camera_id, expected_count=1, timeout_seconds=0.4)
        elapsed = time.monotonic() - started_at

        stop_stream_session(session, camera_id)

    assert rows[0].source_frame_index == 1
    assert elapsed < 0.4


def test_replayer_duplicate_resend_is_idempotent_after_restart_through_publisher(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    manifest_path = write_manifest(tmp_path / "result-dataset")
    monkeypatch.setenv("CITYMOT_RESULT_MANIFEST_PATH", str(manifest_path))
    get_settings.cache_clear()
    publisher = build_result_ingest_publisher(
        app=create_app(),
        api_base_url="http://testserver/api/v1",
        edge_ingest_token="phase5-edge-token",
    )

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="result-node", name="Result Node", node_type="simulated_edge")
        camera = Camera(
            slug="demo-01",
            name="Demo Camera 01",
            edge_node=edge_node,
            source_type="simulated_edge",
            source_uri="videos/demo-01.mp4",
        )
        stream_session = StreamSession(
            camera=camera,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={
                "source_type": "simulated_edge",
                "resolved_uri": "videos/demo-01.mp4",
                "health_state": "healthy",
                "last_error": None,
            },
        )
        session.add_all([edge_node, camera, stream_session])
        session.commit()
        camera_id = camera.id
        stream_session_id = stream_session.id

    initial_replayer = StructuredResultReplayer(
        manifest_path=manifest_path,
        camera_id=camera_id,
        camera_slug="demo-01",
        stream_session_id=stream_session_id,
        batch_size=1,
        replay_tick_seconds=0.01,
        publisher=publisher,
        coordinator=ReplayDatasetCoordinator(),
    )
    initial_snapshot = initial_replayer.publish_due(datetime.now(UTC) + timedelta(seconds=60))
    initial_replayer.close()

    restarted_replayer = StructuredResultReplayer(
        manifest_path=manifest_path,
        camera_id=camera_id,
        camera_slug="demo-01",
        stream_session_id=stream_session_id,
        batch_size=1,
        replay_tick_seconds=0.01,
        publisher=publisher,
        coordinator=ReplayDatasetCoordinator(),
    )
    duplicate_snapshot = restarted_replayer.publish_due(datetime.now(UTC) + timedelta(seconds=60))
    restarted_replayer.close()
    publisher.close()

    with SessionLocal() as session:
        rows = session.scalars(select(FrameResult).where(FrameResult.camera_id == camera_id)).all()

    assert len(rows) == 1
    assert initial_snapshot.dataset_slug == "phase8-demo14-boxmot-baseline"
    assert initial_snapshot.latest_batch_sequence == 1
    assert duplicate_snapshot.dataset_slug == "phase8-demo14-boxmot-baseline"
    assert duplicate_snapshot.latest_batch_sequence == 1
    assert duplicate_snapshot.latest_duplicate_delivery_count == 1


def test_replayer_loops_after_completion_and_keeps_timestamps_moving_forward(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    manifest_path = write_manifest(tmp_path / "result-dataset")
    monkeypatch.setenv("CITYMOT_RESULT_MANIFEST_PATH", str(manifest_path))
    get_settings.cache_clear()
    publisher = build_result_ingest_publisher(
        app=create_app(),
        api_base_url="http://testserver/api/v1",
        edge_ingest_token="phase5-edge-token",
    )

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="result-node", name="Result Node", node_type="simulated_edge")
        camera = Camera(
            slug="demo-01",
            name="Demo Camera 01",
            edge_node=edge_node,
            source_type="simulated_edge",
            source_uri="videos/demo-01.mp4",
        )
        stream_session = StreamSession(
            camera=camera,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={
                "source_type": "simulated_edge",
                "resolved_uri": "videos/demo-01.mp4",
                "health_state": "healthy",
                "last_error": None,
            },
        )
        session.add_all([edge_node, camera, stream_session])
        session.commit()
        camera_id = camera.id
        stream_session_id = stream_session.id

    replayer = StructuredResultReplayer(
        manifest_path=manifest_path,
        camera_id=camera_id,
        camera_slug="demo-01",
        stream_session_id=stream_session_id,
        batch_size=1,
        replay_tick_seconds=0.01,
        publisher=publisher,
        coordinator=ReplayDatasetCoordinator(),
    )
    first_snapshot = replayer.publish_due(datetime.now(UTC) + timedelta(seconds=60))
    second_snapshot = replayer.publish_due(datetime.now(UTC) + timedelta(seconds=60))
    third_snapshot = replayer.publish_due(datetime.now(UTC) + timedelta(seconds=60))
    replayer.close()
    publisher.close()

    with SessionLocal() as session:
        rows = session.scalars(
            select(FrameResult)
            .where(FrameResult.camera_id == camera_id)
            .order_by(FrameResult.absolute_timestamp.asc(), FrameResult.id.asc())
        ).all()

    assert len(rows) == 3
    assert [row.source_frame_index for row in rows] == [1, 2, 1]
    assert rows[2].absolute_timestamp.replace(tzinfo=UTC) > rows[1].absolute_timestamp.replace(tzinfo=UTC)
    assert first_snapshot.latest_batch_sequence == 1
    assert second_snapshot.latest_batch_sequence == 2
    assert third_snapshot.latest_batch_sequence == 3
    assert third_snapshot.replay_state == "running"


def test_publisher_supports_multiple_publish_batch_calls_over_real_http(
    configured_db: str,
) -> None:
    del configured_db
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        request_count = 0

        def do_POST(self) -> None:  # noqa: N802
            content_length = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(content_length)
            Handler.request_count += 1
            response_body = json.dumps(
                {
                    "camera_id": 1,
                    "stream_session_id": 1,
                    "result_version_id": 1,
                    "result_version_slug": "realtime",
                    "dataset_slug": "phase8-demo14-boxmot-baseline",
                    "batch_sequence": Handler.request_count,
                    "status": "accepted",
                    "duplicate_frame_count": 0,
                    "duplicate_delivery_count": 0,
                    "alignment_warning_count": 0,
                    "last_received_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                }
            ).encode("utf-8")
            self.send_response(202)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(response_body)))
            self.end_headers()
            self.wfile.write(response_body)

        def log_message(self, format: str, *args) -> None:  # noqa: A003
            del format, args

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    port = int(server.server_address[1])

    publisher = build_result_ingest_publisher(
        api_base_url=f"http://127.0.0.1:{port}/",
        edge_ingest_token="phase5-edge-token",
    )

    try:
        first_ack = publisher.publish_batch(
            ResultIngestBatchCreate(
                camera_id=1,
                camera_slug="demo-01",
                stream_session_id=1,
                dataset_slug="phase8-demo14-boxmot-baseline",
                dataset_started_at=datetime(2026, 3, 30, 8, 0, tzinfo=UTC),
                result_source_type="realtime",
                batch_sequence=1,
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
            )
        )
        second_ack = publisher.publish_batch(
            ResultIngestBatchCreate(
                camera_id=1,
                camera_slug="demo-01",
                stream_session_id=1,
                dataset_slug="phase8-demo14-boxmot-baseline",
                dataset_started_at=datetime(2026, 3, 30, 8, 0, tzinfo=UTC),
                result_source_type="realtime",
                batch_sequence=2,
                frames=[
                    ResultFrameIngest(
                        frame_index=2,
                        frame_timestamp_ms=80,
                        detections=[],
                        tracks=[],
                        track_points=[],
                        events=[],
                    )
                ],
            )
        )
    finally:
        publisher.close()
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=1.0)

    assert first_ack.status == "accepted"
    assert second_ack.status == "accepted"
    assert Handler.request_count == 2
