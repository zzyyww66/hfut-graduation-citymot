from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from apps.api.db.base import Base
from apps.api.db.models import RecordingSegment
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
