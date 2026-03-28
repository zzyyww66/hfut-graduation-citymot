from pathlib import Path
import tomllib

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from apps.api.db.base import Base
from apps.api.db.models.auth import (
    AuditLog,
    Permission,
    Role,
    User,
    role_permissions,
    user_roles,
)
from apps.api.settings import get_settings


@pytest.fixture(autouse=True)
def clear_settings_cache() -> None:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_phase_two_security_tables_are_registered() -> None:
    assert {"users", "roles", "permissions", "user_roles", "role_permissions", "audit_logs"} <= set(
        Base.metadata.tables
    )
    assert User.__tablename__ == "users"
    assert Role.__tablename__ == "roles"
    assert Permission.__tablename__ == "permissions"
    assert AuditLog.__tablename__ == "audit_logs"
    assert user_roles.name == "user_roles"
    assert role_permissions.name == "role_permissions"


def test_phase_two_auth_dependency_matches_supported_python_metadata() -> None:
    pyproject = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
    project = pyproject["project"]
    classifiers = set(project["classifiers"])
    system_extra = set(project["optional-dependencies"]["system"])

    assert project["requires-python"] == ">=3.10,<3.13"
    assert "Programming Language :: Python :: 3.9" not in classifiers
    assert "pwdlib[argon2]>=0.3.0" in system_extra


def test_phase_two_migration_creates_security_tables(monkeypatch, tmp_path: Path) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase2_models.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)

    command.upgrade(Config("alembic.ini"), "head")

    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        assert {"users", "roles", "permissions", "user_roles", "role_permissions", "audit_logs"} <= set(
            inspector.get_table_names()
        )
    finally:
        engine.dispose()
