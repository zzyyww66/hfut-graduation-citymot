# Phase 3 Device Management and Unified Ingestion Layer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the Phase 3 device-management slice so cameras and edge nodes can be configured and started through the platform, using one backend session contract for file replay, simulated edge replay, and RTSP sources.

**Architecture:** Extend the Phase 2 FastAPI and React shells with a dedicated `devices` domain that owns device metadata, source normalization, and stream-session lifecycle state. Keep the implementation strictly at the Phase 3 boundary: persist device/session data, expose protected CRUD and start/stop APIs, and replace the `/devices` placeholder with a real management page, but do not pull in recording segments, tracker workers, result ingest, playback, or rule evaluation yet.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy, Alembic, React, TypeScript, Vite, pytest, Vitest

---

## Scope Guard

Phase 3 implements only the approved spec scope from `docs/superpowers/specs/2026-03-27-city-mot-system-design.md`:

- camera and edge-node CRUD
- source adapter abstraction for `file`, `simulated_edge`, and `rtsp`
- stream session start/stop with health and reconnect state
- Phase 3 device-management UI
- persistence for `edge_nodes`, `cameras`, `camera_groups`, `camera_group_members`, and `stream_sessions`

Phase 3 does **not** implement:

- recording segments
- live analyzer workers
- structured tracking-result ingest
- playback, track search, or result versions
- region-rule CRUD
- algorithm-lab artifacts or APIs

## File Structure Map

### Backend and shared files

- Modify: `apps/api/settings.py`
  - add Phase 3 runtime settings for simulated-edge roots and reconnect defaults
- Modify: `apps/api/main.py`
  - register the new Phase 3 device router
- Modify: `apps/api/db/models/__init__.py`
  - export the Phase 3 device/session models
- Create: `apps/api/db/models/devices.py`
  - define `EdgeNode`, `Camera`, `CameraGroup`, the `camera_group_members` association table, and `StreamSession`
- Create: `apps/api/devices/__init__.py`
- Create: `apps/api/devices/schemas.py`
  - request/response models for devices and stream sessions
- Create: `apps/api/devices/service.py`
  - edge-node and camera CRUD helpers
- Create: `apps/api/devices/adapters.py`
  - normalized source-adapter contracts for `file`, `simulated_edge`, and `rtsp`
- Create: `apps/api/devices/session_service.py`
  - stream-session start/stop logic, health state, reconnect metadata
- Create: `apps/api/routes/devices.py`
  - protected device/session endpoints under `/api/v1/devices`
- Create: `alembic/versions/20260328_0003_phase3_devices.py`
  - create the Phase 3 device/session tables
- Modify: `.env.system.example`
  - document Phase 3 device/runtime env vars
- Modify: `README.md`
  - document the Phase 3 device workflow and source configuration

### Backend tests

- Create: `tests/system/test_device_models.py`
  - verify settings defaults and migration-created Phase 3 tables
- Create: `tests/system/test_stream_sessions.py`
  - verify adapter normalization and session lifecycle state
- Create: `tests/system/test_devices_api.py`
  - verify protected CRUD, session listing, and start/stop endpoints

### Frontend files

- Create: `apps/web/src/devices/types.ts`
  - shared device/session types
- Create: `apps/web/src/devices/deviceApi.ts`
  - API helpers for Phase 3 device endpoints
- Create: `apps/web/src/pages/DevicesPage.tsx`
  - the first real Phase 3 page replacing the devices placeholder
- Create: `apps/web/src/pages/DevicesPage.test.tsx`
  - focused tests for device data loading and session controls
- Modify: `apps/web/src/routes.tsx`
  - render `DevicesPage` at `/devices` instead of the placeholder
- Modify: `apps/web/src/layout/AppShell.tsx`
  - update device-section copy from “reserved” to “Phase 3”
- Modify: `apps/web/src/styles.css`
  - add form/table/status styling for the new devices page
- Modify: `apps/web/src/App.test.tsx`
  - keep Phase 2 auth-shell coverage aligned with the new real `/devices` page

## Canonical Phase 3 Contracts

Use these values consistently across models, services, routes, tests, and frontend filtering:

```python
SOURCE_TYPES = ("file", "simulated_edge", "rtsp")
EDGE_NODE_TYPES = ("simulated_edge", "single_machine", "remote_edge")
SESSION_STATUSES = ("idle", "starting", "running", "degraded", "stopped", "failed")
```

```python
DEFAULT_SIMULATED_EDGE_ROOT = "runtime/demo/streams"
DEFAULT_RTSP_CONNECT_TIMEOUT_SECONDS = 10
DEFAULT_STREAM_RECONNECT_BACKOFF_SECONDS = 5
```

```ts
type SourceType = "file" | "simulated_edge" | "rtsp";
type EdgeNodeType = "simulated_edge" | "single_machine" | "remote_edge";
type SessionStatus = "idle" | "starting" | "running" | "degraded" | "stopped" | "failed";
```

### Task 1: Add Phase 3 Device Schema, Migration, and Runtime Settings

**Files:**
- Modify: `apps/api/settings.py`
- Modify: `apps/api/db/models/__init__.py`
- Create: `apps/api/db/models/devices.py`
- Create: `alembic/versions/20260328_0003_phase3_devices.py`
- Modify: `.env.system.example`
- Create: `tests/system/test_device_models.py`

- [ ] **Step 1: Write the failing schema/settings test**

