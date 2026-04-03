import json
from datetime import UTC, datetime, timedelta
import time
from pathlib import Path

import cv2
import numpy as np
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select

from apps.api.db.models.devices import Camera, EdgeNode, StreamSession
from apps.api.db.models.recordings import RecordingSegment
from apps.api.db.session import SessionLocal, configure_session_local
from apps.api.devices import adapters as device_adapters
from apps.api.devices.runtime import get_ingestion_runtime_manager, reset_ingestion_runtime_manager
from apps.api.devices.session_service import start_stream_session, stop_stream_session
from apps.api.recordings.recorder import RecorderDescriptor, SegmentRecorder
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


def wait_for_recording_snapshot(
    camera_id: int,
    predicate,
    *,
    timeout_seconds: float = 5.0,
):
    deadline = time.monotonic() + timeout_seconds
    manager = get_ingestion_runtime_manager()
    last_seen = manager.get_recording_snapshot(camera_id)

    while time.monotonic() < deadline:
        snapshot = manager.get_recording_snapshot(camera_id)
        last_seen = snapshot
        if predicate(snapshot):
            return snapshot
        time.sleep(0.05)

    raise AssertionError(f"Timed out waiting for recording snapshot for camera {camera_id}: {last_seen!r}")


def wait_for_stream_session(
    stream_session_id: int,
    predicate,
    *,
    timeout_seconds: float = 5.0,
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
        time.sleep(0.05)

    raise AssertionError(f"Timed out waiting for stream session {stream_session_id}: {last_seen!r}")


def write_test_video(
    path: Path,
    *,
    fps: float,
    frame_count: int,
    size: tuple[int, int] = (32, 24),
) -> None:
    writer = cv2.VideoWriter(
        str(path),
        cv2.VideoWriter_fourcc(*"mp4v"),
        fps,
        size,
    )
    assert writer.isOpened(), f"Failed to open video writer for {path}"
    for frame_index in range(frame_count):
        frame = np.full((size[1], size[0], 3), frame_index % 255, dtype=np.uint8)
        writer.write(frame)
    writer.release()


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
        segments = wait_for_recording_segments(camera.id, lambda rows: len(rows) >= 2)
        snapshot = wait_for_recording_snapshot(
            camera.id,
            lambda current: current is not None and current.latest_finalized_at is not None,
        )
        stop_stream_session(session, camera.id)

        segments = session.scalars(
            select(RecordingSegment)
            .where(RecordingSegment.camera_id == camera.id)
            .order_by(RecordingSegment.segment_index)
        ).all()

        assert stream_session is not None
        assert len(segments) >= 2
        assert segments[0].status in {"finalized", "partial"}
        assert snapshot.latest_finalized_at is not None
        metadata_path = Path(segments[0].local_path) / "metadata.json"
        assert metadata_path.exists()
        assert json.loads(metadata_path.read_text(encoding="utf-8"))["camera_id"] == camera.id
        assert get_ingestion_runtime_manager().get_recording_snapshot(camera.id) is None


def test_file_session_uses_source_video_pacing_instead_of_health_poll_interval(
    configured_db: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CITYMOT_RECORDINGS_ROOT", str(tmp_path / "recordings"))
    monkeypatch.setenv("CITYMOT_STREAM_HEALTH_POLL_INTERVAL_SECONDS", "1.0")
    get_settings.cache_clear()

    source_path = tmp_path / "paced-source.mp4"
    write_test_video(source_path, fps=12.0, frame_count=24)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="paced-node", name="Paced Node", node_type="single_machine")
        camera = Camera(
            slug="paced-cam-01",
            name="Paced Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(source_path),
        )
        session.add_all([edge_node, camera])
        session.commit()

        start_stream_session(session, camera.id)
        wait_for_recording_segments(camera.id, lambda rows: bool(rows))
        time.sleep(1.6)
        stop_stream_session(session, camera.id)

        session.expire_all()
        segments = session.scalars(
            select(RecordingSegment)
            .where(RecordingSegment.camera_id == camera.id)
            .order_by(RecordingSegment.segment_index, RecordingSegment.id)
        ).all()

        metadata_path = Path(segments[-1].local_path) / "metadata.json"
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))

        assert metadata["frame_count"] >= 8
        assert metadata["fps"] >= 5.0
        assert metadata["fps"] <= 20.0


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
        assert get_ingestion_runtime_manager().get_recording_snapshot(camera.id) is None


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
        snapshot = wait_for_recording_snapshot(
            camera.id,
            lambda current: (
                current is not None
                and not current.writer_active
                and current.active_segment_id is None
                and current.last_recorder_error is not None
            ),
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
        assert snapshot.last_recorder_error == failed_segment.last_error


def test_repaired_active_session_resumes_at_next_segment_index_without_reusing_segment_path(
    configured_db: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CITYMOT_RECORDINGS_ROOT", str(tmp_path / "recordings"))
    monkeypatch.setenv("CITYMOT_STREAM_HEALTH_POLL_INTERVAL_SECONDS", "0.01")
    get_settings.cache_clear()

    class EndlessFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            while True:
                yield np.zeros((8, 8, 3), dtype=np.uint8)

    monkeypatch.setattr(device_adapters, "LazyDataLoader", EndlessFrameLoader)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="repair-record-node", name="Repair Record Node", node_type="single_machine")
        camera = Camera(
            slug="repair-record-cam-01",
            name="Repair Record Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(tmp_path / "repair-record-cam-01.mp4"),
            status="running",
        )
        Path(camera.source_uri).write_bytes(b"video")
        session.add_all([edge_node, camera])
        session.flush()

        stream_session = StreamSession(
            camera_id=camera.id,
            status="running",
            health_state="healthy",
            reconnect_backoff_seconds=5,
            normalized_source={"source_type": "file", "resolved_uri": camera.source_uri},
            started_at=datetime.now(UTC) - timedelta(minutes=1),
        )
        session.add(stream_session)
        session.flush()

        prior_segment_dir = tmp_path / "recordings" / camera.slug / "2026/03/29/08" / str(stream_session.id) / "segment-000000"
        prior_segment_dir.mkdir(parents=True, exist_ok=True)
        prior_metadata_path = prior_segment_dir / "metadata.json"
        prior_metadata_path.write_text('{"sentinel":"prior-segment"}', encoding="utf-8")
        prior_segment = RecordingSegment(
            camera_id=camera.id,
            stream_session_id=stream_session.id,
            segment_index=0,
            start_timestamp=datetime.now(UTC) - timedelta(minutes=1),
            end_timestamp=datetime.now(UTC) - timedelta(minutes=1) + timedelta(seconds=5),
            local_path=str(prior_segment_dir),
            container="jpeg_sequence",
            codec="jpeg",
            fps=1.0,
            frame_count=5,
            duration_seconds=5.0,
            status="finalized",
            integrity_flag="ok",
            retention_expires_at=datetime.now(UTC) + timedelta(days=7),
        )
        session.add(prior_segment)
        session.commit()

        repaired = start_stream_session(session, camera.id)
        segments = wait_for_recording_segments(camera.id, lambda rows: len(rows) >= 2)
        snapshot = wait_for_recording_snapshot(
            camera.id,
            lambda current: current is not None and current.writer_active and current.active_segment_id is not None,
        )
        stop_stream_session(session, camera.id)

        segments = session.scalars(
            select(RecordingSegment)
            .where(RecordingSegment.camera_id == camera.id)
            .order_by(RecordingSegment.segment_index, RecordingSegment.id)
        ).all()

        assert repaired.id == stream_session.id
        assert [segment.segment_index for segment in segments[:2]] == [0, 1]
        assert segments[1].local_path != segments[0].local_path
        assert snapshot.active_segment_id == segments[1].id
        assert json.loads(prior_metadata_path.read_text(encoding="utf-8")) == {"sentinel": "prior-segment"}
        assert get_ingestion_runtime_manager().get_recording_snapshot(camera.id) is None


def test_repaired_active_session_reconciles_orphan_writing_segment_before_stop(
    configured_db: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CITYMOT_RECORDINGS_ROOT", str(tmp_path / "recordings"))
    monkeypatch.setenv("CITYMOT_STREAM_HEALTH_POLL_INTERVAL_SECONDS", "0.01")
    get_settings.cache_clear()

    class EndlessFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            while True:
                yield np.zeros((8, 8, 3), dtype=np.uint8)

    monkeypatch.setattr(device_adapters, "LazyDataLoader", EndlessFrameLoader)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="repair-orphan-node", name="Repair Orphan Node", node_type="single_machine")
        camera = Camera(
            slug="repair-orphan-cam-01",
            name="Repair Orphan Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(tmp_path / "repair-orphan-cam-01.mp4"),
            status="running",
        )
        Path(camera.source_uri).write_bytes(b"video")
        session.add_all([edge_node, camera])
        session.flush()

        stream_session = StreamSession(
            camera_id=camera.id,
            status="running",
            health_state="healthy",
            reconnect_backoff_seconds=5,
            normalized_source={"source_type": "file", "resolved_uri": camera.source_uri},
            started_at=datetime.now(UTC) - timedelta(minutes=1),
        )
        session.add(stream_session)
        session.flush()

        prior_segment_dir = tmp_path / "recordings" / camera.slug / "2026/03/29/08" / str(stream_session.id) / "segment-000000"
        prior_segment_dir.mkdir(parents=True, exist_ok=True)
        (prior_segment_dir / "metadata.json").write_text('{"sentinel":"prior-segment"}', encoding="utf-8")
        stale_segment_dir = tmp_path / "recordings" / camera.slug / "2026/03/29/08" / str(stream_session.id) / "segment-000001"
        stale_segment_dir.mkdir(parents=True, exist_ok=True)
        (stale_segment_dir / "frame-000000.jpg").write_bytes(b"stale-frame")

        session.add(
            RecordingSegment(
                camera_id=camera.id,
                stream_session_id=stream_session.id,
                segment_index=0,
                start_timestamp=datetime.now(UTC) - timedelta(minutes=2),
                end_timestamp=datetime.now(UTC) - timedelta(minutes=2) + timedelta(seconds=5),
                local_path=str(prior_segment_dir),
                container="jpeg_sequence",
                codec="jpeg",
                fps=1.0,
                frame_count=5,
                duration_seconds=5.0,
                status="finalized",
                integrity_flag="ok",
                retention_expires_at=datetime.now(UTC) + timedelta(days=7),
            )
        )
        stale_segment = RecordingSegment(
            camera_id=camera.id,
            stream_session_id=stream_session.id,
            segment_index=1,
            start_timestamp=datetime.now(UTC) - timedelta(minutes=1),
            end_timestamp=datetime.now(UTC) - timedelta(minutes=1),
            local_path=str(stale_segment_dir),
            container="jpeg_sequence",
            codec="jpeg",
            fps=0.0,
            frame_count=0,
            duration_seconds=0.0,
            status="writing",
            integrity_flag="ok",
            retention_expires_at=datetime.now(UTC) + timedelta(days=7),
        )
        session.add(stale_segment)
        session.commit()
        stale_segment_id = stale_segment.id

        repaired = start_stream_session(session, camera.id)
        resumed_rows = wait_for_recording_segments(
            camera.id,
            lambda rows: len(rows) >= 3 and any(row.segment_index == 2 for row in rows),
        )
        resumed_segment = next(row for row in resumed_rows if row.segment_index == 2)
        wait_for_recording_snapshot(
            camera.id,
            lambda current: (
                current is not None
                and current.writer_active
                and current.active_segment_id == resumed_segment.id
            ),
        )
        stop_stream_session(session, camera.id)

        session.expire_all()
        segments = session.scalars(
            select(RecordingSegment)
            .where(RecordingSegment.camera_id == camera.id)
            .order_by(RecordingSegment.segment_index, RecordingSegment.id)
        ).all()
        repaired_stale_segment = session.get(RecordingSegment, stale_segment_id)

        assert repaired.id == stream_session.id
        assert repaired_stale_segment is not None
        assert repaired_stale_segment.status == "partial"
        assert repaired_stale_segment.integrity_flag == "truncated"
        assert repaired_stale_segment.frame_count == 1
        assert repaired_stale_segment.last_error is not None
        assert all(segment.status != "writing" for segment in segments)
        assert [segment.segment_index for segment in segments[:3]] == [0, 1, 2]
        assert segments[2].local_path != repaired_stale_segment.local_path
        assert get_ingestion_runtime_manager().get_recording_snapshot(camera.id) is None


@pytest.mark.parametrize(
    ("mode", "expected_health_state"),
    [("stop_iteration", "stream_exhausted"), ("exception", "source_unavailable")],
)
def test_stream_discontinuity_finalizes_open_segment_and_resumes_in_new_segment(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    mode: str,
    expected_health_state: str,
) -> None:
    monkeypatch.setenv("CITYMOT_RECORDINGS_ROOT", str(tmp_path / "recordings"))
    monkeypatch.setenv("CITYMOT_STREAM_HEALTH_POLL_INTERVAL_SECONDS", "0.01")
    monkeypatch.setenv("CITYMOT_STREAM_RECONNECT_BACKOFF_SECONDS", "1")
    get_settings.cache_clear()

    attempts: dict[str, int] = {}

    class DiscontinuousLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            attempts[self.source] = attempts.get(self.source, 0) + 1
            if attempts[self.source] == 1:
                yield np.zeros((8, 8, 3), dtype=np.uint8)
                if mode == "exception":
                    raise RuntimeError("synthetic discontinuity")
                return
            while True:
                yield np.zeros((8, 8, 3), dtype=np.uint8)

    monkeypatch.setattr(device_adapters, "LazyDataLoader", DiscontinuousLoader)

    with SessionLocal() as session:
        edge_node = EdgeNode(
            slug=f"discontinuity-node-{mode}",
            name=f"Discontinuity Node {mode}",
            node_type="single_machine",
        )
        camera = Camera(
            slug=f"discontinuity-cam-{mode}",
            name=f"Discontinuity Camera {mode}",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(tmp_path / f"discontinuity-{mode}.mp4"),
        )
        Path(camera.source_uri).write_bytes(b"video")
        session.add_all([edge_node, camera])
        session.commit()

        started = start_stream_session(session, camera.id)
        degraded = wait_for_stream_session(
            started.id,
            lambda current: current.status == "degraded" and current.health_state == expected_health_state,
            timeout_seconds=2.0,
        )
        first_segment = wait_for_recording_segments(
            camera.id,
            lambda rows: len(rows) >= 1 and rows[0].status == "partial" and rows[0].integrity_flag == "truncated",
        )[0]
        resumed_rows = wait_for_recording_segments(camera.id, lambda rows: len(rows) >= 2)
        resumed_snapshot = wait_for_recording_snapshot(
            camera.id,
            lambda current: (
                current is not None
                and current.writer_active
                and current.active_segment_id == resumed_rows[-1].id
                and current.latest_finalized_at is not None
            ),
        )
        stop_stream_session(session, camera.id)

        segments = session.scalars(
            select(RecordingSegment)
            .where(RecordingSegment.camera_id == camera.id)
            .order_by(RecordingSegment.segment_index, RecordingSegment.id)
        ).all()

        assert degraded.last_error is not None
        assert attempts[camera.source_uri] >= 2
        assert len(segments) >= 2
        assert [segment.segment_index for segment in segments[:2]] == [0, 1]
        assert first_segment.local_path != segments[1].local_path
        assert resumed_snapshot.latest_finalized_at is not None
        assert resumed_snapshot.active_segment_id == segments[1].id
        assert get_ingestion_runtime_manager().get_recording_snapshot(camera.id) is None


def test_overlapping_recorders_allocate_unique_segment_indexes_for_same_stream_session(
    configured_db: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CITYMOT_RECORDINGS_ROOT", str(tmp_path / "recordings"))
    get_settings.cache_clear()

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="collision-node", name="Collision Node", node_type="single_machine")
        camera = Camera(
            slug="collision-cam-01",
            name="Collision Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(tmp_path / "collision-cam-01.mp4"),
        )
        Path(camera.source_uri).write_bytes(b"video")
        stream_session = StreamSession(
            status="running",
            health_state="healthy",
            reconnect_backoff_seconds=5,
            normalized_source={"source_type": "file", "resolved_uri": camera.source_uri},
        )
        camera.stream_sessions.append(stream_session)
        session.add_all([edge_node, camera])
        session.commit()

        descriptor = RecorderDescriptor(
            camera_id=camera.id,
            camera_slug=camera.slug,
            stream_session_id=stream_session.id,
            source_type=camera.source_type,
            recordings_root=tmp_path / "recordings",
            segment_duration_seconds=15,
            retention_days=7,
            database_url=configured_db,
        )
        recorder_a = SegmentRecorder(descriptor)
        recorder_b = SegmentRecorder(descriptor)
        captured_at = datetime.now(UTC)

        recorder_a.append_frame(np.zeros((8, 8, 3), dtype=np.uint8), captured_at=captured_at)
        recorder_b.append_frame(np.zeros((8, 8, 3), dtype=np.uint8), captured_at=captured_at)

        segments = session.scalars(
            select(RecordingSegment)
            .where(RecordingSegment.stream_session_id == stream_session.id)
            .order_by(RecordingSegment.segment_index, RecordingSegment.id)
        ).all()

        assert [segment.segment_index for segment in segments] == [0, 1]
        assert len({segment.local_path for segment in segments}) == 2


def test_finalize_failure_still_allows_persisted_stop_and_runtime_cleanup(
    configured_db: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CITYMOT_RECORDINGS_ROOT", str(tmp_path / "recordings"))
    monkeypatch.setenv("CITYMOT_STREAM_HEALTH_POLL_INTERVAL_SECONDS", "0.01")
    get_settings.cache_clear()

    class OneFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            yield np.zeros((8, 8, 3), dtype=np.uint8)

    monkeypatch.setattr(device_adapters, "LazyDataLoader", OneFrameLoader)
    monkeypatch.setattr("apps.api.recordings.recorder.cv2.imwrite", lambda *_args, **_kwargs: False)
    monkeypatch.setattr(
        "apps.api.recordings.recorder.Path.write_text",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("metadata write failed")),
    )

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="finalize-failure-node", name="Finalize Failure Node", node_type="single_machine")
        camera = Camera(
            slug="finalize-failure-cam-01",
            name="Finalize Failure Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(tmp_path / "finalize-failure-cam-01.mp4"),
        )
        Path(camera.source_uri).write_bytes(b"video")
        session.add_all([edge_node, camera])
        session.commit()

        started = start_stream_session(session, camera.id)
        assert started.status in {"degraded", "stopped"}

        stopped = stop_stream_session(session, camera.id)
        persisted = wait_for_stream_session(
            stopped.id,
            lambda current: current.status == "stopped" and current.stopped_at is not None,
        )
        segments = session.scalars(
            select(RecordingSegment)
            .where(RecordingSegment.camera_id == camera.id)
            .order_by(RecordingSegment.segment_index, RecordingSegment.id)
        ).all()

        assert persisted.last_error is not None
        assert "metadata write failed" in persisted.last_error
        assert segments
        assert all(segment.status != "writing" for segment in segments)
        assert segments[-1].status == "failed"
        assert not get_ingestion_runtime_manager().has_active_session(camera.id)
        assert get_ingestion_runtime_manager().get_recording_snapshot(camera.id) is None


