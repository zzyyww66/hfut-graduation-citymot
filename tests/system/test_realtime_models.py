from datetime import UTC, datetime, timedelta
from pathlib import Path

import jwt
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import ForeignKeyConstraint, UniqueConstraint, create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from apps.api.db.base import Base
from apps.api.db.models import PlatformRuntimeEvent, RealtimeOperatorPreference
from apps.api.db.session import build_engine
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


def encode_signed_ticket(monkeypatch: pytest.MonkeyPatch, payload: dict[str, object]) -> str:
    clear_phase_six_env(monkeypatch)
    monkeypatch.setenv("CITYMOT_AUTH_SECRET_KEY", "phase6-secret-key-with-32-bytes!!")
    now = datetime.now(UTC)
    signed_payload = {
        "iat": now,
        "exp": now + timedelta(minutes=5),
        **payload,
    }
    return jwt.encode(signed_payload, "phase6-secret-key-with-32-bytes!!", algorithm="HS256")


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
    assert tuple(PlatformRuntimeEvent.__table__.c.source_kind.type.enums) == ("platform",)
    event_foreign_keys = {
        (
            tuple(column.name for column in constraint.columns),
            tuple(element.column.name for element in constraint.elements),
            tuple(element.column.table.name for element in constraint.elements),
        )
        for constraint in PlatformRuntimeEvent.__table__.constraints
        if isinstance(constraint, ForeignKeyConstraint)
    }
    assert (
        ("camera_id", "stream_session_id"),
        ("camera_id", "id"),
        ("stream_sessions", "stream_sessions"),
    ) in event_foreign_keys


def test_phase_six_platform_runtime_events_define_a_unique_signature_key() -> None:
    assert "signature_key" in PlatformRuntimeEvent.__table__.c.keys()
    unique_constraints = {
        tuple(constraint.columns.keys())
        for constraint in PlatformRuntimeEvent.__table__.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    assert ("signature_key",) in unique_constraints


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


@pytest.mark.parametrize(("claim_name", "claim_value"), [("sub", "operator-seven"), ("sub", [])])
def test_phase_six_ws_ticket_rejects_malformed_signed_subject(
    monkeypatch: pytest.MonkeyPatch, claim_name: str, claim_value: object
) -> None:
    ticket = encode_signed_ticket(
        monkeypatch,
        {
            claim_name: claim_value,
            "aud": "realtime-ws",
        },
    )

    with pytest.raises(jwt.InvalidTokenError):
        decode_ws_ticket(ticket)


@pytest.mark.parametrize(
    ("claim_name", "claim_value"),
    [("sub", "operator-seven"), ("camera_id", "camera-three"), ("stream_session_id", "session-eleven")],
)
def test_phase_six_media_ticket_rejects_malformed_signed_numeric_claims(
    monkeypatch: pytest.MonkeyPatch, claim_name: str, claim_value: object
) -> None:
    ticket = encode_signed_ticket(
        monkeypatch,
        {
            "sub": "7",
            "aud": "realtime-media",
            "camera_id": 3,
            "profile": "tile",
            "stream_session_id": 11,
            claim_name: claim_value,
        },
    )

    with pytest.raises(jwt.InvalidTokenError):
        decode_media_ticket(ticket)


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
        event_foreign_keys = {
            (
                tuple(foreign_key["constrained_columns"]),
                tuple(foreign_key["referred_columns"]),
                foreign_key["referred_table"],
            )
            for foreign_key in inspector.get_foreign_keys("platform_runtime_events")
        }
        event_unique_constraints = {
            tuple(constraint["column_names"])
            for constraint in inspector.get_unique_constraints("platform_runtime_events")
        }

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
            "signature_key",
            "focus_recommended",
            "focus_reason",
            "occurred_at",
            "created_at",
        } <= event_columns
        assert (
            ("camera_id", "stream_session_id"),
            ("camera_id", "id"),
            "stream_sessions",
        ) in event_foreign_keys
        assert ("signature_key",) in event_unique_constraints
    finally:
        engine.dispose()


def test_phase_six_migration_backfills_signature_keys_and_dedupes_existing_platform_events(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    clear_phase_six_env(monkeypatch)
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase6_realtime_backfill.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)

    command.upgrade(build_alembic_config(), "20260330_0008")

    engine = build_engine(database_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO platform_runtime_events (
                        id,
                        camera_id,
                        stream_session_id,
                        event_type,
                        source_kind,
                        severity,
                        title,
                        detail,
                        focus_recommended,
                        focus_reason,
                        occurred_at
                    )
                    VALUES
                        (
                            1,
                            NULL,
                            NULL,
                            'recorder_stale',
                            'platform',
                            'warning',
                            'Recorder stale',
                            'shared duplicate detail',
                            0,
                            NULL,
                            '2026-03-30 08:30:05+00:00'
                        ),
                        (
                            2,
                            NULL,
                            NULL,
                            'recorder_stale',
                            'platform',
                            'warning',
                            'Recorder stale',
                            'shared duplicate detail',
                            0,
                            NULL,
                            '2026-03-30 08:30:06+00:00'
                        )
                    """
                )
            )
    finally:
        engine.dispose()

    command.upgrade(build_alembic_config(), "head")

    engine = build_engine(database_url)
    try:
        with engine.connect() as connection:
            rows = connection.execute(
                text(
                    """
                    SELECT id, signature_key
                    FROM platform_runtime_events
                    ORDER BY occurred_at ASC, id ASC
                    """
                )
            ).mappings().all()
    finally:
        engine.dispose()

    assert len(rows) == 1
    assert rows[0]["id"] == 2
    assert rows[0]["signature_key"]


def test_phase_six_migration_rejects_non_platform_event_source(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    clear_phase_six_env(monkeypatch)
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase6_realtime_invalid_source.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)

    command.upgrade(build_alembic_config(), "head")

    engine = build_engine(database_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO platform_runtime_events (
                        id,
                        camera_id,
                        stream_session_id,
                        event_type,
                        source_kind,
                        severity,
                        title,
                        detail,
                        signature_key,
                        focus_recommended,
                        focus_reason,
                        occurred_at
                    )
                    VALUES (
                        1,
                        NULL,
                        NULL,
                        'recorder_stale',
                        'result',
                        'warning',
                        'Recorder stale',
                        'unexpected result source',
                        '0000000000000000000000000000000000000000000000000000000000000001',
                        0,
                        NULL,
                        '2026-03-30 08:30:05+00:00'
                    )
                    """
                )
            )
    except IntegrityError:
        pass
    else:
        pytest.fail("platform_runtime_events.source_kind accepted a non-platform value")
    finally:
        engine.dispose()


def test_phase_six_migration_rejects_mismatched_camera_and_stream_session(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    clear_phase_six_env(monkeypatch)
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase6_realtime_mismatched_camera_session.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)

    command.upgrade(build_alembic_config(), "head")

    engine = build_engine(database_url)
    try:
        with engine.begin() as connection:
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
                        INSERT INTO platform_runtime_events (
                            id,
                            camera_id,
                            stream_session_id,
                            event_type,
                            source_kind,
                            severity,
                            title,
                            detail,
                            signature_key,
                            focus_recommended,
                            focus_reason,
                            occurred_at
                        )
                        VALUES (
                            1,
                            2,
                            10,
                            'recorder_stale',
                            'platform',
                            'warning',
                            'Recorder stale',
                            'camera/session mismatch',
                            '0000000000000000000000000000000000000000000000000000000000000002',
                            0,
                            NULL,
                            '2026-03-30 08:30:05+00:00'
                        )
                        """
                    )
                )
    finally:
        engine.dispose()
