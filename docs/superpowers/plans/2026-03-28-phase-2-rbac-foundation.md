# Phase 2 RBAC Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the authenticated Phase 2 system shell with seeded roles, login, permission enforcement, and role-aware frontend navigation on top of the completed Phase 1 foundation.

**Architecture:** Extend the Phase 1 FastAPI and React shells with a single RBAC slice that owns security tables, token login, current-user resolution, permission checks, and frontend session state. Keep the scope strictly to Phase 2: authenticate users, expose role-separated shell access, and seed the canonical admin/operator/analyst roles without pulling in Phase 3 device CRUD or later playback logic.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy, Alembic, PyJWT, pwdlib[argon2], React, TypeScript, Vite, pytest, Vitest

---

## Scope Guard

Phase 2 implements only the requirements from the approved spec section “Phase 2: Domain Models and RBAC Foundation”:

- define database entities for `users`, `roles`, `permissions`, `user_roles`, `role_permissions`, and `audit_logs`
- implement login
- implement role and permission checks
- wire role-aware frontend navigation
- seed admin, operator, and analyst roles

Phase 2 does **not** implement:

- camera or edge-node CRUD
- stream session control
- recording segments
- realtime result ingest
- playback or track search logic
- algorithm lab data APIs
- temporary single-user shortcuts

## File Structure Map

### Backend and shared files

- Modify: `pyproject.toml`
  - add Phase 2 auth dependencies: `pyjwt`, `pwdlib[argon2]`, `email-validator`
- Modify: `apps/api/settings.py`
  - add auth and bootstrap settings with `CITYMOT_` env names
- Modify: `apps/api/main.py`
  - register auth and shell routers
- Modify: `apps/api/db/models/__init__.py`
  - export the new RBAC models
- Create: `apps/api/db/models/auth.py`
  - define `User`, `Role`, `Permission`, `AuditLog`, `user_roles`, and `role_permissions`
- Create: `apps/api/auth/schemas.py`
  - request and response models for login and session payloads
- Create: `apps/api/auth/security.py`
  - password hashing, token creation, token decoding
- Create: `apps/api/auth/service.py`
  - authentication helpers and section-resolution helpers
- Create: `apps/api/auth/dependencies.py`
  - FastAPI dependencies for current user and permission guards
- Create: `apps/api/routes/auth.py`
  - login/logout/current-user endpoints
- Create: `apps/api/routes/shell.py`
  - protected shell endpoints used to prove section-level RBAC
- Create: `apps/api/bootstrap/__init__.py`
- Create: `apps/api/bootstrap/seed_rbac.py`
  - idempotent role/permission/admin bootstrap entry point
- Create: `alembic/versions/20260328_0002_phase2_rbac.py`
  - create security/admin tables
- Modify: `.env.system.example`
  - add auth secret and bootstrap admin defaults
- Modify: `scripts/dev/start_system.sh`
  - print the seed command in the suggested next steps
- Modify: `README.md`
  - document Phase 2 bootstrap and login flow

### Backend tests

- Create: `tests/system/test_rbac_models.py`
  - verify metadata registration and migration-created tables
- Create: `tests/system/test_auth_api.py`
  - verify login, token auth, and route protection
- Create: `tests/system/test_rbac_bootstrap.py`
  - verify role/permission/admin seeding and idempotency

### Frontend files

- Create: `apps/web/src/auth/types.ts`
  - shared session types
- Create: `apps/web/src/auth/storage.ts`
  - session persistence helpers
- Create: `apps/web/src/auth/sessionApi.ts`
  - login and me API helpers
- Create: `apps/web/src/auth/AuthProvider.tsx`
  - session context, restore flow, login action, logout action
- Create: `apps/web/src/pages/LoginPage.tsx`
  - login form shell
- Modify: `apps/web/src/App.tsx`
  - wrap routes in auth/session provider
- Modify: `apps/web/src/routes.tsx`
  - add `/login`, protected-route guard, and disallowed-route redirect
- Modify: `apps/web/src/layout/AppShell.tsx`
  - filter nav items by allowed sections and expose logout
- Modify: `apps/web/src/lib/api.ts`
  - export API origin and auth-aware request helpers
- Modify: `apps/web/src/styles.css`
  - add login form and auth-shell states without redesigning the Phase 1 shell
- Modify: `apps/web/src/App.test.tsx`
  - verify unauthenticated, operator, and analyst shells

## Canonical Phase 2 RBAC Contract

Use this permission and section contract consistently across backend, seed data, tests, and frontend filtering:

