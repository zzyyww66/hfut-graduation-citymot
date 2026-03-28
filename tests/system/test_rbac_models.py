from importlib.metadata import metadata, requires
from pathlib import Path
from time import sleep

import pytest
from alembic import command
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy import create_engine, inspect, text

from apps.api.db.base import Base
from apps.api.db.models.auth import (
    AuditLog,
    Permission,
    Role,
    User,
    role_permissions,
    user_roles,
)
from apps.api.settings import Settings, get_settings

AUTH_ENV_KEYS = (
    "CITYMOT_AUTH_SECRET_KEY",
    "CITYMOT_AUTH_ALGORITHM",
    "CITYMOT_AUTH_ACCESS_TOKEN_TTL_MINUTES",
    "CITYMOT_BOOTSTRAP_ADMIN_EMAIL",
    "CITYMOT_BOOTSTRAP_ADMIN_PASSWORD",
    "CITYMOT_BOOTSTRAP_ADMIN_NAME",
)


@pytest.fixture(autouse=True)
def clear_settings_cache() -> None:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def build_alembic_config() -> Config:
    return Config("alembic.ini")


def clear_auth_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in AUTH_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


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
    assert Base.metadata.tables["users"].c.email.unique is True
    assert Base.metadata.tables["users"].c.updated_at.onupdate is not None


def test_phase_two_auth_dependency_matches_supported_python_metadata() -> None:
    project_metadata = metadata("boxmot")
    classifiers = set(project_metadata.get_all("Classifier", []))
    requirement_strings = requires("boxmot") or []

    assert set(project_metadata["Requires-Python"].split(",")) == {">=3.10", "<3.13"}
    assert "Programming Language :: Python :: 3.9" not in classifiers
    assert any(req.startswith("pyjwt>=2.10.1") and "extra == 'system'" in req for req in requirement_strings)
    assert any(req.startswith("pwdlib[argon2]>=0.3.0") and "extra == 'system'" in req for req in requirement_strings)
    assert any(req.startswith("email-validator>=2.2.0") and "extra == 'system'" in req for req in requirement_strings)


def test_phase_two_auth_settings_default_to_safe_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CITYMOT_AUTH_ALGORITHM", "HS512")
    monkeypatch.setenv("CITYMOT_AUTH_ACCESS_TOKEN_TTL_MINUTES", "5")
    clear_auth_env(monkeypatch)

    settings = Settings(_env_file=None)

    assert settings.auth_secret_key is None
    assert settings.bootstrap_admin_email is None
    assert settings.bootstrap_admin_password is None
    assert settings.auth_algorithm == "HS256"
    assert settings.auth_access_token_ttl_minutes == 60
    assert settings.bootstrap_admin_name == "System Administrator"


def test_phase_two_auth_settings_validate_bootstrap_email(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_auth_env(monkeypatch)
    monkeypatch.setenv("CITYMOT_BOOTSTRAP_ADMIN_EMAIL", "not-an-email")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_phase_two_migration_creates_security_tables(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase2_models.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)

    command.upgrade(build_alembic_config(), "head")

    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        table_names = set(inspector.get_table_names())
        assert {"users", "roles", "permissions", "user_roles", "role_permissions", "audit_logs"} <= table_names

        user_columns = {column["name"]: column for column in inspector.get_columns("users")}
        assert user_columns["email"]["nullable"] is False
        assert user_columns["created_at"]["nullable"] is False
        assert user_columns["created_at"]["default"] is not None
        assert user_columns["updated_at"]["nullable"] is False
        assert user_columns["updated_at"]["default"] is not None

        assert any(set(constraint["column_names"]) == {"email"} for constraint in inspector.get_unique_constraints("users"))
        assert any(set(constraint["column_names"]) == {"slug"} for constraint in inspector.get_unique_constraints("roles"))
        assert any(set(constraint["column_names"]) == {"name"} for constraint in inspector.get_unique_constraints("roles"))
        assert any(
            set(constraint["column_names"]) == {"slug"} for constraint in inspector.get_unique_constraints("permissions")
        )
        assert inspector.get_pk_constraint("user_roles")["constrained_columns"] == ["user_id", "role_id"]
        assert inspector.get_pk_constraint("role_permissions")["constrained_columns"] == ["role_id", "permission_id"]
        assert any(
            foreign_key["constrained_columns"] == ["actor_user_id"]
            and foreign_key["referred_table"] == "users"
            and foreign_key.get("options", {}).get("ondelete") == "SET NULL"
            for foreign_key in inspector.get_foreign_keys("audit_logs")
        )
    finally:
        engine.dispose()


def test_phase_two_migration_updates_user_timestamp_on_change(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase2_user_updates.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)

    command.upgrade(build_alembic_config(), "head")

    engine = create_engine(database_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO users (email, display_name, password_hash, is_active)
                    VALUES (:email, :display_name, :password_hash, :is_active)
                    """
                ),
                {
                    "email": "operator@example.com",
                    "display_name": "Operator",
                    "password_hash": "hash",
                    "is_active": True,
                },
            )
            original_updated_at = connection.execute(
                text("SELECT updated_at FROM users WHERE email = :email"),
                {"email": "operator@example.com"},
            ).scalar_one()

        sleep(1.1)

        with engine.begin() as connection:
            connection.execute(
                text("UPDATE users SET display_name = :display_name WHERE email = :email"),
                {"display_name": "Updated Operator", "email": "operator@example.com"},
            )
            updated_updated_at = connection.execute(
                text("SELECT updated_at FROM users WHERE email = :email"),
                {"email": "operator@example.com"},
            ).scalar_one()

        assert updated_updated_at > original_updated_at
    finally:
        engine.dispose()