def test_metadata_write_failure_marks_segment_non_healthy_in_database(
    configured_db: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CITYMOT_RECORDINGS_ROOT", str(tmp_path / "recordings"))
    monkeypatch.setenv("CITYMOT_STREAM_HEALTH_POLL_INTERVAL_SECONDS", "0.01")
    monkeypatch.setenv("CITYMOT_RECORDING_SEGMENT_DURATION_SECONDS", "1")
    get_settings.cache_clear()

    class TwoFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            yield np.zeros((8, 8, 3), dtype=np.uint8)
            time.sleep(1.05)
            yield np.zeros((8, 8, 3), dtype=np.uint8)

    monkeypatch.setattr(device_adapters, "LazyDataLoader", TwoFrameLoader)
    monkeypatch.setattr(
        "apps.api.recordings.recorder.Path.write_text",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("metadata write failed")),
    )

    with SessionLocal() as session:
        edge_node = EdgeNode(
            slug="metadata-failure-node",
            name="Metadata Failure Node",
            node_type="single_machine",
        )
        camera = Camera(
            slug="metadata-failure-cam-01",
            name="Metadata Failure Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(tmp_path / "metadata-failure-cam-01.mp4"),
        )
        Path(camera.source_uri).write_bytes(b"video")
        session.add_all([edge_node, camera])
        session.commit()

        started = start_stream_session(session, camera.id)
        degraded = wait_for_stream_session(
            started.id,
            lambda current: current.status == "degraded" and current.last_error is not None,
        )
        stop_stream_session(session, camera.id)

        session.expire_all()
        segments = session.scalars(
            select(RecordingSegment)
            .where(RecordingSegment.camera_id == camera.id)
            .order_by(RecordingSegment.segment_index, RecordingSegment.id)
        ).all()

        assert degraded.last_error is not None
        assert "metadata write failed" in degraded.last_error
        assert len(segments) == 1
        assert segments[0].status != "finalized"
        assert segments[0].integrity_flag != "ok"
        assert segments[0].last_error is not None
        assert "metadata write failed" in segments[0].last_error
        assert not (Path(segments[0].local_path) / "metadata.json").exists()
        assert get_ingestion_runtime_manager().get_recording_snapshot(camera.id) is None