```python
# tests/system/test_device_models.py
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from apps.api.db.base import Base
from apps.api.settings import Settings


def clear_phase_three_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CITYMOT_SIMULATED_EDGE_ROOT", raising=False)
    monkeypatch.delenv("CITYMOT_RTSP_CONNECT_TIMEOUT_SECONDS", raising=False)
    monkeypatch.delenv("CITYMOT_STREAM_RECONNECT_BACKOFF_SECONDS", raising=False)


def test_phase_three_settings_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_phase_three_env(monkeypatch)

    settings = Settings(_env_file=None)

    assert settings.simulated_edge_root == Path("runtime/demo/streams")
    assert settings.rtsp_connect_timeout_seconds == 10
    assert settings.stream_reconnect_backoff_seconds == 5


def test_phase_three_tables_are_registered() -> None:
    assert {
        "edge_nodes",
        "cameras",
        "camera_groups",
        "camera_group_members",
        "stream_sessions",
    } <= set(Base.metadata.tables)


def test_phase_three_migration_creates_device_tables(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase3_devices.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)

    command.upgrade(Config("alembic.ini"), "head")

    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        assert {
            "edge_nodes",
            "cameras",
            "camera_groups",
            "camera_group_members",
            "stream_sessions",
        } <= set(inspector.get_table_names())
    finally:
        engine.dispose()
```

- [ ] **Step 2: Run the test to verify it fails**

Run:

```bash
uv run pytest tests/system/test_device_models.py -q
```

Expected:

- FAIL with `ModuleNotFoundError: No module named 'apps.api.db.models.devices'`
- or FAIL because the Phase 3 Alembic revision does not exist yet

- [ ] **Step 3: Write the minimal implementation**

```python
# apps/api/settings.py
class Settings(BaseSettings):
    ...
    simulated_edge_root: Path = Field(default_factory=lambda: Path("runtime/demo/streams"))
    rtsp_connect_timeout_seconds: int = 10
    stream_reconnect_backoff_seconds: int = 5
```

```python
# apps/api/db/models/devices.py
from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, JSON, String, Table, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from apps.api.db.base import Base

camera_group_members = Table(
    "camera_group_members",
    Base.metadata,
    Column("camera_group_id", ForeignKey("camera_groups.id", ondelete="CASCADE"), primary_key=True),
    Column("camera_id", ForeignKey("cameras.id", ondelete="CASCADE"), primary_key=True),
)


class EdgeNode(Base):
    __tablename__ = "edge_nodes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    node_type: Mapped[str] = mapped_column(String(32), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    cameras: Mapped[list["Camera"]] = relationship(back_populates="edge_node")


class Camera(Base):
    __tablename__ = "cameras"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    edge_node_id: Mapped[int | None] = mapped_column(ForeignKey("edge_nodes.id", ondelete="SET NULL"), nullable=True)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_uri: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="idle", server_default="idle")
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    config: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    edge_node: Mapped[EdgeNode | None] = relationship(back_populates="cameras")
    groups: Mapped[list["CameraGroup"]] = relationship(secondary=camera_group_members, back_populates="cameras")
    stream_sessions: Mapped[list["StreamSession"]] = relationship(back_populates="camera")


class CameraGroup(Base):
    __tablename__ = "camera_groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    cameras: Mapped[list[Camera]] = relationship(secondary=camera_group_members, back_populates="groups")


class StreamSession(Base):
    __tablename__ = "stream_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    health_state: Mapped[str] = mapped_column(String(32), nullable=False)
    reconnect_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    reconnect_backoff_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    normalized_source: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    camera: Mapped[Camera] = relationship(back_populates="stream_sessions")
```

```python
# apps/api/db/models/__init__.py
from apps.api.db.models.auth import AuditLog, Permission, Role, User, role_permissions, user_roles
from apps.api.db.models.devices import Camera, CameraGroup, EdgeNode, StreamSession, camera_group_members
from apps.api.db.models.system_info import SystemInfo

__all__ = [
    "AuditLog",
    "Camera",
    "CameraGroup",
    "EdgeNode",
    "Permission",
    "Role",
    "StreamSession",
    "SystemInfo",
    "User",
    "camera_group_members",
    "role_permissions",
    "user_roles",
]
```

```python
# alembic/versions/20260328_0003_phase3_devices.py
def upgrade() -> None:
    op.create_table(
        "edge_nodes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("slug", sa.String(length=64), nullable=False, unique=True),
        sa.Column("name", sa.String(length=128), nullable=False, unique=True),
        sa.Column("node_type", sa.String(length=32), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "cameras",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("slug", sa.String(length=64), nullable=False, unique=True),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("edge_node_id", sa.Integer(), sa.ForeignKey("edge_nodes.id", ondelete="SET NULL"), nullable=True),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("source_uri", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=32), server_default="idle", nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("config", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "camera_groups",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("slug", sa.String(length=64), nullable=False, unique=True),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
    )
    op.create_table(
        "camera_group_members",
        sa.Column("camera_group_id", sa.Integer(), sa.ForeignKey("camera_groups.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("camera_id", sa.Integer(), sa.ForeignKey("cameras.id", ondelete="CASCADE"), primary_key=True),
    )
    op.create_table(
        "stream_sessions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("camera_id", sa.Integer(), sa.ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("health_state", sa.String(length=32), nullable=False),
        sa.Column("reconnect_attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("reconnect_backoff_seconds", sa.Integer(), nullable=False),
        sa.Column("normalized_source", sa.JSON(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("stopped_at", sa.DateTime(timezone=True), nullable=True),
    )
```

```dotenv
# .env.system.example
CITYMOT_SIMULATED_EDGE_ROOT=runtime/demo/streams
CITYMOT_RTSP_CONNECT_TIMEOUT_SECONDS=10
CITYMOT_STREAM_RECONNECT_BACKOFF_SECONDS=5
```

- [ ] **Step 4: Run the test to verify it passes**

Run:

```bash
uv run pytest tests/system/test_device_models.py -q
```

Expected:

- PASS with `3 passed`

- [ ] **Step 5: Commit**

```bash
git add apps/api/settings.py apps/api/db/models/__init__.py apps/api/db/models/devices.py \
  alembic/versions/20260328_0003_phase3_devices.py .env.system.example \
  tests/system/test_device_models.py
git commit -m "feat: add phase3 device schema and settings"
```

