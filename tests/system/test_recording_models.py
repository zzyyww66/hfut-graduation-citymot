from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from apps.api.db.base import Base
from apps.api.db.models import Camera, RecordingSegment, StreamSession
from apps.api.db.session import SessionLocal, build_engine, configure_session_local
from apps.api.recordings.schemas import RecordingSegmentRead
from apps.api.settings import Settings, get_settings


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


def build_alembic_config() -> Config:
    return Config("alembic.ini")


def clear_phase_four_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CITYMOT_RECORDING_SEGMENT_DURATION_SECONDS", raising=False)
    monkeypatch.delenv("CITYMOT_RECORDING_RETENTION_DAYS", raising=False)
    monkeypatch.delenv("CITYMOT_RECORDING_HEALTH_STALE_SECONDS", raising=False)


def recording_segment_payload() -> dict[str, object]:
    return {
        "id": 1,
        "camera_id": 1,
        "stream_session_id": 1,
        "segment_index": 0,
        "start_timestamp": datetime(2026, 3, 29, 8, 0, tzinfo=UTC),
        "end_timestamp": datetime(2026, 3, 29, 8, 0, 15, tzinfo=UTC),
        "local_path": "runtime/recordings/cam-01/segment-0000",
        "container": "jpeg_sequence",
        "codec": "jpeg",
        "fps": 12.5,
        "frame_count": 188,
        "duration_seconds": 15.0,
        "status": "finalized",
        "integrity_flag": "ok",
        "last_error": None,
        "retention_expires_at": datetime(2026, 4, 5, 8, 0, 15, tzinfo=UTC),
    }


def test_phase_four_settings_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_phase_four_env(monkeypatch)

    settings = Settings(_env_file=None)

    assert settings.recording_segment_duration_seconds == 15
    assert settings.recording_retention_days == 7
    assert settings.recording_health_stale_seconds == 30


def test_phase_four_tables_are_registered() -> None:
    assert "recording_segments" in Base.metadata.tables
    assert RecordingSegment.__tablename__ == "recording_segments"


def test_phase_four_migration_creates_recording_segments_table(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase4_recordings.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)

    command.upgrade(build_alembic_config(), "head")

    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        columns = {column["name"]: column for column in inspector.get_columns("recording_segments")}

        assert columns["camera_id"]["nullable"] is False
        assert columns["stream_session_id"]["nullable"] is False
        assert columns["segment_index"]["nullable"] is False
        assert columns["local_path"]["nullable"] is False
        assert columns["status"]["nullable"] is False
        assert columns["integrity_flag"]["nullable"] is False
        assert columns["created_at"]["nullable"] is False
        assert columns["updated_at"]["nullable"] is False
    finally:
        engine.dispose()


def test_phase_four_migration_creates_recording_segment_indexes_and_foreign_keys(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase4_recordings_indexes.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)

    command.upgrade(build_alembic_config(), "head")

    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        index_names = {index["name"] for index in inspector.get_indexes("recording_segments")}
        unique_constraints = {
            constraint["name"]: tuple(constraint["column_names"])
            for constraint in inspector.get_unique_constraints("recording_segments")
        }

        assert {
            "ix_recording_segments_camera_id",
            "ix_recording_segments_stream_session_id",
            "ix_recording_segments_start_timestamp",
            "ix_recording_segments_end_timestamp",
            "ix_recording_segments_retention_expires_at",
        } <= index_names
        assert unique_constraints["uq_recording_segments_stream_session_id_segment_index"] == (
            "stream_session_id",
            "segment_index",
        )
        assert any(
            foreign_key["constrained_columns"] == ["camera_id"]
            and foreign_key["referred_table"] == "cameras"
            and foreign_key.get("options", {}).get("ondelete") == "CASCADE"
            for foreign_key in inspector.get_foreign_keys("recording_segments")
        )
        assert any(
            foreign_key["constrained_columns"] == ["stream_session_id"]
            and foreign_key["referred_table"] == "stream_sessions"
            and foreign_key.get("options", {}).get("ondelete") == "CASCADE"
            for foreign_key in inspector.get_foreign_keys("recording_segments")
        )
    finally:
        engine.dispose()