def test_midstream_finalize_rollover_failure_degrades_runtime_without_marking_source_unavailable(
    configured_db: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CITYMOT_RECORDINGS_ROOT", str(tmp_path / "recordings"))
    monkeypatch.setenv("CITYMOT_STREAM_HEALTH_POLL_INTERVAL_SECONDS", "0.01")
    monkeypatch.setenv("CITYMOT_STREAM_RECONNECT_BACKOFF_SECONDS", "5")
    monkeypatch.setenv("CITYMOT_RECORDING_SEGMENT_DURATION_SECONDS", "1")
    get_settings.cache_clear()

    class RolloverLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            yield np.zeros((8, 8, 3), dtype=np.uint8)
            time.sleep(1.05)
            yield np.zeros((8, 8, 3), dtype=np.uint8)

    def raise_finalize_error(*_args, **_kwargs) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(device_adapters, "LazyDataLoader", RolloverLoader)
    monkeypatch.setattr("apps.api.recordings.recorder.finalize_recording_segment", raise_finalize_error)

    with SessionLocal() as session:
        edge_node = EdgeNode(
            slug="midstream-finalize-node",
            name="Midstream Finalize Node",
            node_type="single_machine",
        )
        camera = Camera(
            slug="midstream-finalize-cam-01",
            name="Midstream Finalize Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(tmp_path / "midstream-finalize-cam-01.mp4"),
        )
        Path(camera.source_uri).write_bytes(b"video")
        session.add_all([edge_node, camera])
        session.commit()

        started = start_stream_session(session, camera.id)
        degraded = wait_for_stream_session(
            started.id,
            lambda current: current.status == "degraded" and current.last_error is not None,
            timeout_seconds=2.0,
        )
        snapshot = wait_for_recording_snapshot(
            camera.id,
            lambda current: (
                current is not None
                and not current.writer_active
                and current.active_segment_id is None
                and current.last_recorder_error is not None
            ),
            timeout_seconds=2.0,
        )
        stop_stream_session(session, camera.id)

        session.expire_all()
        segments = session.scalars(
            select(RecordingSegment)
            .where(RecordingSegment.camera_id == camera.id)
            .order_by(RecordingSegment.segment_index, RecordingSegment.id)
        ).all()

        assert degraded.health_state == "degraded"
        assert degraded.last_error is not None
        assert "boom" in degraded.last_error
        assert snapshot.last_recorder_error is not None
        assert "boom" in snapshot.last_recorder_error
        assert len(segments) == 1
        assert segments[0].status == "failed"
        assert segments[0].integrity_flag == "corrupt"
        assert segments[0].last_error is not None
        assert "boom" in segments[0].last_error
        assert get_ingestion_runtime_manager().get_recording_snapshot(camera.id) is None


def test_finalize_recording_segment_failure_marks_segment_terminal_after_stop_cleanup(
    configured_db: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CITYMOT_RECORDINGS_ROOT", str(tmp_path / "recordings"))
    monkeypatch.setenv("CITYMOT_STREAM_HEALTH_POLL_INTERVAL_SECONDS", "0.01")
    get_settings.cache_clear()

    class OneFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            yield np.zeros((8, 8, 3), dtype=np.uint8)

    def raise_finalize_error(*_args, **_kwargs) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(device_adapters, "LazyDataLoader", OneFrameLoader)
    monkeypatch.setattr("apps.api.recordings.recorder.finalize_recording_segment", raise_finalize_error)

    with SessionLocal() as session:
        edge_node = EdgeNode(
            slug="finalize-db-failure-node",
            name="Finalize DB Failure Node",
            node_type="single_machine",
        )
        camera = Camera(
            slug="finalize-db-failure-cam-01",
            name="Finalize DB Failure Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(tmp_path / "finalize-db-failure-cam-01.mp4"),
        )
        Path(camera.source_uri).write_bytes(b"video")
        session.add_all([edge_node, camera])
        session.commit()

        started = start_stream_session(session, camera.id)
        assert started.status == "running"

        stopped = stop_stream_session(session, camera.id)
        persisted = wait_for_stream_session(
            stopped.id,
            lambda current: current.status == "stopped" and current.stopped_at is not None,
        )
        segments = session.scalars(
            select(RecordingSegment)
            .where(RecordingSegment.camera_id == camera.id)
            .order_by(RecordingSegment.segment_index, RecordingSegment.id)
        ).all()

        assert persisted.last_error is not None
        assert "recorder finalize failed: boom" in persisted.last_error
        assert segments
        assert segments[-1].status == "failed"
        assert segments[-1].integrity_flag == "corrupt"
        assert segments[-1].last_error is not None
        assert "boom" in segments[-1].last_error
        assert segments[-1].status != "writing"
        assert not get_ingestion_runtime_manager().has_active_session(camera.id)
        assert get_ingestion_runtime_manager().get_recording_snapshot(camera.id) is None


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
        started_status = stream_session.status
        stop_stream_session(session, camera.id)

        segments = session.scalars(
            select(RecordingSegment).where(RecordingSegment.camera_id == camera.id)
        ).all()
        assert started_status == "running"
        assert segments == []