### Task 2: Implement Source Adapters and Stream Session Lifecycle

**Files:**
- Create: `apps/api/devices/__init__.py`
- Create: `apps/api/devices/adapters.py`
- Create: `apps/api/devices/session_service.py`
- Create: `tests/system/test_stream_sessions.py`

- [ ] **Step 1: Write the failing session-lifecycle test**

```python
# tests/system/test_stream_sessions.py
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select

from apps.api.db.models.devices import Camera, EdgeNode, StreamSession
from apps.api.db.session import SessionLocal, configure_session_local
from apps.api.devices.session_service import start_stream_session, stop_stream_session


@pytest.fixture
def configured_db(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase3_sessions.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    command.upgrade(Config("alembic.ini"), "head")
    configure_session_local(database_url)
    return database_url


def test_file_camera_session_starts_running(
    configured_db: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    video_file = tmp_path / "demo-01.mp4"
    video_file.write_bytes(b"fake-video")

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="lab-node", name="Lab Node", node_type="single_machine")
        camera = Camera(
            slug="lab-cam-01",
            name="Lab Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(video_file),
        )
        session.add_all([edge_node, camera])
        session.commit()

        stream_session = start_stream_session(session, camera.id)

        assert stream_session.status == "running"
        assert stream_session.health_state == "healthy"
        assert stream_session.reconnect_attempts == 0
        assert stream_session.normalized_source["resolved_uri"] == str(video_file)


def test_missing_simulated_edge_source_starts_degraded(
    configured_db: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CITYMOT_SIMULATED_EDGE_ROOT", str(tmp_path / "demo"))

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="demo-node", name="Demo Node", node_type="simulated_edge")
        camera = Camera(
            slug="demo-01",
            name="Demo 01",
            edge_node=edge_node,
            source_type="simulated_edge",
            source_uri="demo-01.mp4",
        )
        session.add_all([edge_node, camera])
        session.commit()

        stream_session = start_stream_session(session, camera.id)

        assert stream_session.status == "degraded"
        assert stream_session.health_state == "waiting_for_source"
        assert stream_session.reconnect_attempts == 1
        assert "demo-01.mp4" in stream_session.last_error


def test_stop_stream_session_marks_latest_running_session_stopped(
    configured_db: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    video_file = tmp_path / "demo-02.mp4"
    video_file.write_bytes(b"fake-video")

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="lab-node", name="Lab Node", node_type="single_machine")
        camera = Camera(
            slug="lab-cam-02",
            name="Lab Camera 02",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(video_file),
        )
        session.add_all([edge_node, camera])
        session.commit()

        started = start_stream_session(session, camera.id)
        stopped = stop_stream_session(session, camera.id)

        assert started.id == stopped.id
        assert stopped.status == "stopped"
        assert stopped.stopped_at is not None
        persisted = session.scalar(select(StreamSession).where(StreamSession.id == stopped.id))
        assert persisted is not None
        assert persisted.status == "stopped"
```

- [ ] **Step 2: Run the test to verify it fails**

Run:

```bash
uv run pytest tests/system/test_stream_sessions.py -q
```

Expected:

- FAIL with `ModuleNotFoundError: No module named 'apps.api.devices'`
- or FAIL because `start_stream_session` / `stop_stream_session` do not exist yet

- [ ] **Step 3: Write the minimal implementation**

```python
# apps/api/devices/adapters.py
from dataclasses import asdict, dataclass
from pathlib import Path

from apps.api.db.models.devices import Camera
from apps.api.settings import get_settings


@dataclass(frozen=True)
class NormalizedSource:
    source_type: str
    resolved_uri: str
    health_state: str
    last_error: str | None

    def to_json(self) -> dict[str, object]:
        return asdict(self)


def normalize_camera_source(camera: Camera) -> NormalizedSource:
    settings = get_settings()

    if camera.source_type == "file":
        path = Path(camera.source_uri)
        return NormalizedSource(
            source_type="file",
            resolved_uri=str(path),
            health_state="healthy" if path.exists() else "missing",
            last_error=None if path.exists() else f"File source does not exist: {path}",
        )

    if camera.source_type == "simulated_edge":
        path = settings.simulated_edge_root / camera.source_uri
        return NormalizedSource(
            source_type="simulated_edge",
            resolved_uri=str(path),
            health_state="healthy" if path.exists() else "waiting_for_source",
            last_error=None if path.exists() else f"Simulated edge source does not exist: {path}",
        )

    if camera.source_type == "rtsp":
        uri = camera.source_uri.strip()
        is_valid = uri.startswith("rtsp://")
        return NormalizedSource(
            source_type="rtsp",
            resolved_uri=uri,
            health_state="healthy" if is_valid else "invalid_rtsp_uri",
            last_error=None if is_valid else f"RTSP source must start with rtsp://: {uri}",
        )

    raise ValueError(f"Unsupported source type: {camera.source_type}")
```

