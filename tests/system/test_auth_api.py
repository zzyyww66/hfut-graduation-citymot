from collections.abc import Callable
from pathlib import Path

import jwt
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.bootstrap.seed_rbac import seed_rbac
from apps.api.auth import dependencies as auth_dependencies
from apps.api.auth import security as auth_security
from apps.api.auth.security import decode_access_token, hash_password
from apps.api.db.models.auth import Permission, Role, User
from apps.api.db.session import SessionLocal, configure_session_local
from apps.api.main import create_app
from apps.api.routes import auth as auth_routes
from apps.api.settings import get_settings

DEFAULT_AUTH_SECRET = "phase2-secret-key-with-32-bytes!!"
ADMIN_PERMISSION_SLUGS = [
    "overview:view",
    "realtime:view",
    "history:view",
    "algorithm_lab:view",
    "devices:view",
    "devices:manage",
    "system:view",
]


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


def seed_user(
    session: Session,
    *,
    email: str,
    password: str,
    display_name: str,
    permission_slugs: list[str],
    is_active: bool = True,
    role_slug: str | None = None,
    role_name: str | None = None,
) -> User:
    existing_permissions = {
        permission.slug: permission
        for permission in session.scalars(select(Permission).where(Permission.slug.in_(permission_slugs))).all()
    }
    permissions = [existing_permissions.get(slug) or Permission(slug=slug, description=slug) for slug in permission_slugs]
    resolved_role_slug = role_slug or f"{display_name.lower().replace(' ', '_')}_role"
    role = Role(
        slug=resolved_role_slug,
        name=role_name or display_name,
        description=f"{display_name} role",
        permissions=permissions,
    )
    user = User(
        email=email,
        display_name=display_name,
        password_hash=hash_password(password),
        is_active=is_active,
        roles=[role],
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def seed_admin_user(session: Session) -> User:
    return seed_user(
        session,
        email="admin@citymot.io",
        password="super-secret-pass",
        display_name="System Admin",
        permission_slugs=ADMIN_PERMISSION_SLUGS,
        role_slug="system_admin",
        role_name="System Admin",
    )


def seed_readonly_user(session: Session) -> User:
    return seed_user(
        session,
        email="viewer@citymot.io",
        password="viewer-pass",
        display_name="Read Only Viewer",
        permission_slugs=["overview:view"],
        role_slug="readonly_viewer",
        role_name="Read Only Viewer",
    )


def seed_inactive_user(session: Session) -> User:
    return seed_user(
        session,
        email="inactive@citymot.io",
        password="inactive-pass",
        display_name="Inactive Operator",
        permission_slugs=ADMIN_PERMISSION_SLUGS,
        is_active=False,
        role_slug="inactive_operator",
        role_name="Inactive Operator",
    )


def seed_default_users(session: Session) -> None:
    seed_admin_user(session)


def seed_canonical_role_user(
    session: Session,
    *,
    role_slug: str,
    email: str,
    password: str,
    display_name: str,
) -> User:
    role = session.scalar(select(Role).where(Role.slug == role_slug))
    assert role is not None

    user = User(
        email=email,
        display_name=display_name,
        password_hash=hash_password(password),
        is_active=True,
        roles=[role],
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def build_client_with_seeded_canonical_roles(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    auth_secret: str | None = DEFAULT_AUTH_SECRET,
) -> TestClient:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase2_seeded_roles.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    monkeypatch.setenv("CITYMOT_BOOTSTRAP_ADMIN_EMAIL", "admin@citymot.io")
    monkeypatch.setenv("CITYMOT_BOOTSTRAP_ADMIN_PASSWORD", "super-secret-pass")
    monkeypatch.setenv("CITYMOT_BOOTSTRAP_ADMIN_NAME", "System Admin")
    if auth_secret is None:
        monkeypatch.delenv("CITYMOT_AUTH_SECRET_KEY", raising=False)
    else:
        monkeypatch.setenv("CITYMOT_AUTH_SECRET_KEY", auth_secret)
    get_settings.cache_clear()
    command.upgrade(Config("alembic.ini"), "head")
    configure_session_local(database_url)
    seed_rbac()
    return TestClient(create_app())


def build_client(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    auth_secret: str | None = DEFAULT_AUTH_SECRET,
    seed: Callable[[Session], object] = seed_default_users,
) -> TestClient:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase2_auth.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    if auth_secret is None:
        monkeypatch.delenv("CITYMOT_AUTH_SECRET_KEY", raising=False)
    else:
        monkeypatch.setenv("CITYMOT_AUTH_SECRET_KEY", auth_secret)
    get_settings.cache_clear()
    command.upgrade(Config("alembic.ini"), "head")
    configure_session_local(database_url)
    with SessionLocal() as session:
        seed(session)
    return TestClient(create_app())


def login(client: TestClient, email: str, password: str) -> dict[str, object]:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200
    return response.json()


def bearer_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def encode_access_token(payload: dict[str, object]) -> str:
    settings = get_settings()
    assert settings.auth_secret_key is not None
    return jwt.encode(
        payload,
        settings.auth_secret_key.get_secret_value(),
        algorithm=settings.auth_algorithm,
    )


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


def test_seeded_monitoring_operator_login_returns_canonical_role_and_sections(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = build_client_with_seeded_canonical_roles(monkeypatch, tmp_path)

    with SessionLocal() as session:
        seed_canonical_role_user(
            session,
            role_slug="monitoring_operator",
            email="operator@citymot.io",
            password="operator-pass",
            display_name="Monitoring Operator",
        )

    payload = login(client, "operator@citymot.io", "operator-pass")

    assert payload["user"]["roles"] == ["monitoring_operator"]
    assert payload["sections"] == ["overview", "realtime", "history"]
    assert payload["permissions"] == ["history:view", "overview:view", "realtime:view"]


def test_seeded_analyst_login_returns_canonical_role_and_sections(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = build_client_with_seeded_canonical_roles(monkeypatch, tmp_path)

    with SessionLocal() as session:
        seed_canonical_role_user(
            session,
            role_slug="analyst",
            email="analyst@citymot.io",
            password="analyst-pass",
            display_name="Research Analyst",
        )

    payload = login(client, "analyst@citymot.io", "analyst-pass")

    assert payload["user"]["roles"] == ["analyst"]
    assert payload["sections"] == ["overview", "history", "algorithm-lab"]
    assert payload["permissions"] == [
        "algorithm_lab:view",
        "analysis_jobs:manage",
        "history:view",
        "overview:view",
    ]


def test_bad_password_is_rejected(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    client = build_client(monkeypatch, tmp_path)

    response = client.post("/api/v1/auth/login", json={"email": "admin@citymot.io", "password": "wrong"})

    assert response.status_code == 401


def test_missing_user_still_verifies_password_before_401(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = build_client(monkeypatch, tmp_path)
    verification_calls: list[tuple[str, str]] = []

    def fake_verify_password(password: str, password_hash_value: str) -> bool:
        verification_calls.append((password, password_hash_value))
        return False

    monkeypatch.setattr(auth_routes, "verify_password", fake_verify_password)

    response = client.post(
        "/api/v1/auth/login",
        json={"email": "missing@citymot.io", "password": "missing-pass"},
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password"
    assert len(verification_calls) == 1
    assert verification_calls[0][0] == "missing-pass"
    assert verification_calls[0][1].startswith("$argon2")


def test_dummy_password_hash_is_generated_once_from_active_hasher(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakePasswordHash:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def hash(self, password: str) -> str:
            self.calls.append(password)
            return "$argon2id$fake"

    fake_hasher = FakePasswordHash()
    monkeypatch.setattr(auth_security, "password_hash", fake_hasher)
    auth_security.get_dummy_password_hash.cache_clear()
    try:
        assert auth_security.get_dummy_password_hash() == "$argon2id$fake"
        assert auth_security.get_dummy_password_hash() == "$argon2id$fake"
    finally:
        auth_security.get_dummy_password_hash.cache_clear()

    assert fake_hasher.calls == [auth_security.DUMMY_PASSWORD_VALUE]


def test_inactive_user_still_verifies_password_before_401(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seeded_users: dict[str, User] = {}

    def seed(session: Session) -> None:
        seed_admin_user(session)
        seeded_users["inactive"] = seed_inactive_user(session)

    client = build_client(monkeypatch, tmp_path, seed=seed)
    verification_calls: list[tuple[str, str]] = []

    def fake_verify_password(password: str, password_hash_value: str) -> bool:
        verification_calls.append((password, password_hash_value))
        return True

    monkeypatch.setattr(auth_routes, "verify_password", fake_verify_password)

    response = client.post(
        "/api/v1/auth/login",
        json={"email": "inactive@citymot.io", "password": "inactive-pass"},
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password"
    assert verification_calls == [("inactive-pass", seeded_users["inactive"].password_hash)]


def test_malformed_stored_password_hash_is_rejected_as_invalid_credentials(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def seed(session: Session) -> None:
        user = seed_user(
            session,
            email="broken-hash@citymot.io",
            password="super-secret-pass",
            display_name="Broken Hash User",
            permission_slugs=ADMIN_PERMISSION_SLUGS,
            role_slug="broken_hash_user",
            role_name="Broken Hash User",
        )
        user.password_hash = "not-a-valid-password-hash"
        session.add(user)
        session.commit()

    client = build_client(monkeypatch, tmp_path, seed=seed)

    response = client.post(
        "/api/v1/auth/login",
        json={"email": "broken-hash@citymot.io", "password": "super-secret-pass"},
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password"


def test_system_shell_route_requires_system_permission(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = build_client(monkeypatch, tmp_path)
    token = login(client, "admin@citymot.io", "super-secret-pass")["access_token"]

    response = client.get("/api/v1/shell/system", headers=bearer_headers(str(token)))

    assert response.status_code == 200
    assert response.json()["section"] == "system"


def test_auth_me_returns_session_payload_without_refreshing_token(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = build_client(monkeypatch, tmp_path)
    session_payload = login(client, "admin@citymot.io", "super-secret-pass")
    access_token = str(session_payload["access_token"])
    token_payload = decode_access_token(access_token)
    monkeypatch.setattr(
        auth_dependencies,
        "_current_timestamp",
        lambda: int(token_payload["exp"]) - 123,
        raising=False,
    )

    response = client.get("/api/v1/auth/me", headers=bearer_headers(access_token))

    assert response.status_code == 200
    assert response.json() == {
        "access_token": access_token,
        "token_type": "bearer",
        "expires_in": 123,
        "user": session_payload["user"],
        "permissions": session_payload["permissions"],
        "sections": session_payload["sections"],
    }


def test_logout_returns_no_content_for_authenticated_session(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = build_client(monkeypatch, tmp_path)
    access_token = str(login(client, "admin@citymot.io", "super-secret-pass")["access_token"])

    response = client.post("/api/v1/auth/logout", headers=bearer_headers(access_token))

    assert response.status_code == 204
    assert response.content == b""


def test_existing_token_keeps_resolving_original_user_after_email_change_and_reuse(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seeded_users: dict[str, User] = {}

    def seed(session: Session) -> None:
        seeded_users["original"] = seed_user(
            session,
            email="operator@citymot.io",
            password="operator-pass",
            display_name="Original Operator",
            permission_slugs=ADMIN_PERMISSION_SLUGS,
            role_slug="original_operator",
            role_name="Original Operator",
        )

    client = build_client(monkeypatch, tmp_path, seed=seed)
    session_payload = login(client, "operator@citymot.io", "operator-pass")
    access_token = str(session_payload["access_token"])

    with SessionLocal() as session:
        original = session.get(User, seeded_users["original"].id)
        assert original is not None
        original.email = "operator-renamed@citymot.io"
        session.add(original)
        session.commit()

        seed_user(
            session,
            email="operator@citymot.io",
            password="replacement-pass",
            display_name="Replacement Operator",
            permission_slugs=["overview:view"],
            role_slug="replacement_operator",
            role_name="Replacement Operator",
        )

    response = client.get("/api/v1/auth/me", headers=bearer_headers(access_token))

    assert response.status_code == 200
    assert decode_access_token(access_token)["sub"] == str(seeded_users["original"].id)
    assert response.json()["user"] == {
        "id": seeded_users["original"].id,
        "email": "operator-renamed@citymot.io",
        "display_name": "Original Operator",
        "roles": ["original_operator"],
    }


def test_auth_me_requires_bearer_token(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    client = build_client(monkeypatch, tmp_path)

    response = client.get("/api/v1/auth/me")

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_invalid_bearer_token_returns_401_with_bearer_challenge(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = build_client(monkeypatch, tmp_path)

    response = client.get("/api/v1/auth/me", headers=bearer_headers("not-a-real-token"))

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_access_token_without_exp_is_rejected(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = build_client(monkeypatch, tmp_path)
    token_without_exp = encode_access_token({"sub": "admin@citymot.io", "type": "access"})

    response = client.get("/api/v1/auth/me", headers=bearer_headers(token_without_exp))

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize(
    ("payload", "case"),
    [
        ({"type": "access", "exp": 4102444800}, "missing sub"),
        ({"sub": "", "type": "access", "exp": 4102444800}, "blank sub"),
        ({"sub": "admin@citymot.io", "type": "refresh", "exp": 4102444800}, "wrong type"),
        ({"sub": "admin@citymot.io", "exp": 4102444800}, "missing type"),
    ],
)
def test_access_token_with_invalid_subject_or_type_claim_is_rejected(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, payload: dict[str, object], case: str
) -> None:
    client = build_client(monkeypatch, tmp_path)
    token = encode_access_token(payload)

    response = client.get("/api/v1/auth/me", headers=bearer_headers(token))

    assert response.status_code == 401, case
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_system_shell_route_rejects_insufficient_permissions(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = build_client(monkeypatch, tmp_path, seed=lambda session: (seed_admin_user(session), seed_readonly_user(session)))
    token = login(client, "viewer@citymot.io", "viewer-pass")["access_token"]

    response = client.get("/api/v1/shell/system", headers=bearer_headers(str(token)))

    assert response.status_code == 403
    assert response.json()["detail"] == "Forbidden"


def test_inactive_user_token_is_rejected(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seeded_users: dict[str, User] = {}

    def seed(session: Session) -> None:
        seed_admin_user(session)
        seeded_users["inactive"] = seed_inactive_user(session)

    client = build_client(monkeypatch, tmp_path, seed=seed)
    inactive_token = encode_access_token(
        {"sub": str(seeded_users["inactive"].id), "type": "access", "exp": 4102444800}
    )

    response = client.get("/api/v1/auth/me", headers=bearer_headers(inactive_token))

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_blank_auth_secret_rejects_login(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    client = build_client(monkeypatch, tmp_path, auth_secret="")

    response = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@citymot.io", "password": "super-secret-pass"},
    )

    assert response.status_code == 503
    assert response.json()["detail"] == "Authentication is not configured"


def test_blank_auth_secret_rejects_bearer_token_validation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = build_client(monkeypatch, tmp_path, auth_secret="")

    response = client.get("/api/v1/auth/me", headers=bearer_headers("irrelevant-token"))

    assert response.status_code == 503
    assert response.json()["detail"] == "Authentication is not configured"


def test_missing_auth_secret_rejects_login(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    client = build_client(monkeypatch, tmp_path, auth_secret=None)

    response = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@citymot.io", "password": "super-secret-pass"},
    )

    assert response.status_code == 503
    assert response.json()["detail"] == "Authentication is not configured"


def test_missing_auth_secret_rejects_bearer_token_validation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = build_client(monkeypatch, tmp_path, auth_secret=None)

    response = client.get("/api/v1/auth/me", headers=bearer_headers("irrelevant-token"))

    assert response.status_code == 503
    assert response.json()["detail"] == "Authentication is not configured"