```python
ROLE_PERMISSION_MAP = {
    "system_admin": {
        "overview:view",
        "realtime:view",
        "history:view",
        "algorithm_lab:view",
        "devices:view",
        "system:view",
        "users:manage",
        "roles:manage",
        "permissions:manage",
        "analysis_jobs:manage",
        "system_settings:manage",
    },
    "monitoring_operator": {
        "overview:view",
        "realtime:view",
        "history:view",
    },
    "analyst": {
        "overview:view",
        "history:view",
        "algorithm_lab:view",
        "analysis_jobs:manage",
    },
}

SECTION_PERMISSION_MAP = {
    "overview": "overview:view",
    "realtime": "realtime:view",
    "history": "history:view",
    "algorithm-lab": "algorithm_lab:view",
    "devices": "devices:view",
    "system": "system:view",
}
```

### Task 1: Add Phase 2 Security Schema and Auth Settings

**Files:**
- Modify: `pyproject.toml`
- Modify: `apps/api/settings.py`
- Modify: `apps/api/db/models/__init__.py`
- Create: `apps/api/db/models/auth.py`
- Create: `alembic/versions/20260328_0002_phase2_rbac.py`
- Create: `tests/system/test_rbac_models.py`

- [ ] **Step 1: Write the failing RBAC schema test**

```python
# tests/system/test_rbac_models.py
from pathlib import Path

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
```

- [ ] **Step 2: Run the test to verify it fails**

Run:

```bash
uv run pytest tests/system/test_rbac_models.py -v
```

Expected:

- FAIL with `ModuleNotFoundError` for `apps.api.db.models.auth`
- or FAIL because the Phase 2 Alembic revision does not exist yet

- [ ] **Step 3: Write the minimal implementation**

```toml
# pyproject.toml
[project.optional-dependencies]
system = [
  "fastapi>=0.115.12",
  "uvicorn[standard]>=0.34.0",
  "sqlalchemy>=2.0.46",
  "alembic>=1.14.1",
  "psycopg[binary]>=3.2.6",
  "pydantic-settings>=2.7.1",
  "redis>=5.2.1",
  "pyjwt>=2.10.1",
  "pwdlib[argon2]>=0.3.0",
  "email-validator>=2.2.0",
]
```

```python
# apps/api/settings.py
class Settings(BaseSettings):
    ...
    auth_secret_key: str = "change-me-phase2"
    auth_algorithm: str = "HS256"
    auth_access_token_ttl_minutes: int = 60
    bootstrap_admin_email: str = "admin@citymot.local"
    bootstrap_admin_password: str = "change-me-now"
    bootstrap_admin_name: str = "System Administrator"
```

```python
# apps/api/db/models/auth.py
from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, JSON, String, Table, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from apps.api.db.base import Base

user_roles = Table(
    "user_roles",
    Base.metadata,
    Column("user_id", ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("role_id", ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True),
)

role_permissions = Table(
    "role_permissions",
    Base.metadata,
    Column("role_id", ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True),
    Column("permission_id", ForeignKey("permissions.id", ondelete="CASCADE"), primary_key=True),
)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    roles: Mapped[list["Role"]] = relationship(secondary=user_roles, back_populates="users")


class Role(Base):
    __tablename__ = "roles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    users: Mapped[list[User]] = relationship(secondary=user_roles, back_populates="roles")
    permissions: Mapped[list["Permission"]] = relationship(secondary=role_permissions, back_populates="roles")


class Permission(Base):
    __tablename__ = "permissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    roles: Mapped[list[Role]] = relationship(secondary=role_permissions, back_populates="permissions")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    details: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
```

```python
# apps/api/db/models/__init__.py
from apps.api.db.models.auth import AuditLog, Permission, Role, User, role_permissions, user_roles
from apps.api.db.models.system_info import SystemInfo

__all__ = [
    "AuditLog",
    "Permission",
    "Role",
    "SystemInfo",
    "User",
    "role_permissions",
    "user_roles",
]
```

```python
# alembic/versions/20260328_0002_phase2_rbac.py
"""phase2 rbac foundation"""

from alembic import op
import sqlalchemy as sa

revision = "20260328_0002"
down_revision = "20260327_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email", sa.String(length=255), nullable=False, unique=True),
        sa.Column("display_name", sa.String(length=128), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "roles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("slug", sa.String(length=64), nullable=False, unique=True),
        sa.Column("name", sa.String(length=128), nullable=False, unique=True),
        sa.Column("description", sa.Text(), nullable=False),
    )
    op.create_table(
        "permissions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("slug", sa.String(length=64), nullable=False, unique=True),
        sa.Column("description", sa.Text(), nullable=False),
    )
    op.create_table(
        "user_roles",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("role_id", sa.Integer(), sa.ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True),
    )
    op.create_table(
        "role_permissions",
        sa.Column("role_id", sa.Integer(), sa.ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("permission_id", sa.Integer(), sa.ForeignKey("permissions.id", ondelete="CASCADE"), primary_key=True),
    )
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("action", sa.String(length=128), nullable=False),
        sa.Column("resource_type", sa.String(length=64), nullable=False),
        sa.Column("resource_id", sa.String(length=128), nullable=True),
        sa.Column("details", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("audit_logs")
    op.drop_table("role_permissions")
    op.drop_table("user_roles")
    op.drop_table("permissions")
    op.drop_table("roles")
    op.drop_table("users")
```