```python
# apps/api/devices/session_service.py
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.db.models.devices import Camera, StreamSession
from apps.api.devices.adapters import normalize_camera_source
from apps.api.settings import get_settings


def start_stream_session(db: Session, camera_id: int) -> StreamSession:
    camera = db.scalar(select(Camera).where(Camera.id == camera_id))
    if camera is None:
        raise ValueError(f"Camera {camera_id} does not exist")

    normalized = normalize_camera_source(camera)
    status = "running" if normalized.health_state == "healthy" else "degraded"
    reconnect_attempts = 0 if status == "running" else 1

    stream_session = StreamSession(
        camera_id=camera.id,
        status=status,
        health_state=normalized.health_state,
        reconnect_attempts=reconnect_attempts,
        reconnect_backoff_seconds=get_settings().stream_reconnect_backoff_seconds,
        normalized_source=normalized.to_json(),
        last_error=normalized.last_error,
    )
    camera.status = status
    camera.last_error = normalized.last_error
    db.add(stream_session)
    db.add(camera)
    db.commit()
    db.refresh(stream_session)
    return stream_session


def stop_stream_session(db: Session, camera_id: int) -> StreamSession:
    stream_session = db.scalar(
        select(StreamSession)
        .where(StreamSession.camera_id == camera_id, StreamSession.stopped_at.is_(None))
        .order_by(StreamSession.started_at.desc())
    )
    if stream_session is None:
        raise ValueError(f"Camera {camera_id} has no active stream session")

    camera = db.scalar(select(Camera).where(Camera.id == camera_id))
    assert camera is not None

    stream_session.status = "stopped"
    stream_session.stopped_at = datetime.now(UTC)
    camera.status = "stopped"
    db.add_all([stream_session, camera])
    db.commit()
    db.refresh(stream_session)
    return stream_session
```

```python
# apps/api/devices/__init__.py
"""Phase 3 device-management services."""
```

- [ ] **Step 4: Run the test to verify it passes**

Run:

```bash
uv run pytest tests/system/test_stream_sessions.py -q
```

Expected:

- PASS with `3 passed`

- [ ] **Step 5: Commit**

```bash
git add apps/api/devices/__init__.py apps/api/devices/adapters.py \
  apps/api/devices/session_service.py tests/system/test_stream_sessions.py
git commit -m "feat: add phase3 stream session lifecycle"
```

### Task 3: Add Protected Device and Stream APIs

**Files:**
- Create: `apps/api/devices/schemas.py`
- Create: `apps/api/devices/service.py`
- Create: `apps/api/routes/devices.py`
- Modify: `apps/api/main.py`
- Create: `tests/system/test_devices_api.py`

- [ ] **Step 1: Write the failing API test**

```python
# tests/system/test_devices_api.py
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.system.test_auth_api import (
    bearer_headers,
    build_client_with_seeded_canonical_roles,
    seed_canonical_role_user,
)
from apps.api.db.session import SessionLocal


def create_admin_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[TestClient, str]:
    client = build_client_with_seeded_canonical_roles(monkeypatch, tmp_path)
    with SessionLocal() as session:
        seed_canonical_role_user(
            session,
            role_slug="system_admin",
            email="admin@citymot.io",
            password="admin-pass",
            display_name="System Admin",
        )
    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@citymot.io", "password": "admin-pass"},
    )
    return client, str(login_response.json()["access_token"])


def test_system_admin_can_create_devices_and_start_session(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    video_file = tmp_path / "cam-01.mp4"
    video_file.write_bytes(b"video")
    client, access_token = create_admin_client(monkeypatch, tmp_path)

    edge_node = client.post(
        "/api/v1/devices/edge-nodes",
        headers=bearer_headers(access_token),
        json={"slug": "lab-node", "name": "Lab Node", "node_type": "single_machine"},
    )
    assert edge_node.status_code == 201

    camera = client.post(
        "/api/v1/devices/cameras",
        headers=bearer_headers(access_token),
        json={
            "slug": "cam-01",
            "name": "Camera 01",
            "edge_node_id": edge_node.json()["id"],
            "source_type": "file",
            "source_uri": str(video_file),
        },
    )
    assert camera.status_code == 201

    start = client.post(
        f"/api/v1/devices/cameras/{camera.json()['id']}/start",
        headers=bearer_headers(access_token),
    )
    assert start.status_code == 200
    assert start.json()["status"] == "running"
    assert start.json()["health_state"] == "healthy"

    listed_sessions = client.get(
        "/api/v1/devices/stream-sessions",
        headers=bearer_headers(access_token),
    )
    assert listed_sessions.status_code == 200
    assert listed_sessions.json()[0]["camera_id"] == camera.json()["id"]

    updated_camera = client.patch(
        f"/api/v1/devices/cameras/{camera.json()['id']}",
        headers=bearer_headers(access_token),
        json={"name": "Camera 01 Updated"},
    )
    assert updated_camera.status_code == 200
    assert updated_camera.json()["name"] == "Camera 01 Updated"

    deleted_camera = client.delete(
        f"/api/v1/devices/cameras/{camera.json()['id']}",
        headers=bearer_headers(access_token),
    )
    assert deleted_camera.status_code == 204

    deleted_node = client.delete(
        f"/api/v1/devices/edge-nodes/{edge_node.json()['id']}",
        headers=bearer_headers(access_token),
    )
    assert deleted_node.status_code == 204


def test_monitoring_operator_is_forbidden_from_device_routes(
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
    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": "operator@citymot.io", "password": "operator-pass"},
    )
    access_token = str(login_response.json()["access_token"])

    response = client.get("/api/v1/devices/edge-nodes", headers=bearer_headers(access_token))

    assert response.status_code == 403
```

- [ ] **Step 2: Run the test to verify it fails**

Run:

```bash
uv run pytest tests/system/test_devices_api.py -q
```

Expected:

- FAIL with `404 Not Found` for `/api/v1/devices/...`
- or FAIL because `PATCH`, `DELETE`, or `GET /stream-sessions` do not exist yet

- [ ] **Step 3: Write the minimal implementation**

```python
# apps/api/devices/schemas.py
from pydantic import BaseModel, ConfigDict


class EdgeNodeCreate(BaseModel):
    slug: str
    name: str
    node_type: str
    description: str | None = None


class EdgeNodeRead(EdgeNodeCreate):
    model_config = ConfigDict(from_attributes=True)
    id: int


class CameraCreate(BaseModel):
    slug: str
    name: str
    edge_node_id: int | None = None
    source_type: str
    source_uri: str


class EdgeNodeUpdate(BaseModel):
    name: str | None = None
    node_type: str | None = None
    description: str | None = None


class CameraUpdate(BaseModel):
    name: str | None = None
    edge_node_id: int | None = None
    source_type: str | None = None
    source_uri: str | None = None


class CameraRead(CameraCreate):
    model_config = ConfigDict(from_attributes=True)
    id: int
    status: str
    last_error: str | None = None


class StreamSessionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    camera_id: int
    status: str
    health_state: str
    reconnect_attempts: int
    reconnect_backoff_seconds: int
    last_error: str | None = None
```