def test_phase_four_migration_rejects_duplicate_segment_index_within_stream_session(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase4_recordings_duplicate_segment_index.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)

    command.upgrade(build_alembic_config(), "head")

    engine = build_engine(database_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO cameras (id, slug, name, source_type, source_uri, status)
                    VALUES (1, 'cam-01', 'Camera 01', 'file', 'runtime/demo/streams/cam-01.mp4', 'idle')
                    """
                )
            )
            connection.execute(
                text(
                    """
                    INSERT INTO stream_sessions (
                        id,
                        camera_id,
                        status,
                        health_state,
                        reconnect_attempts,
                        reconnect_backoff_seconds,
                        normalized_source
                    )
                    VALUES (
                        10,
                        1,
                        'running',
                        'healthy',
                        0,
                        5,
                        '{"source_type":"file"}'
                    )
                    """
                )
            )
            connection.execute(
                text(
                    """
                    INSERT INTO recording_segments (
                        id,
                        camera_id,
                        stream_session_id,
                        segment_index,
                        start_timestamp,
                        end_timestamp,
                        local_path,
                        container,
                        codec,
                        fps,
                        frame_count,
                        duration_seconds,
                        status,
                        integrity_flag
                    )
                    VALUES (
                        1,
                        1,
                        10,
                        0,
                        '2026-03-29 08:00:00+00:00',
                        '2026-03-29 08:00:15+00:00',
                        'runtime/recordings/cam-01/segment-0000',
                        'jpeg_sequence',
                        'jpeg',
                        12.5,
                        188,
                        15.0,
                        'finalized',
                        'ok'
                    )
                    """
                )
            )

            with pytest.raises(IntegrityError):
                connection.execute(
                    text(
                        """
                        INSERT INTO recording_segments (
                            id,
                            camera_id,
                            stream_session_id,
                            segment_index,
                            start_timestamp,
                            end_timestamp,
                            local_path,
                            container,
                            codec,
                            fps,
                            frame_count,
                            duration_seconds,
                            status,
                            integrity_flag
                        )
                        VALUES (
                            2,
                            1,
                            10,
                            0,
                            '2026-03-29 08:01:00+00:00',
                            '2026-03-29 08:01:15+00:00',
                            'runtime/recordings/cam-01/segment-0001',
                            'jpeg_sequence',
                            'jpeg',
                            12.5,
                            188,
                            15.0,
                            'finalized',
                            'ok'
                        )
                        """
                    )
                )
    finally:
        engine.dispose()


def test_recording_segment_read_rejects_unknown_status() -> None:
    payload = recording_segment_payload()
    payload["status"] = "unknown"

    with pytest.raises(ValidationError):
        RecordingSegmentRead.model_validate(payload)


def test_recording_segment_read_rejects_unknown_integrity_flag() -> None:
    payload = recording_segment_payload()
    payload["integrity_flag"] = "broken"

    with pytest.raises(ValidationError):
        RecordingSegmentRead.model_validate(payload)


def test_phase_four_migration_rejects_recording_segment_with_mismatched_camera_and_stream_session(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase4_recordings_pair_integrity.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)

    command.upgrade(build_alembic_config(), "head")

    engine = build_engine(database_url)
    try:
        with engine.begin() as connection:
            assert connection.scalar(text("PRAGMA foreign_keys")) == 1

            connection.execute(
                text(
                    """
                    INSERT INTO cameras (id, slug, name, source_type, source_uri, status)
                    VALUES
                        (1, 'cam-01', 'Camera 01', 'file', 'runtime/demo/streams/cam-01.mp4', 'idle'),
                        (2, 'cam-02', 'Camera 02', 'file', 'runtime/demo/streams/cam-02.mp4', 'idle')
                    """
                )
            )
            connection.execute(
                text(
                    """
                    INSERT INTO stream_sessions (
                        id,
                        camera_id,
                        status,
                        health_state,
                        reconnect_attempts,
                        reconnect_backoff_seconds,
                        normalized_source
                    )
                    VALUES (
                        10,
                        1,
                        'running',
                        'healthy',
                        0,
                        5,
                        '{"source_type":"file"}'
                    )
                    """
                )
            )

            with pytest.raises(IntegrityError):
                connection.execute(
                    text(
                        """
                        INSERT INTO recording_segments (
                            id,
                            camera_id,
                            stream_session_id,
                            segment_index,
                            start_timestamp,
                            end_timestamp,
                            local_path,
                            container,
                            codec,
                            fps,
                            frame_count,
                            duration_seconds,
                            status,
                            integrity_flag
                        )
                        VALUES (
                            1,
                            2,
                            10,
                            0,
                            '2026-03-29 08:00:00+00:00',
                            '2026-03-29 08:00:15+00:00',
                            'runtime/recordings/cam-02/segment-0000',
                            'jpeg_sequence',
                            'jpeg',
                            12.5,
                            188,
                            15.0,
                            'finalized',
                            'ok'
                        )
                        """
                    )
                )
    finally:
        engine.dispose()


def test_phase_four_recording_segment_uses_stream_session_camera_assignment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase4_recordings_relationship_assignment.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)

    command.upgrade(build_alembic_config(), "head")

    engine = configure_session_local(database_url)

    try:
        with SessionLocal() as session:
            camera = Camera(
                slug="cam-01",
                name="Camera 01",
                source_type="file",
                source_uri="runtime/demo/streams/cam-01.mp4",
            )
            stream_session = StreamSession(
                status="running",
                health_state="healthy",
                reconnect_backoff_seconds=5,
                normalized_source={"source_type": "file"},
            )
            camera.stream_sessions.append(stream_session)
            session.add(camera)
            session.commit()

            segment = RecordingSegment(
                stream_session=stream_session,
                segment_index=0,
                start_timestamp=datetime(2026, 3, 29, 8, 0, tzinfo=UTC),
                end_timestamp=datetime(2026, 3, 29, 8, 0, 15, tzinfo=UTC),
                local_path="runtime/recordings/cam-01/segment-0000",
                container="jpeg_sequence",
                codec="jpeg",
                fps=12.5,
                frame_count=188,
                duration_seconds=15.0,
                status="finalized",
                integrity_flag="ok",
            )
            session.add(segment)
            session.commit()
            session.refresh(segment)

            assert segment.camera_id == camera.id
            assert segment.stream_session_id == stream_session.id
            assert segment.camera is not None
            assert segment.camera.id == camera.id
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    ("column_name", "invalid_value"),
    [
        ("status", "typo"),
        ("integrity_flag", "broken"),
    ],
)
def test_phase_four_migration_rejects_invalid_recording_segment_enum_values(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, column_name: str, invalid_value: str
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / f'phase4_recordings_invalid_{column_name}.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)

    command.upgrade(build_alembic_config(), "head")

    engine = build_engine(database_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO cameras (id, slug, name, source_type, source_uri, status)
                    VALUES (1, 'cam-01', 'Camera 01', 'file', 'runtime/demo/streams/cam-01.mp4', 'idle')
                    """
                )
            )
            connection.execute(
                text(
                    """
                    INSERT INTO stream_sessions (
                        id,
                        camera_id,
                        status,
                        health_state,
                        reconnect_attempts,
                        reconnect_backoff_seconds,
                        normalized_source
                    )
                    VALUES (
                        10,
                        1,
                        'running',
                        'healthy',
                        0,
                        5,
                        '{"source_type":"file"}'
                    )
                    """
                )
            )

            insert_values = recording_segment_payload()
            insert_values["stream_session_id"] = 10
            insert_values[column_name] = invalid_value
            insert_values["start_timestamp"] = "2026-03-29 08:00:00+00:00"
            insert_values["end_timestamp"] = "2026-03-29 08:00:15+00:00"
            insert_values["retention_expires_at"] = "2026-04-05 08:00:15+00:00"

            with pytest.raises(IntegrityError):
                connection.execute(
                    text(
                        """
                        INSERT INTO recording_segments (
                            id,
                            camera_id,
                            stream_session_id,
                            segment_index,
                            start_timestamp,
                            end_timestamp,
                            local_path,
                            container,
                            codec,
                            fps,
                            frame_count,
                            duration_seconds,
                            status,
                            integrity_flag,
                            last_error,
                            retention_expires_at
                        )
                        VALUES (
                            :id,
                            :camera_id,
                            :stream_session_id,
                            :segment_index,
                            :start_timestamp,
                            :end_timestamp,
                            :local_path,
                            :container,
                            :codec,
                            :fps,
                            :frame_count,
                            :duration_seconds,
                            :status,
                            :integrity_flag,
                            :last_error,
                            :retention_expires_at
                        )
                        """
                    ),
                    insert_values,
                )
    finally:
        engine.dispose()