- [ ] **Step 4: Run the test and migration smoke**

Run:

```bash
uv sync --all-extras --all-groups
uv run pytest tests/system/test_rbac_models.py -v
CITYMOT_DATABASE_URL=sqlite+pysqlite:///runtime/phase2_models.db uv run alembic upgrade head
```

Expected:

- pytest PASS with `2 passed`
- Alembic upgrade ends at revision `20260328_0002`

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml apps/api/settings.py apps/api/db/models/__init__.py apps/api/db/models/auth.py alembic/versions/20260328_0002_phase2_rbac.py tests/system/test_rbac_models.py
git commit -m "feat: add phase2 rbac schema"
```

### Task 2: Implement Login, Tokens, and Permission Guards

**Files:**
- Create: `apps/api/auth/schemas.py`
- Create: `apps/api/auth/security.py`
- Create: `apps/api/auth/service.py`
- Create: `apps/api/auth/dependencies.py`
- Create: `apps/api/routes/auth.py`
- Create: `apps/api/routes/shell.py`
- Modify: `apps/api/main.py`
- Create: `tests/system/test_auth_api.py`

- [ ] **Step 1: Write the failing auth API test**

```python
# tests/system/test_auth_api.py
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from apps.api.auth.security import hash_password
from apps.api.db.models.auth import Permission, Role, User
from apps.api.db.session import SessionLocal, configure_session_local
from apps.api.main import create_app
from sqlalchemy.orm import Session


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
        email="admin@citymot.local",
        display_name="System Admin",
        password_hash=hash_password("super-secret-pass"),
        is_active=True,
        roles=[role],
    )
    session.add(user)
    session.commit()


def build_client(monkeypatch, tmp_path: Path) -> TestClient:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase2_auth.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    monkeypatch.setenv("CITYMOT_AUTH_SECRET_KEY", "phase2-secret")
    command.upgrade(Config("alembic.ini"), "head")
    configure_session_local(database_url)
    with SessionLocal() as session:
        seed_admin_user(session)
    return TestClient(create_app())


def login(client: TestClient, email: str, password: str) -> dict[str, object]:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200
    return response.json()


def test_login_returns_token_and_allowed_sections(monkeypatch, tmp_path: Path) -> None:
    client = build_client(monkeypatch, tmp_path)

    payload = login(client, "admin@citymot.local", "super-secret-pass")

    assert payload["token_type"] == "bearer"
    assert payload["user"]["email"] == "admin@citymot.local"
    assert payload["sections"] == [
        "overview",
        "realtime",
        "history",
        "algorithm-lab",
        "devices",
        "system",
    ]


def test_bad_password_is_rejected(monkeypatch, tmp_path: Path) -> None:
    client = build_client(monkeypatch, tmp_path)

    response = client.post("/api/v1/auth/login", json={"email": "admin@citymot.local", "password": "wrong"})

    assert response.status_code == 401


def test_system_shell_route_requires_system_permission(monkeypatch, tmp_path: Path) -> None:
    client = build_client(monkeypatch, tmp_path)
    token = login(client, "admin@citymot.local", "super-secret-pass")["access_token"]

    response = client.get("/api/v1/shell/system", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200
    assert response.json()["section"] == "system"
```

- [ ] **Step 2: Run the test to verify it fails**

Run:

```bash
uv run pytest tests/system/test_auth_api.py -v
```

Expected:

- FAIL because `apps.api.routes.auth` and related auth modules do not exist yet

- [ ] **Step 3: Write the minimal implementation**

```python
# apps/api/auth/schemas.py
from pydantic import BaseModel, EmailStr


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class SessionUser(BaseModel):
    id: int
    email: EmailStr
    display_name: str
    roles: list[str]


class SessionPayload(BaseModel):
    access_token: str
    token_type: str
    expires_in: int
    user: SessionUser
    permissions: list[str]
    sections: list[str]
```

```python
# apps/api/auth/security.py
from datetime import UTC, datetime, timedelta

import jwt
from pwdlib import PasswordHash

from apps.api.settings import get_settings

password_hash = PasswordHash.recommended()


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, password_hash_value: str) -> bool:
    return password_hash.verify(password, password_hash_value)


def create_access_token(subject: str) -> tuple[str, int]:
    settings = get_settings()
    expires_in = settings.auth_access_token_ttl_minutes * 60
    expires_at = datetime.now(UTC) + timedelta(seconds=expires_in)
    token = jwt.encode(
        {"sub": subject, "exp": expires_at, "type": "access"},
        settings.auth_secret_key,
        algorithm=settings.auth_algorithm,
    )
    return token, expires_in