```python
# apps/api/devices/service.py
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.db.models.devices import Camera, EdgeNode, StreamSession
from apps.api.devices.schemas import CameraCreate, CameraUpdate, EdgeNodeCreate, EdgeNodeUpdate


def list_edge_nodes(db: Session) -> list[EdgeNode]:
    return list(db.scalars(select(EdgeNode).order_by(EdgeNode.name)))


def create_edge_node(db: Session, payload: EdgeNodeCreate) -> EdgeNode:
    edge_node = EdgeNode(**payload.model_dump())
    db.add(edge_node)
    db.commit()
    db.refresh(edge_node)
    return edge_node


def list_cameras(db: Session) -> list[Camera]:
    return list(db.scalars(select(Camera).order_by(Camera.name)))


def create_camera(db: Session, payload: CameraCreate) -> Camera:
    camera = Camera(**payload.model_dump())
    db.add(camera)
    db.commit()
    db.refresh(camera)
    return camera


def update_edge_node(db: Session, edge_node_id: int, payload: EdgeNodeUpdate) -> EdgeNode:
    edge_node = db.scalar(select(EdgeNode).where(EdgeNode.id == edge_node_id))
    if edge_node is None:
        raise ValueError(f"Edge node {edge_node_id} does not exist")
    for field, value in payload.model_dump(exclude_none=True).items():
        setattr(edge_node, field, value)
    db.add(edge_node)
    db.commit()
    db.refresh(edge_node)
    return edge_node


def delete_edge_node(db: Session, edge_node_id: int) -> None:
    edge_node = db.scalar(select(EdgeNode).where(EdgeNode.id == edge_node_id))
    if edge_node is None:
        raise ValueError(f"Edge node {edge_node_id} does not exist")
    db.delete(edge_node)
    db.commit()


def update_camera(db: Session, camera_id: int, payload: CameraUpdate) -> Camera:
    camera = db.scalar(select(Camera).where(Camera.id == camera_id))
    if camera is None:
        raise ValueError(f"Camera {camera_id} does not exist")
    for field, value in payload.model_dump(exclude_none=True).items():
        setattr(camera, field, value)
    db.add(camera)
    db.commit()
    db.refresh(camera)
    return camera


def delete_camera(db: Session, camera_id: int) -> None:
    camera = db.scalar(select(Camera).where(Camera.id == camera_id))
    if camera is None:
        raise ValueError(f"Camera {camera_id} does not exist")
    db.delete(camera)
    db.commit()


def list_stream_sessions(db: Session) -> list[StreamSession]:
    return list(db.scalars(select(StreamSession).order_by(StreamSession.started_at.desc())))
```

```python
# apps/api/routes/devices.py
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from apps.api.auth.dependencies import get_db, require_permission
from apps.api.devices.schemas import (
    CameraCreate,
    CameraRead,
    CameraUpdate,
    EdgeNodeCreate,
    EdgeNodeRead,
    EdgeNodeUpdate,
    StreamSessionRead,
)
from apps.api.devices.service import (
    create_camera,
    create_edge_node,
    delete_camera,
    delete_edge_node,
    list_cameras,
    list_edge_nodes,
    list_stream_sessions,
    update_camera,
    update_edge_node,
)
from apps.api.devices.session_service import start_stream_session, stop_stream_session

router = APIRouter(prefix="/devices", tags=["devices"])


def _raise_not_found(error: ValueError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error))


@router.get("/edge-nodes", response_model=list[EdgeNodeRead])
def get_edge_nodes(
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:view")),
) -> list[EdgeNodeRead]:
    return [EdgeNodeRead.model_validate(node, from_attributes=True) for node in list_edge_nodes(db)]


@router.post("/edge-nodes", response_model=EdgeNodeRead, status_code=status.HTTP_201_CREATED)
def post_edge_node(
    payload: EdgeNodeCreate,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:view")),
) -> EdgeNodeRead:
    return EdgeNodeRead.model_validate(create_edge_node(db, payload), from_attributes=True)


@router.patch("/edge-nodes/{edge_node_id}", response_model=EdgeNodeRead)
def patch_edge_node(
    edge_node_id: int,
    payload: EdgeNodeUpdate,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:view")),
) -> EdgeNodeRead:
    try:
        edge_node = update_edge_node(db, edge_node_id, payload)
    except ValueError as error:
        raise _raise_not_found(error) from error
    return EdgeNodeRead.model_validate(edge_node, from_attributes=True)


@router.delete("/edge-nodes/{edge_node_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_edge_node(
    edge_node_id: int,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:view")),
) -> None:
    try:
        delete_edge_node(db, edge_node_id)
    except ValueError as error:
        raise _raise_not_found(error) from error


@router.get("/cameras", response_model=list[CameraRead])
def get_cameras(
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:view")),
) -> list[CameraRead]:
    return [CameraRead.model_validate(camera, from_attributes=True) for camera in list_cameras(db)]


@router.post("/cameras", response_model=CameraRead, status_code=status.HTTP_201_CREATED)
def post_camera(
    payload: CameraCreate,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:view")),
) -> CameraRead:
    return CameraRead.model_validate(create_camera(db, payload), from_attributes=True)


@router.patch("/cameras/{camera_id}", response_model=CameraRead)
def patch_camera(
    camera_id: int,
    payload: CameraUpdate,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:view")),
) -> CameraRead:
    try:
        camera = update_camera(db, camera_id, payload)
    except ValueError as error:
        raise _raise_not_found(error) from error
    return CameraRead.model_validate(camera, from_attributes=True)


@router.delete("/cameras/{camera_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_camera(
    camera_id: int,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:view")),
) -> None:
    try:
        delete_camera(db, camera_id)
    except ValueError as error:
        raise _raise_not_found(error) from error


@router.get("/stream-sessions", response_model=list[StreamSessionRead])
def get_stream_sessions(
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:view")),
) -> list[StreamSessionRead]:
    return [StreamSessionRead.model_validate(item, from_attributes=True) for item in list_stream_sessions(db)]


@router.post("/cameras/{camera_id}/start", response_model=StreamSessionRead)
def start_camera(
    camera_id: int,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:view")),
) -> StreamSessionRead:
    try:
        stream_session = start_stream_session(db, camera_id)
    except ValueError as error:
        raise _raise_not_found(error) from error
    return StreamSessionRead.model_validate(stream_session, from_attributes=True)


@router.post("/cameras/{camera_id}/stop", response_model=StreamSessionRead)
def stop_camera(
    camera_id: int,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:view")),
) -> StreamSessionRead:
    try:
        stream_session = stop_stream_session(db, camera_id)
    except ValueError as error:
        raise _raise_not_found(error) from error
    return StreamSessionRead.model_validate(stream_session, from_attributes=True)
```

