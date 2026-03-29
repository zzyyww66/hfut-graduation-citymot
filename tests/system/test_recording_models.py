from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy import create_engine, inspect

from apps.api.db.base import Base
from apps.api.db.models import RecordingSegment
from apps.api.recordings.schemas import RecordingSegmentRead
from apps.api.settings import Settings, get_settings


@pytest.fixture(autouse=True)
def clear_settings_cache() -> None:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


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

        assert {
            "ix_recording_segments_camera_id",
            "ix_recording_segments_stream_session_id",
            "ix_recording_segments_start_timestamp",
            "ix_recording_segments_end_timestamp",
            "ix_recording_segments_retention_expires_at",
        } <= index_names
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
