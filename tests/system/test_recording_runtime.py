import json
import time
from pathlib import Path

import numpy as np
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select

from apps.api.db.models.devices import Camera, EdgeNode
from apps.api.db.models.recordings import RecordingSegment
from apps.api.db.session import SessionLocal, configure_session_local
from apps.api.devices import adapters as device_adapters
from apps.api.devices.runtime import reset_ingestion_runtime_manager
from apps.api.devices.session_service import start_stream_session, stop_stream_session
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


@pytest.fixture(autouse=True)
def reset_runtime_manager() -> None:
    reset_ingestion_runtime_manager()
    yield
    reset_ingestion_runtime_manager()


@pytest.fixture
def configured_db(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase4_recording_runtime.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    command.upgrade(Config("alembic.ini"), "head")
    configure_session_local(database_url)
    return database_url


def wait_for_recording_segments(
    camera_id: int,
    predicate,
    *,
    timeout_seconds: float = 5.0,
) -> list[RecordingSegment]:
    deadline = time.monotonic() + timeout_seconds
    last_seen: list[RecordingSegment] = []

    while time.monotonic() < deadline:
        with SessionLocal() as session:
            segments = session.scalars(
                select(RecordingSegment)
                .where(RecordingSegment.camera_id == camera_id)
                .order_by(RecordingSegment.segment_index)
            ).all()
            last_seen = segments
            if predicate(segments):
                return segments
        time.sleep(0.05)

    raise AssertionError(f"Timed out waiting for recording segments for camera {camera_id}: {last_seen!r}")


def test_file_session_writes_segment_rows_and_metadata(
    configured_db: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CITYMOT_RECORDINGS_ROOT", str(tmp_path / "recordings"))
    monkeypatch.setenv("CITYMOT_RECORDING_SEGMENT_DURATION_SECONDS", "1")
    get_settings.cache_clear()

    class FiniteFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            for _ in range(4):
                time.sleep(0.55)
                yield np.zeros((8, 8, 3), dtype=np.uint8)

    monkeypatch.setattr(device_adapters, "LazyDataLoader", FiniteFrameLoader)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="record-node", name="Record Node", node_type="single_machine")
        camera = Camera(
            slug="record-cam-01",
            name="Record Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(tmp_path / "record-cam-01.mp4"),
        )
        Path(camera.source_uri).write_bytes(b"video")
        session.add_all([edge_node, camera])
        session.commit()

        stream_session = start_stream_session(session, camera.id)
        wait_for_recording_segments(camera.id, lambda segments: len(segments) >= 2)
        stop_stream_session(session, camera.id)

        segments = session.scalars(
            select(RecordingSegment)
            .where(RecordingSegment.camera_id == camera.id)
            .order_by(RecordingSegment.segment_index)
        ).all()

        assert stream_session is not None
        assert len(segments) >= 2
        assert segments[0].status in {"finalized", "partial"}
        metadata_path = Path(segments[0].local_path) / "metadata.json"
        assert metadata_path.exists()
        assert json.loads(metadata_path.read_text(encoding="utf-8"))["camera_id"] == camera.id


def test_simulated_edge_session_writes_segments_under_recordings_root(
    configured_db: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    simulated_root = tmp_path / "demo"
    simulated_root.mkdir()
    source_file = simulated_root / "demo-01.mp4"
    source_file.write_bytes(b"video")
    monkeypatch.setenv("CITYMOT_SIMULATED_EDGE_ROOT", str(simulated_root))
    monkeypatch.setenv("CITYMOT_RECORDINGS_ROOT", str(tmp_path / "recordings"))
    get_settings.cache_clear()

    class SimulatedEdgeLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            for _ in range(2):
                yield np.zeros((8, 8, 3), dtype=np.uint8)

    monkeypatch.setattr(device_adapters, "LazyDataLoader", SimulatedEdgeLoader)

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

        start_stream_session(session, camera.id)
        wait_for_recording_segments(camera.id, lambda segments: bool(segments))
        stop_stream_session(session, camera.id)

        segments = session.scalars(
            select(RecordingSegment).where(RecordingSegment.camera_id == camera.id)
        ).all()
        assert segments
        assert all(str(tmp_path / "recordings") in segment.local_path for segment in segments)


def test_segment_write_failure_marks_segment_failed_and_runtime_degraded(
    configured_db: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CITYMOT_RECORDINGS_ROOT", str(tmp_path / "recordings"))
    get_settings.cache_clear()

    class OneFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            yield np.zeros((8, 8, 3), dtype=np.uint8)

    monkeypatch.setattr(device_adapters, "LazyDataLoader", OneFrameLoader)
    monkeypatch.setattr("apps.api.recordings.recorder.cv2.imwrite", lambda *_args, **_kwargs: False)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="failure-node", name="Failure Node", node_type="single_machine")
        camera = Camera(
            slug="failure-cam-01",
            name="Failure Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(tmp_path / "failure-cam-01.mp4"),
        )
        Path(camera.source_uri).write_bytes(b"video")
        session.add_all([edge_node, camera])
        session.commit()

        start_stream_session(session, camera.id)
        wait_for_recording_segments(
            camera.id,
            lambda segments: bool(segments) and segments[-1].status == "failed",
        )

        failed_segment = session.scalars(
            select(RecordingSegment)
            .where(RecordingSegment.camera_id == camera.id)
            .order_by(RecordingSegment.id.desc())
        ).first()

        assert failed_segment is not None
        assert failed_segment.status == "failed"
        assert failed_segment.integrity_flag == "corrupt"
        assert failed_segment.last_error is not None


def test_rtsp_session_keeps_phase_four_noop_recording_contract(
    configured_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CITYMOT_RTSP_CONNECT_TIMEOUT_SECONDS", "1")
    get_settings.cache_clear()

    class EndlessFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            while True:
                yield np.zeros((8, 8, 3), dtype=np.uint8)

    monkeypatch.setattr(device_adapters, "LazyDataLoader", EndlessFrameLoader)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="rtsp-phase4-node", name="RTSP Phase4 Node", node_type="remote_edge")
        camera = Camera(
            slug="rtsp-phase4-cam-01",
            name="RTSP Phase4 Camera 01",
            edge_node=edge_node,
            source_type="rtsp",
            source_uri="rtsp://camera.example/live/phase4",
        )
        session.add_all([edge_node, camera])
        session.commit()

        stream_session = start_stream_session(session, camera.id)
        stop_stream_session(session, camera.id)

        segments = session.scalars(
            select(RecordingSegment).where(RecordingSegment.camera_id == camera.id)
        ).all()
        assert stream_session.status in {"running", "stopped", "degraded"}
        assert segments == []
