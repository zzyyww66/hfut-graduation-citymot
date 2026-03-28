from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from apps.api.auth.security import hash_password
from apps.api.db.models.auth import Permission, Role, User
from apps.api.db.session import SessionLocal, configure_session_local
from apps.api.main import create_app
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


def seed_admin_user(session: Session) -> None:
    permission_slugs = [
        "overview:view",
        "realtime:view",
        "history:view",
        "algorithm_lab:view",
        "devices:view",
        "system:view",
    ]
    permissions = [Permission(slug=slug, description=slug) for slug in permission_slugs]
    role = Role(slug="system_admin", name="System Admin", description="Admin role", permissions=permissions)
    user = User(
        email="admin@citymot.io",
        display_name="System Admin",
        password_hash=hash_password("super-secret-pass"),
        is_active=True,
        roles=[role],
    )
    session.add(user)
    session.commit()


def build_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> TestClient:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase2_auth.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    monkeypatch.setenv("CITYMOT_AUTH_SECRET_KEY", "phase2-secret-key-with-32-bytes!!")
    get_settings.cache_clear()
    command.upgrade(Config("alembic.ini"), "head")
    configure_session_local(database_url)
    with SessionLocal() as session:
        seed_admin_user(session)
    return TestClient(create_app())


def login(client: TestClient, email: str, password: str) -> dict[str, object]:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200
    return response.json()


def test_login_returns_token_and_allowed_sections(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    client = build_client(monkeypatch, tmp_path)

    payload = login(client, "admin@citymot.io", "super-secret-pass")

    assert payload["token_type"] == "bearer"
    assert payload["user"]["email"] == "admin@citymot.io"
    assert payload["sections"] == [
        "overview",
        "realtime",
        "history",
        "algorithm-lab",
        "devices",
        "system",
    ]


def test_bad_password_is_rejected(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    client = build_client(monkeypatch, tmp_path)

    response = client.post("/api/v1/auth/login", json={"email": "admin@citymot.io", "password": "wrong"})

    assert response.status_code == 401


def test_system_shell_route_requires_system_permission(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = build_client(monkeypatch, tmp_path)
    token = login(client, "admin@citymot.io", "super-secret-pass")["access_token"]

    response = client.get("/api/v1/shell/system", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200
    assert response.json()["section"] == "system"
