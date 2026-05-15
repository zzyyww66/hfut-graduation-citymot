from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy import create_engine, inspect, select

from apps.api.db.base import Base
from apps.api.db.models import Camera, CameraGroup, EdgeNode, StreamSession, camera_group_members
from apps.api.db.session import SessionLocal, configure_session_local
from apps.api.devices.schemas import CameraCreate
from apps.api.devices.service import DEMO_HIDDEN_CAMERA_CONFIG_KEY, create_camera, list_cameras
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


@pytest.fixture(autouse=True)
def restore_session_local_bind() -> None:
    original_bind = SessionLocal.kw.get("bind")
    yield
    SessionLocal.configure(bind=original_bind)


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

    assert settings.simulated_edge_root == Path("runtime/demo/streams")
    assert settings.rtsp_connect_timeout_seconds == 10
    assert settings.stream_reconnect_backoff_seconds == 5
    assert settings.stream_health_poll_interval_seconds == 1.0


@pytest.mark.parametrize(
    ("env_key", "invalid_value"),
    [
        ("CITYMOT_RTSP_CONNECT_TIMEOUT_SECONDS", "0"),
        ("CITYMOT_RTSP_CONNECT_TIMEOUT_SECONDS", "-1"),
        ("CITYMOT_STREAM_RECONNECT_BACKOFF_SECONDS", "0"),
        ("CITYMOT_STREAM_RECONNECT_BACKOFF_SECONDS", "-1"),
    ],
)
def test_phase_three_settings_reject_non_positive_durations(
    monkeypatch: pytest.MonkeyPatch, env_key: str, invalid_value: str
) -> None:
    clear_phase_three_env(monkeypatch)
    monkeypatch.setenv(env_key, invalid_value)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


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
        table_names = set(inspector.get_table_names())

        assert PHASE_THREE_TABLES <= table_names
        assert any(
            set(constraint["column_names"]) == {"slug"} for constraint in inspector.get_unique_constraints("edge_nodes")
        )
        assert any(
            set(constraint["column_names"]) == {"name"} for constraint in inspector.get_unique_constraints("edge_nodes")
        )
        assert any(set(constraint["column_names"]) == {"slug"} for constraint in inspector.get_unique_constraints("cameras"))
        assert any(
            set(constraint["column_names"]) == {"slug"} for constraint in inspector.get_unique_constraints("camera_groups")
        )

        camera_columns = {column["name"]: column for column in inspector.get_columns("cameras")}
        assert camera_columns["source_type"]["nullable"] is False
        assert camera_columns["source_uri"]["nullable"] is False
        assert camera_columns["status"]["nullable"] is False
        assert camera_columns["status"]["default"] is not None
        assert camera_columns["created_at"]["nullable"] is False
        assert camera_columns["created_at"]["default"] is not None

        stream_session_columns = {column["name"]: column for column in inspector.get_columns("stream_sessions")}
        assert stream_session_columns["camera_id"]["nullable"] is False
        assert stream_session_columns["reconnect_attempts"]["nullable"] is False
        assert stream_session_columns["reconnect_attempts"]["default"] is not None
        assert stream_session_columns["reconnect_backoff_seconds"]["nullable"] is False
        assert stream_session_columns["normalized_source"]["nullable"] is False
        assert stream_session_columns["started_at"]["nullable"] is False
        assert stream_session_columns["started_at"]["default"] is not None
        assert "last_heartbeat_at" in stream_session_columns

        assert any(
            foreign_key["constrained_columns"] == ["edge_node_id"]
            and foreign_key["referred_table"] == "edge_nodes"
            and foreign_key.get("options", {}).get("ondelete") == "SET NULL"
            for foreign_key in inspector.get_foreign_keys("cameras")
        )
        assert any(
            foreign_key["constrained_columns"] == ["camera_group_id"]
            and foreign_key["referred_table"] == "camera_groups"
            and foreign_key.get("options", {}).get("ondelete") == "CASCADE"
            for foreign_key in inspector.get_foreign_keys("camera_group_members")
        )
        assert any(
            foreign_key["constrained_columns"] == ["camera_id"]
            and foreign_key["referred_table"] == "cameras"
            and foreign_key.get("options", {}).get("ondelete") == "CASCADE"
            for foreign_key in inspector.get_foreign_keys("camera_group_members")
        )
        assert any(
            foreign_key["constrained_columns"] == ["camera_id"]
            and foreign_key["referred_table"] == "cameras"
            and foreign_key.get("options", {}).get("ondelete") == "CASCADE"
            for foreign_key in inspector.get_foreign_keys("stream_sessions")
        )
    finally:
        engine.dispose()


