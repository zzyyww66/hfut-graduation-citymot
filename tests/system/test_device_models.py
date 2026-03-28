from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from apps.api.db.base import Base
from apps.api.db.models import Camera, CameraGroup, EdgeNode, StreamSession, camera_group_members
from apps.api.settings import Settings, get_settings


PHASE_THREE_TABLES = {
    "edge_nodes",
    "cameras",
    "camera_groups",
    "camera_group_members",
    "stream_sessions",
}

PHASE_THREE_ENV_KEYS = (
    "CITYMOT_SIMULATED_EDGE_ROOT",
    "CITYMOT_RTSP_CONNECT_TIMEOUT_SECONDS",
    "CITYMOT_STREAM_RECONNECT_BACKOFF_SECONDS",
)


@pytest.fixture(autouse=True)
def clear_settings_cache() -> None:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def build_alembic_config() -> Config:
    return Config("alembic.ini")


def clear_phase_three_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in PHASE_THREE_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def test_phase_three_settings_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CITYMOT_SIMULATED_EDGE_ROOT", "runtime/override")
    monkeypatch.setenv("CITYMOT_RTSP_CONNECT_TIMEOUT_SECONDS", "99")
    monkeypatch.setenv("CITYMOT_STREAM_RECONNECT_BACKOFF_SECONDS", "13")
    clear_phase_three_env(monkeypatch)

    settings = Settings(_env_file=None)

    assert settings.simulated_edge_root == Path("runtime/demo/duke")
    assert settings.rtsp_connect_timeout_seconds == 10
    assert settings.stream_reconnect_backoff_seconds == 5


def test_phase_three_tables_are_registered() -> None:
    assert PHASE_THREE_TABLES <= set(Base.metadata.tables)
    assert EdgeNode.__tablename__ == "edge_nodes"
    assert Camera.__tablename__ == "cameras"
    assert CameraGroup.__tablename__ == "camera_groups"
    assert StreamSession.__tablename__ == "stream_sessions"
    assert camera_group_members.name == "camera_group_members"


def test_phase_three_migration_creates_device_tables(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase3_devices.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)

    command.upgrade(build_alembic_config(), "head")

    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        assert PHASE_THREE_TABLES <= set(inspector.get_table_names())
    finally:
        engine.dispose()