def decode_access_token(token: str) -> dict[str, object]:
    settings = get_settings()
    return jwt.decode(token, settings.auth_secret_key, algorithms=[settings.auth_algorithm])
```

```python
# apps/api/auth/service.py
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.db.models.auth import Permission, Role, User

SECTION_PERMISSION_MAP = {
    "overview": "overview:view",
    "realtime": "realtime:view",
    "history": "history:view",
    "algorithm-lab": "algorithm_lab:view",
    "devices": "devices:view",
    "system": "system:view",
}


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email))


def collect_permissions(user: User) -> list[str]:
    permission_slugs = {permission.slug for role in user.roles for permission in role.permissions}
    return sorted(permission_slugs)


def allowed_sections(permission_slugs: list[str]) -> list[str]:
    return [section for section, permission in SECTION_PERMISSION_MAP.items() if permission in permission_slugs]
```

```python
# apps/api/auth/dependencies.py
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from apps.api.auth.security import decode_access_token
from apps.api.auth.service import collect_permissions, get_user_by_email
from apps.api.db.session import SessionLocal

bearer = HTTPBearer(auto_error=True)


def get_db():
    with SessionLocal() as session:
        yield session


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
    db: Session = Depends(get_db),
):
    payload = decode_access_token(credentials.credentials)
    user = get_user_by_email(db, str(payload["sub"]))
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    return user


def require_permission(permission_slug: str):
    def dependency(user=Depends(get_current_user)):
        permissions = set(collect_permissions(user))
        if permission_slug not in permissions:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
        return user

    return dependency
```

```python
# apps/api/routes/auth.py
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from apps.api.auth.dependencies import get_current_user, get_db
from apps.api.auth.schemas import LoginRequest, SessionPayload, SessionUser
from apps.api.auth.security import create_access_token, verify_password
from apps.api.auth.service import allowed_sections, collect_permissions, get_user_by_email

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=SessionPayload)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> SessionPayload:
    user = get_user_by_email(db, str(payload.email))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    permissions = collect_permissions(user)
    access_token, expires_in = create_access_token(user.email)
    return SessionPayload(
        access_token=access_token,
        token_type="bearer",
        expires_in=expires_in,
        user=SessionUser(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
            roles=sorted(role.slug for role in user.roles),
        ),
        permissions=permissions,
        sections=allowed_sections(permissions),
    )


@router.get("/me", response_model=SessionPayload)
def me(user=Depends(get_current_user)) -> SessionPayload:
    permissions = collect_permissions(user)
    access_token, expires_in = create_access_token(user.email)
    return SessionPayload(
        access_token=access_token,
        token_type="bearer",
        expires_in=expires_in,
        user=SessionUser(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
            roles=sorted(role.slug for role in user.roles),
        ),
        permissions=permissions,
        sections=allowed_sections(permissions),
    )
```

```python
# apps/api/routes/shell.py
from fastapi import APIRouter, Depends

from apps.api.auth.dependencies import require_permission

router = APIRouter(prefix="/shell", tags=["shell"])


@router.get("/system")
def system_shell(_: object = Depends(require_permission("system:view"))) -> dict[str, str]:
    return {"section": "system", "state": "allowed"}


@router.get("/algorithm-lab")
def algorithm_lab_shell(_: object = Depends(require_permission("algorithm_lab:view"))) -> dict[str, str]:
    return {"section": "algorithm-lab", "state": "allowed"}
```

```python
# apps/api/main.py
from apps.api.routes.auth import router as auth_router
from apps.api.routes.shell import router as shell_router
from apps.api.routes.system import system_router

...
app.include_router(system_router, prefix=settings.api_prefix)
app.include_router(auth_router, prefix=settings.api_prefix)
app.include_router(shell_router, prefix=settings.api_prefix)
```

- [ ] **Step 4: Run the auth tests**

Run:

```bash
uv run pytest tests/system/test_auth_api.py -v
```

Expected:

- PASS with `3 passed`

- [ ] **Step 5: Commit**

```bash
git add apps/api/auth/schemas.py apps/api/auth/security.py apps/api/auth/service.py apps/api/auth/dependencies.py apps/api/routes/auth.py apps/api/routes/shell.py apps/api/main.py tests/system/test_auth_api.py
git commit -m "feat: add phase2 auth api"
```

### Task 3: Seed Canonical Roles and Bootstrap Admin Access

**Files:**
- Create: `apps/api/bootstrap/__init__.py`
- Create: `apps/api/bootstrap/seed_rbac.py`
- Modify: `.env.system.example`
- Modify: `scripts/dev/start_system.sh`
- Modify: `README.md`
- Create: `tests/system/test_rbac_bootstrap.py`

- [ ] **Step 1: Write the failing bootstrap test**

```python
# tests/system/test_rbac_bootstrap.py
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import select