```python
# apps/api/main.py
from apps.api.routes.devices import router as devices_router

def create_app() -> FastAPI:
    ...
    app.include_router(devices_router, prefix=settings.api_prefix)
    return app
```

- [ ] **Step 4: Run the test to verify it passes**

Run:

```bash
uv run pytest tests/system/test_devices_api.py -q
```

Expected:

- PASS with `2 passed`

- [ ] **Step 5: Commit**

```bash
git add apps/api/devices/schemas.py apps/api/devices/service.py apps/api/routes/devices.py \
  apps/api/main.py tests/system/test_devices_api.py
git commit -m "feat: add phase3 device management api"
```

### Task 4: Replace the Devices Placeholder with a Real Phase 3 Management Page

**Files:**
- Create: `apps/web/src/devices/types.ts`
- Create: `apps/web/src/devices/deviceApi.ts`
- Create: `apps/web/src/pages/DevicesPage.tsx`
- Create: `apps/web/src/pages/DevicesPage.test.tsx`
- Modify: `apps/web/src/routes.tsx`
- Modify: `apps/web/src/layout/AppShell.tsx`
- Modify: `apps/web/src/styles.css`
- Modify: `apps/web/src/App.test.tsx`
- Modify: `README.md`

- [ ] **Step 1: Write the failing frontend test**

```tsx
// apps/web/src/pages/DevicesPage.test.tsx
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { resetApiRuntimeConfigForTests } from "../lib/api";
import { DevicesPage } from "./DevicesPage";

function jsonResponse(body: unknown, init: ResponseInit = {}) {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
    ...init,
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
  resetApiRuntimeConfigForTests();
});

describe("DevicesPage", () => {
  test("creates devices and starts a camera session from the UI", async () => {
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = input.toString();

      if (url === "/citymot-runtime.json") {
        return Promise.resolve(
          jsonResponse({
            app_name: "City MOT Platform",
            api_prefix: "/api/v1",
            api_base_url: "http://localhost:8000/api/v1",
          }),
        );
      }

      if (url.endsWith("/devices/edge-nodes")) {
        if (init?.method === "POST") {
          return Promise.resolve(
            jsonResponse({ id: 1, slug: "lab-node", name: "Lab Node", node_type: "single_machine" }),
          );
        }
        return Promise.resolve(jsonResponse([]));
      }

      if (url.endsWith("/devices/cameras")) {
        if (init?.method === "POST") {
          return Promise.resolve(
            jsonResponse({
              id: 7,
              slug: "cam-01",
              name: "Camera 01",
              edge_node_id: 1,
              source_type: "file",
              source_uri: "/tmp/cam-01.mp4",
              status: "idle",
              last_error: null,
            }),
          );
        }
        return Promise.resolve(jsonResponse([]));
      }

      if (url.endsWith("/devices/stream-sessions")) {
        return Promise.resolve(jsonResponse([]));
      }

      if (url.endsWith("/devices/cameras/7/start")) {
        return Promise.resolve(
          jsonResponse({
            id: 11,
            camera_id: 7,
            status: "running",
            health_state: "healthy",
            reconnect_attempts: 0,
            reconnect_backoff_seconds: 5,
            last_error: null,
          }),
        );
      }

      return Promise.reject(new Error(`Unhandled request: ${url}`));
    });

    vi.stubGlobal("fetch", fetchMock);

    render(<DevicesPage accessToken="phase3-token" />);

    fireEvent.change(screen.getByLabelText(/edge node slug/i), {
      target: { value: "lab-node" },
    });
    fireEvent.change(screen.getByLabelText(/edge node name/i), {
      target: { value: "Lab Node" },
    });
    fireEvent.click(screen.getByRole("button", { name: /create edge node/i }));

    expect(await screen.findByText("Lab Node")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/camera slug/i), {
      target: { value: "cam-01" },
    });
    fireEvent.change(screen.getByLabelText(/camera name/i), {
      target: { value: "Camera 01" },
    });
    fireEvent.change(screen.getByLabelText(/camera source uri/i), {
      target: { value: "/tmp/cam-01.mp4" },
    });
    fireEvent.click(screen.getByRole("button", { name: /create camera/i }));

    fireEvent.click(screen.getByRole("button", { name: /start camera 01/i }));

    expect(await screen.findByText("running")).toBeInTheDocument();
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "http://localhost:8000/api/v1/devices/cameras/7/start",
        expect.objectContaining({ method: "POST" }),
      );
    });
  });
});
```

