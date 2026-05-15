from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select

from apps.api.bootstrap.seed_rbac import ROLE_PERMISSION_MAP, seed_rbac
from apps.api.auth.security import verify_password
from apps.api.db.models.auth import Permission, Role, User
from apps.api.db.session import SessionLocal, configure_session_local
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


def build_alembic_config() -> Config:
    return Config("alembic.ini")


def test_seed_rbac_creates_roles_permissions_and_admin(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase2_seed.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    monkeypatch.setenv("CITYMOT_BOOTSTRAP_ADMIN_EMAIL", "admin@citymot.io")
    monkeypatch.setenv("CITYMOT_BOOTSTRAP_ADMIN_PASSWORD", "super-secret-pass")
    monkeypatch.setenv("CITYMOT_BOOTSTRAP_ADMIN_NAME", "Phase 2 Admin")

    command.upgrade(build_alembic_config(), "head")
    configure_session_local(database_url)

    summary = seed_rbac()

    assert summary == {
        "created_admin": True,
        "role_count": 2,
        "roles": ["monitoring_operator", "system_admin"],
        "sections": [
            "devices",
            "events",
            "history",
            "overview",
            "realtime",
            "statistics",
            "system",
        ],
        "retired_permissions": [],
        "retired_roles": [],
    }

    with SessionLocal() as session:
        roles = session.scalars(select(Role).order_by(Role.slug)).all()
        permissions = session.scalars(select(Permission).order_by(Permission.slug)).all()
        roles_by_slug = {role.slug: role for role in roles}
        admin = session.scalar(select(User).where(User.email == "admin@citymot.io"))

        assert [role.slug for role in roles] == sorted(ROLE_PERMISSION_MAP)
        assert {permission.slug for permission in permissions} == {
            slug for permission_slugs in ROLE_PERMISSION_MAP.values() for slug in permission_slugs
        }
        assert {permission.slug for permission in roles_by_slug["monitoring_operator"].permissions} == ROLE_PERMISSION_MAP[
            "monitoring_operator"
        ]
        assert roles_by_slug["system_admin"].name == "系统管理员"
        assert roles_by_slug["monitoring_operator"].name == "监控操作员"
        assert {permission.slug for permission in permissions}.isdisjoint(
            {"algorithm_lab:view", "analysis_jobs:manage"}
        )
        assert admin is not None
        assert admin.display_name == "Phase 2 Admin"
        assert admin.is_active is True
        assert verify_password("super-secret-pass", admin.password_hash) is True
        assert [role.slug for role in admin.roles] == ["system_admin"]
        assert {permission.slug for permission in admin.roles[0].permissions} == ROLE_PERMISSION_MAP["system_admin"]


def test_seed_rbac_is_idempotent(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase2_seed.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    monkeypatch.setenv("CITYMOT_BOOTSTRAP_ADMIN_EMAIL", "admin@citymot.io")
    monkeypatch.setenv("CITYMOT_BOOTSTRAP_ADMIN_PASSWORD", "super-secret-pass")

    command.upgrade(build_alembic_config(), "head")
    configure_session_local(database_url)

    first = seed_rbac()
    second = seed_rbac()

    assert first["created_admin"] is True
    assert second["created_admin"] is False
    assert first["role_count"] == second["role_count"] == len(ROLE_PERMISSION_MAP)
    assert first["roles"] == second["roles"] == sorted(ROLE_PERMISSION_MAP)
    assert first["retired_roles"] == second["retired_roles"] == []
    assert first["retired_permissions"] == second["retired_permissions"] == []

    with SessionLocal() as session:
        assert session.scalar(select(func.count()).select_from(Role)) == len(ROLE_PERMISSION_MAP)
        assert session.scalar(select(func.count()).select_from(User)) == 1
        admin = session.scalar(select(User).where(User.email == "admin@citymot.io"))

        assert admin is not None
        assert [role.slug for role in admin.roles] == ["system_admin"]


def test_seed_rbac_removes_retired_analyst_role_and_algorithm_permissions(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase2_retired_seed.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    monkeypatch.setenv("CITYMOT_BOOTSTRAP_ADMIN_EMAIL", "admin@citymot.io")
    monkeypatch.setenv("CITYMOT_BOOTSTRAP_ADMIN_PASSWORD", "super-secret-pass")

    command.upgrade(build_alembic_config(), "head")
    configure_session_local(database_url)

    with SessionLocal() as session:
        old_permission = Permission(slug="algorithm_lab:view", description="algorithm lab view")
        old_job_permission = Permission(slug="analysis_jobs:manage", description="analysis jobs manage")
        old_role = Role(
            slug="analyst",
            name="Analyst",
            description="Legacy analyst role",
            permissions=[old_permission, old_job_permission],
        )
        old_user = User(
            email="analyst@citymot.io",
            display_name="Research Analyst",
            password_hash="not-used",
            is_active=True,
            roles=[old_role],
        )
        session.add(old_user)
        session.commit()

    summary = seed_rbac()

    assert summary["retired_roles"] == ["analyst"]
    assert summary["retired_permissions"] == ["algorithm_lab:view", "analysis_jobs:manage"]

    with SessionLocal() as session:
        assert session.scalar(select(Role).where(Role.slug == "analyst")) is None
        assert session.scalar(select(Permission).where(Permission.slug == "algorithm_lab:view")) is None
        assert session.scalar(select(Permission).where(Permission.slug == "analysis_jobs:manage")) is None
        old_user = session.scalar(select(User).where(User.email == "analyst@citymot.io"))

        assert old_user is not None
        assert old_user.roles == []


def test_seed_rbac_reseeds_bootstrap_admin_password_from_settings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase2_seed.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    monkeypatch.setenv("CITYMOT_BOOTSTRAP_ADMIN_EMAIL", "admin@citymot.io")
    monkeypatch.setenv("CITYMOT_BOOTSTRAP_ADMIN_PASSWORD", "super-secret-pass")

    command.upgrade(build_alembic_config(), "head")
    configure_session_local(database_url)

    first = seed_rbac()

    monkeypatch.setenv("CITYMOT_BOOTSTRAP_ADMIN_PASSWORD", "rotated-secret-pass")
    get_settings.cache_clear()
    second = seed_rbac()

    assert first["created_admin"] is True
    assert second["created_admin"] is False

    with SessionLocal() as session:
        admin = session.scalar(select(User).where(User.email == "admin@citymot.io"))

        assert admin is not None
        assert verify_password("super-secret-pass", admin.password_hash) is False
        assert verify_password("rotated-secret-pass", admin.password_hash) is True