from apps.api.bootstrap.seed_rbac import ROLE_PERMISSION_MAP, seed_rbac
from apps.api.db.models.auth import Permission, Role, User
from apps.api.db.session import SessionLocal, configure_session_local


def test_seed_rbac_creates_roles_permissions_and_admin(monkeypatch, tmp_path: Path) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase2_seed.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    monkeypatch.setenv("CITYMOT_BOOTSTRAP_ADMIN_EMAIL", "admin@citymot.local")
    monkeypatch.setenv("CITYMOT_BOOTSTRAP_ADMIN_PASSWORD", "super-secret-pass")
    command.upgrade(Config("alembic.ini"), "head")
    configure_session_local(database_url)

    summary = seed_rbac()

    assert summary["roles"] == sorted(ROLE_PERMISSION_MAP)
    with SessionLocal() as session:
        assert session.scalar(select(User).where(User.email == "admin@citymot.local")) is not None
        assert session.scalar(select(Role).where(Role.slug == "system_admin")) is not None
        assert session.scalar(select(Permission).where(Permission.slug == "history:view")) is not None


def test_seed_rbac_is_idempotent(monkeypatch, tmp_path: Path) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase2_seed.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    monkeypatch.setenv("CITYMOT_BOOTSTRAP_ADMIN_EMAIL", "admin@citymot.local")
    monkeypatch.setenv("CITYMOT_BOOTSTRAP_ADMIN_PASSWORD", "super-secret-pass")
    command.upgrade(Config("alembic.ini"), "head")
    configure_session_local(database_url)

    first = seed_rbac()
    second = seed_rbac()

    assert second["created_admin"] is False
    assert first["role_count"] == second["role_count"]
```

- [ ] **Step 2: Run the test to verify it fails**

Run:

```bash
uv run pytest tests/system/test_rbac_bootstrap.py -v
```

Expected:

- FAIL with `ModuleNotFoundError` for `apps.api.bootstrap.seed_rbac`

- [ ] **Step 3: Write the minimal implementation**

```python
# apps/api/bootstrap/__init__.py
"""Bootstrap helpers for Phase 2 system setup."""
```

```python
# apps/api/bootstrap/seed_rbac.py
from sqlalchemy import select

from apps.api.auth.security import hash_password
from apps.api.auth.service import SECTION_PERMISSION_MAP
from apps.api.db.models.auth import Permission, Role, User
from apps.api.db.session import SessionLocal
from apps.api.settings import get_settings

ROLE_PERMISSION_MAP = {
    "system_admin": {
        "overview:view",
        "realtime:view",
        "history:view",
        "algorithm_lab:view",
        "devices:view",
        "system:view",
        "users:manage",
        "roles:manage",
        "permissions:manage",
        "analysis_jobs:manage",
        "system_settings:manage",
    },
    "monitoring_operator": {"overview:view", "realtime:view", "history:view"},
    "analyst": {"overview:view", "history:view", "algorithm_lab:view", "analysis_jobs:manage"},
}


def seed_rbac() -> dict[str, object]:
    settings = get_settings()
    with SessionLocal() as session:
        permissions_by_slug: dict[str, Permission] = {}
        for permission_slug in sorted({slug for values in ROLE_PERMISSION_MAP.values() for slug in values}):
            permission = session.scalar(select(Permission).where(Permission.slug == permission_slug))
            if permission is None:
                permission = Permission(slug=permission_slug, description=permission_slug.replace(":", " "))
                session.add(permission)
                session.flush()
            permissions_by_slug[permission_slug] = permission

        roles_by_slug: dict[str, Role] = {}
        for role_slug, permission_slugs in ROLE_PERMISSION_MAP.items():
            role = session.scalar(select(Role).where(Role.slug == role_slug))
            if role is None:
                role = Role(slug=role_slug, name=role_slug.replace("_", " ").title(), description=role_slug)
                session.add(role)
                session.flush()
            role.permissions = [permissions_by_slug[slug] for slug in sorted(permission_slugs)]
            roles_by_slug[role_slug] = role

        admin = session.scalar(select(User).where(User.email == settings.bootstrap_admin_email))
        created_admin = admin is None
        if admin is None:
            admin = User(
                email=settings.bootstrap_admin_email,
                display_name=settings.bootstrap_admin_name,
                password_hash=hash_password(settings.bootstrap_admin_password),
                is_active=True,
            )
            admin.roles = [roles_by_slug["system_admin"]]
            session.add(admin)

        session.commit()
        return {
            "created_admin": created_admin,
            "role_count": len(roles_by_slug),
            "roles": sorted(roles_by_slug),
            "sections": sorted(SECTION_PERMISSION_MAP),
        }


if __name__ == "__main__":
    print(seed_rbac())