- [ ] **Step 2: Run the test to verify it fails**

Run:

```bash
npm --prefix apps/web test -- --run src/pages/DevicesPage.test.tsx
```

Expected:

- FAIL with `Cannot find module './DevicesPage'`
- or FAIL because the `/devices` UI still renders the placeholder

- [ ] **Step 3: Write the minimal implementation**

```ts
// apps/web/src/devices/types.ts
export type EdgeNode = {
  id: number;
  slug: string;
  name: string;
  node_type: "simulated_edge" | "single_machine" | "remote_edge";
};

export type Camera = {
  id: number;
  slug: string;
  name: string;
  edge_node_id: number | null;
  source_type: "file" | "simulated_edge" | "rtsp";
  source_uri: string;
  status: string;
  last_error: string | null;
};

export type StreamSession = {
  id: number;
  camera_id: number;
  status: string;
  health_state: string;
  reconnect_attempts: number;
  reconnect_backoff_seconds: number;
  last_error: string | null;
};
```

```ts
// apps/web/src/devices/deviceApi.ts
import { apiRequest } from "../lib/api";
import type { Camera, EdgeNode, StreamSession } from "./types";

export function listEdgeNodes(accessToken: string) {
  return apiRequest<EdgeNode[]>("/devices/edge-nodes", { accessToken });
}

export function listCameras(accessToken: string) {
  return apiRequest<Camera[]>("/devices/cameras", { accessToken });
}

export function listStreamSessions(accessToken: string) {
  return apiRequest<StreamSession[]>("/devices/stream-sessions", { accessToken });
}

export function createEdgeNode(accessToken: string, payload: Omit<EdgeNode, "id">) {
  return apiRequest<EdgeNode>("/devices/edge-nodes", {
    method: "POST",
    accessToken,
    body: payload,
  });
}

export function createCamera(accessToken: string, payload: Omit<Camera, "id" | "status" | "last_error">) {
  return apiRequest<Camera>("/devices/cameras", {
    method: "POST",
    accessToken,
    body: payload,
  });
}

export function startCamera(accessToken: string, cameraId: number) {
  return apiRequest<StreamSession>(`/devices/cameras/${cameraId}/start`, {
    method: "POST",
    accessToken,
  });
}

export function stopCamera(accessToken: string, cameraId: number) {
  return apiRequest<StreamSession>(`/devices/cameras/${cameraId}/stop`, {
    method: "POST",
    accessToken,
  });
}
```

```tsx
// apps/web/src/pages/DevicesPage.tsx
import { useEffect, useState } from "react";

import {
  createCamera,
  createEdgeNode,
  listCameras,
  listEdgeNodes,
  listStreamSessions,
  startCamera,
  stopCamera,
} from "../devices/deviceApi";
import type { Camera, EdgeNode, StreamSession } from "../devices/types";

type DevicesPageProps = {
  accessToken: string;
};

export function DevicesPage({ accessToken }: DevicesPageProps) {
  const [edgeNodes, setEdgeNodes] = useState<EdgeNode[]>([]);
  const [cameras, setCameras] = useState<Camera[]>([]);
  const [sessionStates, setSessionStates] = useState<Record<number, StreamSession>>({});
  const [edgeNodeDraft, setEdgeNodeDraft] = useState({ slug: "", name: "", node_type: "single_machine" });
  const [cameraDraft, setCameraDraft] = useState({
    slug: "",
    name: "",
    edge_node_id: 0,
    source_type: "file",
    source_uri: "",
  });

  async function load() {
    const [nextEdgeNodes, nextCameras, nextSessions] = await Promise.all([
      listEdgeNodes(accessToken),
      listCameras(accessToken),
      listStreamSessions(accessToken),
    ]);
    setEdgeNodes(nextEdgeNodes);
    setCameras(nextCameras);
    setSessionStates(
      Object.fromEntries(nextSessions.map((session) => [session.camera_id, session])),
    );
  }

  useEffect(() => {
    void load();
  }, []);

  return (
    <section className="page devices-page">
      <div className="page__lead">
        <div>
          <p className="page__eyebrow">Phase 3</p>
          <h2 className="page__title">Device & Rule Management</h2>
        </div>
      </div>

      <div className="devices-grid">
        <section className="devices-card">
          <h3>Create edge node</h3>
          <label className="devices-field">
            <span>Edge node slug</span>
            <input
              value={edgeNodeDraft.slug}
              onChange={(event) =>
                setEdgeNodeDraft((current) => ({ ...current, slug: event.target.value }))
              }
            />
          </label>
          <label className="devices-field">
            <span>Edge node name</span>
            <input
              value={edgeNodeDraft.name}
              onChange={(event) =>
                setEdgeNodeDraft((current) => ({ ...current, name: event.target.value }))
              }
            />
          </label>
          <button
            type="button"
            onClick={async () => {
              await createEdgeNode(accessToken, edgeNodeDraft);
              setEdgeNodeDraft({ slug: "", name: "", node_type: "single_machine" });
              await load();
            }}
          >
            Create edge node
          </button>

          <h3>Edge nodes</h3>
          <ul>
            {edgeNodes.map((edgeNode) => (
              <li key={edgeNode.id}>{edgeNode.name}</li>
            ))}
          </ul>
        </section>

        <section className="devices-card">
          <h3>Create camera</h3>
          <label className="devices-field">
            <span>Camera slug</span>
            <input
              value={cameraDraft.slug}
              onChange={(event) =>
                setCameraDraft((current) => ({ ...current, slug: event.target.value }))
              }
            />
          </label>
          <label className="devices-field">
            <span>Camera name</span>
            <input
              value={cameraDraft.name}
              onChange={(event) =>
                setCameraDraft((current) => ({ ...current, name: event.target.value }))
              }
            />
          </label>
          <label className="devices-field">
            <span>Camera source URI</span>
            <input
              value={cameraDraft.source_uri}
              onChange={(event) =>
                setCameraDraft((current) => ({ ...current, source_uri: event.target.value }))
              }
            />
          </label>
          <button
            type="button"
            onClick={async () => {
              await createCamera(accessToken, {
                ...cameraDraft,
                edge_node_id: edgeNodes[0]?.id ?? null,
              });
              setCameraDraft({
                slug: "",
                name: "",
                edge_node_id: 0,
                source_type: "file",
                source_uri: "",
              });
              await load();
            }}
          >
            Create camera
          </button>

          <h3>Cameras</h3>
          <ul>
            {cameras.map((camera) => (
              <li key={camera.id}>
                <div className="devices-row">
                  <span>{camera.name}</span>
                  <span>{sessionStates[camera.id]?.status ?? camera.status}</span>
                  <button
                    type="button"
                    onClick={async () => {
                      const nextSession = await startCamera(accessToken, camera.id);
                      setSessionStates((current) => ({ ...current, [camera.id]: nextSession }));
                    }}
                  >
                    Start {camera.name}
                  </button>
                  <button
                    type="button"
                    onClick={async () => {
                      const nextSession = await stopCamera(accessToken, camera.id);
                      setSessionStates((current) => ({ ...current, [camera.id]: nextSession }));
                    }}
                  >
                    Stop {camera.name}
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </section>
  );
}
```

