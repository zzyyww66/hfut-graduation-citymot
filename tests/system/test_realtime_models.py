from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from apps.api.db.base import Base
from apps.api.db.models import PlatformRuntimeEvent, RealtimeOperatorPreference
from apps.api.realtime import (
    HLS_MEDIA_PROFILES,
    REALTIME_EVENT_SEVERITIES,
    REALTIME_EVENT_SOURCES,
    REALTIME_FOCUS_MODES,
    REALTIME_WS_EVENT_TYPES,
)
from apps.api.realtime.tickets import decode_media_ticket, decode_ws_ticket, issue_media_ticket, issue_ws_ticket
from apps.api.settings import get_settings


@pytest.fixture(autouse=True)
def clear_settings_cache() -> None:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def build_alembic_config() -> Config:
    return Config("alembic.ini")


def clear_phase_six_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "CITYMOT_AUTH_SECRET_KEY",
        "CITYMOT_REALTIME_HLS_ROOT",
        "CITYMOT_REALTIME_WS_TICKET_TTL_SECONDS",
        "CITYMOT_REALTIME_MEDIA_TICKET_TTL_SECONDS",
        "CITYMOT_REALTIME_EVENT_LIMIT",
        "CITYMOT_REALTIME_HLS_SEGMENT_SECONDS",
        "CITYMOT_REALTIME_HLS_PLAYLIST_LENGTH",
        "CITYMOT_REALTIME_HLS_TILE_WIDTH",
        "CITYMOT_REALTIME_HLS_TILE_HEIGHT",
        "CITYMOT_REALTIME_HLS_PRIMARY_WIDTH",
        "CITYMOT_REALTIME_HLS_PRIMARY_HEIGHT",
    ):
        monkeypatch.delenv(key, raising=False)


def test_phase_six_realtime_constants_are_canonical() -> None:
    assert REALTIME_FOCUS_MODES == ("manual_locked", "manual_with_auto_follow", "auto_follow")
    assert REALTIME_EVENT_SOURCES == ("result", "platform")
    assert REALTIME_EVENT_SEVERITIES == ("info", "warning", "critical")
    assert HLS_MEDIA_PROFILES == ("tile", "primary")
    assert REALTIME_WS_EVENT_TYPES == (
        "dashboard.snapshot.refreshed",
        "channel.updated",
        "focus.updated",
        "event.created",
        "overlay.updated",
        "media.status.changed",
    )


def test_phase_six_tables_are_registered() -> None:
    assert "realtime_operator_preferences" in Base.metadata.tables
    assert "platform_runtime_events" in Base.metadata.tables
    assert RealtimeOperatorPreference.__tablename__ == "realtime_operator_preferences"
    assert PlatformRuntimeEvent.__tablename__ == "platform_runtime_events"
    assert set(RealtimeOperatorPreference.__table__.c.keys()) >= {
        "user_id",
        "focus_mode",
        "locked_camera_id",
        "last_manual_camera_id",
        "auto_follow_enabled",
        "last_manual_override_at",
        "last_focus_changed_at",
        "updated_at",
    }
    assert set(PlatformRuntimeEvent.__table__.c.keys()) >= {
        "id",
        "camera_id",
        "stream_session_id",
        "event_type",
        "source_kind",
        "severity",
        "title",
        "detail",
        "focus_recommended",
        "focus_reason",
        "occurred_at",
        "created_at",
    }


def test_phase_six_ws_ticket_round_trip(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_phase_six_env(monkeypatch)
    monkeypatch.setenv("CITYMOT_AUTH_SECRET_KEY", "phase6-secret-key-with-32-bytes!!")

    ticket = issue_ws_ticket(user_id=7)
    payload = decode_ws_ticket(ticket)

    assert payload.user_id == 7
    assert payload.audience == "realtime-ws"
    assert payload.camera_id is None
    assert payload.profile is None
    assert payload.stream_session_id is None


def test_phase_six_media_ticket_round_trip(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_phase_six_env(monkeypatch)
    monkeypatch.setenv("CITYMOT_AUTH_SECRET_KEY", "phase6-secret-key-with-32-bytes!!")

    ticket = issue_media_ticket(user_id=7, camera_id=3, profile="tile", stream_session_id=11)
    payload = decode_media_ticket(ticket)

    assert payload.user_id == 7
    assert payload.audience == "realtime-media"
    assert payload.camera_id == 3
    assert payload.profile == "tile"
    assert payload.stream_session_id == 11


def test_phase_six_tickets_require_auth_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_phase_six_env(monkeypatch)

    with pytest.raises(RuntimeError, match="CITYMOT_AUTH_SECRET_KEY must be configured for realtime tickets"):
        issue_ws_ticket(user_id=7)


def test_phase_six_migration_creates_realtime_tables(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    clear_phase_six_env(monkeypatch)
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase6_realtime.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)

    command.upgrade(build_alembic_config(), "head")

    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        preference_columns = {column["name"] for column in inspector.get_columns("realtime_operator_preferences")}
        event_columns = {column["name"] for column in inspector.get_columns("platform_runtime_events")}

        assert {
            "user_id",
            "focus_mode",
            "locked_camera_id",
            "last_manual_camera_id",
            "auto_follow_enabled",
            "last_manual_override_at",
            "last_focus_changed_at",
            "updated_at",
        } <= preference_columns
        assert {
            "id",
            "camera_id",
            "stream_session_id",
            "event_type",
            "source_kind",
            "severity",
            "title",
            "detail",
            "focus_recommended",
            "focus_reason",
            "occurred_at",
            "created_at",
        } <= event_columns
    finally:
        engine.dispose()