```

```dotenv
# .env.system.example
CITYMOT_AUTH_SECRET_KEY=change-me-phase2
CITYMOT_AUTH_ALGORITHM=HS256
CITYMOT_AUTH_ACCESS_TOKEN_TTL_MINUTES=60
CITYMOT_BOOTSTRAP_ADMIN_EMAIL=admin@citymot.local
CITYMOT_BOOTSTRAP_ADMIN_PASSWORD=change-me-now
CITYMOT_BOOTSTRAP_ADMIN_NAME=System Administrator
```

```bash
# scripts/dev/start_system.sh
echo "  uv run alembic upgrade head"
echo "  uv run python -m apps.api.bootstrap.seed_rbac"
echo "  uv run uvicorn apps.api.main:app --reload --host 0.0.0.0 --port 8000"
```

````md
<!-- README.md -->
## Phase 2 Authentication Bootstrap

After migrating the database, seed the canonical Phase 2 roles and the bootstrap admin user:

```bash
uv run python -m apps.api.bootstrap.seed_rbac
```

Then sign in with the values from `.env`:

- email: `CITYMOT_BOOTSTRAP_ADMIN_EMAIL`
- password: `CITYMOT_BOOTSTRAP_ADMIN_PASSWORD`
````

- [ ] **Step 4: Run the bootstrap tests**

Run:

```bash
uv run pytest tests/system/test_rbac_bootstrap.py -v
uv run python -m apps.api.bootstrap.seed_rbac
```

Expected:

- pytest PASS with `2 passed`
- seed command prints a summary dict with `system_admin`, `monitoring_operator`, and `analyst`

- [ ] **Step 5: Commit**

```bash
git add apps/api/bootstrap/__init__.py apps/api/bootstrap/seed_rbac.py .env.system.example scripts/dev/start_system.sh README.md tests/system/test_rbac_bootstrap.py
git commit -m "feat: seed phase2 roles and admin"
```

### Task 4: Add Frontend Login and Role-Aware Navigation

**Files:**
- Create: `apps/web/src/auth/types.ts`
- Create: `apps/web/src/auth/storage.ts`
- Create: `apps/web/src/auth/sessionApi.ts`
- Create: `apps/web/src/auth/AuthProvider.tsx`
- Create: `apps/web/src/pages/LoginPage.tsx`
- Modify: `apps/web/src/App.tsx`
- Modify: `apps/web/src/routes.tsx`
- Modify: `apps/web/src/layout/AppShell.tsx`
- Modify: `apps/web/src/lib/api.ts`
- Modify: `apps/web/src/styles.css`
- Modify: `apps/web/src/App.test.tsx`

- [ ] **Step 1: Write the failing frontend auth test**

```tsx
// apps/web/src/App.test.tsx
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import App from "./App";
import type { SessionPayload } from "./auth/types";

const OPERATOR_SESSION: SessionPayload = {
  access_token: "token",
  token_type: "bearer",
  expires_in: 3600,
  user: {
    id: 2,
    email: "operator@citymot.local",
    display_name: "Operator",
    roles: ["monitoring_operator"],
  },
  permissions: ["overview:view", "realtime:view", "history:view"],
  sections: ["overview", "realtime", "history"],
};

test("renders login page when no session exists", () => {
  render(
    <MemoryRouter initialEntries={["/"]}>
      <App initialSession={null} />
    </MemoryRouter>,
  );

  expect(screen.getByRole("heading", { name: "Sign in to City MOT" })).toBeInTheDocument();
});

test("shows only operator sections in the shell navigation", () => {
  render(
    <MemoryRouter initialEntries={["/realtime"]}>
      <App initialSession={OPERATOR_SESSION} />
    </MemoryRouter>,
  );

  expect(screen.getByText("Overview")).toBeInTheDocument();
  expect(screen.getByText("Realtime Monitoring")).toBeInTheDocument();
  expect(screen.getByText("Historical Analysis")).toBeInTheDocument();
  expect(screen.queryByText("Algorithm Lab")).not.toBeInTheDocument();
  expect(screen.queryByText("Device & Rule Management")).not.toBeInTheDocument();
  expect(screen.queryByText("System Management")).not.toBeInTheDocument();
});
```

- [ ] **Step 2: Run the test to verify it fails**

Run:

```bash
npm --prefix apps/web run test -- --run src/App.test.tsx
```

Expected:

- FAIL because `App` does not accept `initialSession` and there is no login page yet

- [ ] **Step 3: Write the minimal implementation**

```ts
// apps/web/src/auth/types.ts
export type SessionUser = {
  id: number;
  email: string;
  display_name: string;
  roles: string[];
};

export type SessionPayload = {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
  user: SessionUser;
  permissions: string[];
  sections: string[];
};
```

```ts
// apps/web/src/auth/storage.ts
import type { SessionPayload } from "./types";