```tsx
// apps/web/src/routes.tsx
import { DevicesPage } from "./pages/DevicesPage";

function renderSection(section: ShellSection, accessToken: string) {
  if (section.key === "devices") {
    return <DevicesPage accessToken={accessToken} />;
  }

  return renderPlaceholderPage(section);
}

function ProtectedShell() {
  ...
  return <AppShell />;
}

export function AppRoutes() {
  ...
  const accessToken = session?.access_token ?? "";
  return (
    <Routes>
      ...
      <Route element={<ProtectedShell />}>
        {visibleSections.map((section) =>
          section.path === "/" ? (
            <Route
              key={section.path}
              index
              element={renderSection(section, accessToken)}
            />
          ) : (
            <Route
              key={section.path}
              path={section.path}
              element={renderSection(section, accessToken)}
            />
          ),
        )}
      </Route>
    </Routes>
  );
}
```

```tsx
// apps/web/src/layout/AppShell.tsx
{
  key: "devices",
  path: "/devices",
  label: "Device & Rule Management",
  navPhase: "Phase 3",
  description:
    "Phase 3 activates device metadata, unified source setup, and stream-session controls.",
  phaseTag: "Phase 3",
  futurePhases: [
    "Cameras and edge nodes",
    "Unified source configuration",
    "Stream-session health and reconnect state",
  ],
},
```

```css
/* apps/web/src/styles.css */
.devices-page {
  gap: 1.5rem;
}

.devices-grid {
  display: grid;
  gap: 1rem;
  grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
}

.devices-card {
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 20px;
  padding: 1.25rem;
  background: rgba(10, 18, 28, 0.65);
}

.devices-field {
  display: grid;
  gap: 0.35rem;
  margin-bottom: 0.75rem;
}

.devices-row {
  display: grid;
  gap: 0.75rem;
  grid-template-columns: minmax(0, 1fr) auto auto auto;
  align-items: center;
}
```

```md
<!-- README.md -->
## Phase 3 Device Workflow

Phase 3 activates `/devices` as the first non-placeholder operations page.

1. Sign in as the seeded Phase 2 system admin.
2. Create an edge node and one or more cameras.
3. Configure camera sources as `file`, `simulated_edge`, or `rtsp`.
4. Start and stop stream sessions directly from the web UI.
```

- [ ] **Step 4: Run the test to verify it passes**

Run:

```bash
npm --prefix apps/web test -- --run src/pages/DevicesPage.test.tsx src/App.test.tsx
npm --prefix apps/web run build
```

Expected:

- PASS with the new devices-page tests green
- Vite production build exits `0`

- [ ] **Step 5: Commit**

```bash
git add apps/web/src/devices/types.ts apps/web/src/devices/deviceApi.ts \
  apps/web/src/pages/DevicesPage.tsx apps/web/src/pages/DevicesPage.test.tsx \
  apps/web/src/routes.tsx apps/web/src/layout/AppShell.tsx apps/web/src/styles.css \
  apps/web/src/App.test.tsx README.md
git commit -m "feat: add phase3 device management page"
```

## Verification Checklist

Run these commands after the full plan is implemented:

```bash
uv run pytest tests/system/test_device_models.py tests/system/test_stream_sessions.py tests/system/test_devices_api.py -q
uv run pytest tests/system -q
npm --prefix apps/web test -- --run
npm --prefix apps/web run build
```

Manual smoke checks:

```bash
uv run uvicorn apps.api.main:app --reload --host 0.0.0.0 --port 8000
npm --prefix apps/web run dev -- --host 0.0.0.0 --port 5173
```

Verify manually:

- log in as the seeded system admin
- open `/devices`
- create one edge node
- create one `file` camera pointing at a real local file
- start the file camera and confirm the UI shows `running`
- create one `simulated_edge` camera and confirm a missing source shows `degraded`
- create one `rtsp` camera with an invalid URI and confirm the UI surfaces the health error

## Self-Review

- **Spec coverage:** Task 1 covers the Phase 3 data-model and settings foundation; Task 2 covers source-adapter abstraction plus stream-session health/reconnect state; Task 3 covers protected camera/edge-node CRUD and start/stop APIs; Task 4 covers the device-management UI deliverable.
- **Placeholder scan:** No `TODO`, `TBD`, or “similar to Task N” placeholders remain.
- **Type consistency:** `source_type`, `node_type`, and `status` values are reused consistently across models, services, routes, tests, and frontend types.
