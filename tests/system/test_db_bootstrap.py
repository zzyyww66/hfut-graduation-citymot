import configparser
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from apps.api.db.base import Base
from apps.api.db.models import SystemInfo
from apps.api.db.session import SessionLocal, build_engine, configure_session_local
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


def sqlite_url(db_path: Path) -> str:
    return f"sqlite+pysqlite:///{db_path}"


def build_alembic_config() -> Config:
    return Config("alembic.ini")


def test_system_info_table_is_registered() -> None:
    assert SystemInfo.__tablename__ == "system_info"
    assert "system_info" in Base.metadata.tables

    table = Base.metadata.tables["system_info"]

    assert list(table.primary_key.columns.keys()) == ["id"]
    assert table.c.id.default is not None
    assert table.c.id.default.arg == 1
    assert table.c.app_name.nullable is False
    assert table.c.app_name.unique is True
    assert table.c.app_name.type.length == 128
    assert table.c.phase_label.nullable is False
    assert table.c.phase_label.type.length == 64
    assert table.c.created_at.nullable is False
    assert table.c.created_at.server_default is not None


def test_build_engine_accepts_sqlite_for_local_smoke() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")

    try:
        assert engine.url.render_as_string(hide_password=False) == "sqlite+pysqlite:///:memory:"
    finally:
        engine.dispose()


def test_build_engine_enables_sqlite_foreign_keys() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")

    try:
        with engine.connect() as connection:
            assert connection.scalar(text("PRAGMA foreign_keys")) == 1
    finally:
        engine.dispose()


def test_sessionlocal_starts_bound_to_settings_database_url() -> None:
    bind = SessionLocal.kw.get("bind")

    try:
        assert bind is not None
        assert bind.url.render_as_string(hide_password=False) == get_settings().database_url
        with SessionLocal() as session:
            bind = session.get_bind()
            assert bind is not None
            assert bind.url.render_as_string(hide_password=False) == get_settings().database_url
    finally:
        if bind is not None:
            bind.dispose()


def test_configure_session_local_rebinds_factory_from_current_settings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    database_url = sqlite_url(tmp_path / "rebind.db")
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)

    engine = configure_session_local()

    try:
        assert SessionLocal.kw.get("bind") is engine
        with SessionLocal() as session:
            bind = session.get_bind()
            assert bind is not None
            assert bind.url.render_as_string(hide_password=False) == database_url
    finally:
        engine.dispose()


def test_alembic_upgrade_uses_settings_database_url_and_bootstraps_system_info(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    database_url = sqlite_url(tmp_path / "phase1.db")
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)

    command.upgrade(build_alembic_config(), "head")

    engine = configure_session_local()

    try:
        assert "system_info" in inspect(engine).get_table_names()

        with SessionLocal() as session:
            row = SystemInfo(app_name="City MOT Platform", phase_label="phase-1-foundation")

            session.add(row)
            session.commit()
            session.refresh(row)

            assert row.id == 1
    finally:
        engine.dispose()


def test_system_info_rejects_second_bootstrap_insert(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    database_url = sqlite_url(tmp_path / "phase1.db")
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)

    command.upgrade(build_alembic_config(), "head")

    engine = configure_session_local()

    try:
        with SessionLocal() as session:
            session.add(SystemInfo(app_name="City MOT Platform", phase_label="phase-1-foundation"))
            session.commit()

            session.add(SystemInfo(app_name="City MOT Platform Second", phase_label="phase-1-foundation"))

            with pytest.raises(IntegrityError):
                session.commit()

            session.rollback()
    finally:
        engine.dispose()


def test_alembic_downgrade_drops_system_info_table(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    database_url = sqlite_url(tmp_path / "phase1.db")
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    alembic_config = build_alembic_config()

    command.upgrade(alembic_config, "head")
    command.downgrade(alembic_config, "base")

    engine = build_engine(database_url)

    try:
        assert "system_info" not in inspect(engine).get_table_names()
    finally:
        engine.dispose()


def test_alembic_logger_does_not_propagate_to_root() -> None:
    parser = configparser.ConfigParser()
    parser.read("alembic.ini")

    assert parser.has_option("logger_alembic", "propagate") is False