const SESSION_KEY = "citymot.session";

export function loadSession(): SessionPayload | null {
  const value = window.localStorage.getItem(SESSION_KEY);
  return value ? (JSON.parse(value) as SessionPayload) : null;
}

export function saveSession(session: SessionPayload): void {
  window.localStorage.setItem(SESSION_KEY, JSON.stringify(session));
}

export function clearSession(): void {
  window.localStorage.removeItem(SESSION_KEY);
}
```

```tsx
// apps/web/src/auth/AuthProvider.tsx
import { createContext, useContext, useState } from "react";

import { loginWithPassword } from "./sessionApi";
import { clearSession, loadSession, saveSession } from "./storage";
import type { SessionPayload } from "./types";

type AuthContextValue = {
  session: SessionPayload | null;
  setSession: (session: SessionPayload | null) => void;
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({
  children,
  initialSession,
}: {
  children: React.ReactNode;
  initialSession?: SessionPayload | null;
}) {
  const [session, setSessionState] = useState<SessionPayload | null>(() => initialSession ?? loadSession());

  function setSession(nextSession: SessionPayload | null) {
    setSessionState(nextSession);
    if (nextSession) {
      saveSession(nextSession);
      return;
    }
    clearSession();
  }

  async function login(email: string, password: string) {
    const nextSession = await loginWithPassword(email, password);
    setSession(nextSession);
  }

  function logout() {
    setSession(null);
  }

  return <AuthContext.Provider value={{ session, setSession, login, logout }}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const value = useContext(AuthContext);
  if (!value) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return value;
}
```

```tsx
// apps/web/src/pages/LoginPage.tsx
import { FormEvent, useState } from "react";
import { useNavigate } from "react-router-dom";

import { useAuth } from "../auth/AuthProvider";

export function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const [email, setEmail] = useState("admin@citymot.local");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    try {
      await login(email, password);
      navigate("/", { replace: true });
    } catch {
      setError("Sign-in failed. Check your email and password.");
    }
  }

  return (
    <section className="login-page">
      <form className="login-card" onSubmit={handleSubmit}>
        <h1>Sign in to City MOT</h1>
        <p>Use the Phase 2 bootstrap admin account or another seeded role-based account.</p>
        <label>
          Email
          <input value={email} onChange={(event) => setEmail(event.target.value)} />
        </label>
        <label>
          Password
          <input type="password" value={password} onChange={(event) => setPassword(event.target.value)} />
        </label>
        {error ? <p>{error}</p> : null}
        <button type="submit">Sign in</button>
      </form>
    </section>
  );
}
```

```tsx
// apps/web/src/routes.tsx
import { Navigate, Route, Routes } from "react-router-dom";

import { useAuth } from "./auth/AuthProvider";
import { LoginPage } from "./pages/LoginPage";
import { AppShell } from "./layout/AppShell";
...

function ProtectedShell() {
  const { session } = useAuth();
  if (!session) {
    return <Navigate replace to="/login" />;
  }
  return <AppShell />;
}

function AllowedSectionRoute({ element, sectionKey }: { element: JSX.Element; sectionKey: string }) {
  const { session } = useAuth();
  if (!session) {
    return <Navigate replace to="/login" />;
  }
  if (!session.sections.includes(sectionKey)) {
    const fallback = session.sections[0] === "overview" ? "/" : `/${session.sections[0]}`;
    return <Navigate replace to={fallback} />;
  }
  return element;
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<ProtectedShell />}>
        <Route index element={<AllowedSectionRoute sectionKey="overview" element={renderPlaceholderPage(SHELL_SECTIONS[0])} />} />
        <Route path="/realtime" element={<AllowedSectionRoute sectionKey="realtime" element={renderPlaceholderPage(SHELL_SECTIONS[1])} />} />
        <Route path="/history" element={<AllowedSectionRoute sectionKey="history" element={renderPlaceholderPage(SHELL_SECTIONS[2])} />} />
        <Route path="/algorithm-lab" element={<AllowedSectionRoute sectionKey="algorithm-lab" element={renderPlaceholderPage(SHELL_SECTIONS[3])} />} />
        <Route path="/devices" element={<AllowedSectionRoute sectionKey="devices" element={renderPlaceholderPage(SHELL_SECTIONS[4])} />} />
        <Route path="/system" element={<AllowedSectionRoute sectionKey="system" element={renderPlaceholderPage(SHELL_SECTIONS[5])} />} />
      </Route>
    </Routes>
  );
}
```

```tsx
// apps/web/src/App.tsx
import { AuthProvider } from "./auth/AuthProvider";
import type { SessionPayload } from "./auth/types";
import { AppRoutes } from "./routes";

export default function App({ initialSession }: { initialSession?: SessionPayload | null }) {
  return (
    <AuthProvider initialSession={initialSession}>
      <AppRoutes />
    </AuthProvider>
  );
}
```

```tsx
// apps/web/src/auth/sessionApi.ts
import { apiRequest } from "../lib/api";