def test_phase_three_deleting_camera_removes_stream_sessions(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase3_delete_camera.db'}"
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
            camera.stream_sessions.append(
                StreamSession(
                    status="running",
                    health_state="healthy",
                    reconnect_backoff_seconds=5,
                    normalized_source={"source_type": "file"},
                )
            )
            session.add(camera)
            session.commit()

            session.delete(camera)
            session.commit()

            assert session.scalar(select(Camera.id).where(Camera.slug == "cam-01")) is None
            assert session.scalar(select(StreamSession.id)) is None
    finally:
        engine.dispose()


def test_list_cameras_filters_demo_hidden_rows(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase3_hidden_camera.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)

    command.upgrade(build_alembic_config(), "head")

    engine = configure_session_local(database_url)

    try:
        with SessionLocal() as session:
            visible = Camera(
                slug="demo-14",
                name="Demo Camera 14",
                source_type="simulated_edge",
                source_uri="demo-14",
            )
            hidden = Camera(
                slug="demo-14__hidden__2_20260504120000",
                name="Demo Camera 14 (hidden)",
                source_type="simulated_edge",
                source_uri="demo-14",
                config={
                    DEMO_HIDDEN_CAMERA_CONFIG_KEY: {
                        "original_slug": "demo-14",
                        "hidden_at": "2026-05-04T12:00:00Z",
                    }
                },
            )
            session.add_all([visible, hidden])
            session.commit()

            assert [camera.slug for camera in list_cameras(session)] == ["demo-14"]
            assert {
                camera.slug for camera in list_cameras(session, include_demo_hidden=True)
            } == {"demo-14", "demo-14__hidden__2_20260504120000"}
    finally:
        engine.dispose()


def test_create_camera_restores_hidden_demo_camera(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase3_restore_hidden_camera.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)

    command.upgrade(build_alembic_config(), "head")

    engine = configure_session_local(database_url)

    try:
        with SessionLocal() as session:
            edge_node = EdgeNode(slug="demo-node", name="Demo Node", node_type="simulated_edge")
            shallow_hidden = Camera(
                slug="demo-14__hidden__3_20260504130000",
                name="Demo Camera 14 (shallow hidden)",
                source_type="simulated_edge",
                source_uri="demo-14",
                status="stopped",
                config={
                    DEMO_HIDDEN_CAMERA_CONFIG_KEY: {
                        "original_slug": "demo-14",
                        "hidden_at": "2026-05-04T13:00:00Z",
                    }
                },
            )
            hidden = Camera(
                slug="demo-14__hidden__2_20260504120000",
                name="Demo Camera 14 (hidden)",
                source_type="simulated_edge",
                source_uri="demo-14",
                status="stopped",
                last_error="Hidden for demo reset.",
                config={
                    DEMO_HIDDEN_CAMERA_CONFIG_KEY: {
                        "original_slug": "demo-14",
                        "hidden_at": "2026-05-04T12:00:00Z",
                    }
                },
            )
            hidden.stream_sessions.append(
                StreamSession(
                    status="stopped",
                    health_state="stopped",
                    reconnect_backoff_seconds=5,
                    normalized_source={"source_type": "simulated_edge"},
                )
            )
            session.add_all([edge_node, shallow_hidden, hidden])
            session.commit()
            hidden_id = hidden.id
            stream_session_ids = [stream_session.id for stream_session in hidden.stream_sessions]
            edge_node_id = edge_node.id

            restored = create_camera(
                session,
                CameraCreate(
                    slug="teacher-demo-camera",
                    name="课堂演示摄像头",
                    edge_node_id=edge_node_id,
                    source_type="simulated_edge",
                    source_uri="demo-14",
                ),
            )

            assert restored.id == hidden_id
            assert restored.slug == "teacher-demo-camera"
            assert restored.name == "课堂演示摄像头"
            assert restored.edge_node_id == edge_node_id
            assert restored.source_uri == "demo-14"
            assert restored.status == "idle"
            assert restored.last_error is None
            assert restored.config is None
            assert [stream_session.id for stream_session in restored.stream_sessions] == stream_session_ids
            assert {camera.slug for camera in list_cameras(session)} == {"teacher-demo-camera"}
            assert session.scalar(select(Camera.id).where(Camera.slug == "demo-14__hidden__2_20260504120000")) is None
    finally:
        engine.dispose()