import type { SessionPayload } from "./types";

export async function loginWithPassword(email: string, password: string): Promise<SessionPayload> {
  return apiRequest<SessionPayload>("/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
}

export async function fetchCurrentSession(accessToken: string): Promise<SessionPayload> {
  return apiRequest<SessionPayload>("/auth/me", {
    headers: { Authorization: `Bearer ${accessToken}` },
  });
}
```

```ts
// apps/web/src/lib/api.ts
export const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000/api/v1";

export async function apiRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init.headers ?? {}),
    },
  });
  if (!response.ok) {
    throw new Error(`API request failed: ${response.status}`);
  }
  return (await response.json()) as T;
}
```

```tsx
// apps/web/src/layout/AppShell.tsx
import { useAuth } from "../auth/AuthProvider";

...
  const { session, logout } = useAuth();
  const visibleSections = SHELL_SECTIONS.filter((item) =>
    session?.sections.includes(item.path === "/" ? "overview" : item.path.slice(1)),
  );
...
          <nav className="nav">
            {visibleSections.map((item) => (
              ...
            ))}
          </nav>
          <button type="button" className="logout-button" onClick={logout}>
            Sign out
          </button>
```

```css
/* apps/web/src/styles.css */
.login-page {
  min-height: 100vh;
  display: grid;
  place-items: center;
  padding: 32px;
}

.login-card {
  width: min(420px, 100%);
  padding: 32px;
  border-radius: 20px;
  border: 1px solid var(--line);
  background: rgba(255, 255, 255, 0.92);
  box-shadow: 0 18px 44px rgba(23, 33, 43, 0.08);
}

.logout-button {
  margin-top: 16px;
  width: 100%;
}
```

- [ ] **Step 4: Run the frontend tests and build**

Run:

```bash
npm --prefix apps/web run test -- --run
npm --prefix apps/web run build
```

Expected:

- Vitest PASS with the updated auth-shell tests
- build succeeds without type or route errors

- [ ] **Step 5: Commit**

```bash
git add apps/web/src/auth/types.ts apps/web/src/auth/storage.ts apps/web/src/auth/sessionApi.ts apps/web/src/auth/AuthProvider.tsx apps/web/src/pages/LoginPage.tsx apps/web/src/App.tsx apps/web/src/routes.tsx apps/web/src/layout/AppShell.tsx apps/web/src/lib/api.ts apps/web/src/styles.css apps/web/src/App.test.tsx
git commit -m "feat: add phase2 role-aware web shell"
```

## Phase 2 Final Verification

- [ ] Run the focused backend Phase 2 tests

```bash
uv run pytest tests/system/test_rbac_models.py tests/system/test_auth_api.py tests/system/test_rbac_bootstrap.py -v
```

Expected:

- PASS with all Phase 2 backend tests green

- [ ] Run the full system test suite

```bash
uv run pytest tests/system -v
```

Expected:

- PASS with Phase 1 and Phase 2 system tests green together

- [ ] Run the frontend suite and build

```bash
npm --prefix apps/web run test -- --run
npm --prefix apps/web run build
```

Expected:

- Vitest PASS
- Vite build PASS

- [ ] Run migration and bootstrap smoke checks

```bash
CITYMOT_DATABASE_URL=sqlite+pysqlite:///runtime/phase2_final.db uv run alembic upgrade head
CITYMOT_DATABASE_URL=sqlite+pysqlite:///runtime/phase2_final.db uv run python -m apps.api.bootstrap.seed_rbac
```

Expected:

- Alembic upgrades to `20260328_0002`
- seed command prints a summary including `system_admin`, `monitoring_operator`, and `analyst`

- [ ] Run backend auth smoke

```bash
uv run python - <<'PY'
from apps.api.main import create_app

app = create_app()
print(app.title)
print(sorted(route.path for route in app.routes if route.path.startswith("/api/v1/")))
PY
```

Expected:

- prints `City MOT Platform`
- includes `/api/v1/auth/login`, `/api/v1/auth/me`, `/api/v1/shell/system`, and `/api/v1/shell/algorithm-lab`

- [ ] Create the Phase 2 completion commit

```bash
git add pyproject.toml apps/api alembic .env.system.example scripts/dev/start_system.sh tests/system apps/web README.md
git commit -m "feat: deliver phase2 rbac foundation"
```

## Handoff Notes for Phase 3

Phase 3 must assume:

- authenticated users already resolve to canonical `system_admin`, `monitoring_operator`, and `analyst` roles
- section visibility in the frontend comes from backend-issued session payloads rather than hard-coded demo branches
- security/admin tables already exist and must be extended, not replaced
- device and ingestion work must attach to the existing permission model instead of bypassing it
