# Phase 4 Recording Segments and Time Index Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the Phase 4 recording slice so active `file` and `simulated_edge` sessions produce indexed fixed-duration segments, expose time-range query APIs with gap semantics, and surface recording health inside `/devices`.

**Architecture:** Keep Phase 3 stream sessions as the runtime orchestrator, but move recording into a separate `recordings` domain with its own models, recorder, services, schemas, and routes. Persist segment metadata in `recording_segments`, write segment payloads under `CITYMOT_RECORDINGS_ROOT`, and let the web shell consume recording-status and segment-query APIs without introducing a new top-level page.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy, Alembic, OpenCV, React, TypeScript, Vite, pytest, Vitest

---

## Scope Contract

**Source spec:** `docs/superpowers/specs/2026-03-27-city-mot-system-design.md` and approved design `docs/superpowers/specs/2026-03-29-phase-4-recording-index-design.md`

**Target slice:** `Phase 4: Recording Segments and Time Index`

**Locked requirements:**

- `fixed-duration segment recording`
- `segment metadata storage`
- `time-range segment query`
- `integrity and retention metadata`
- `recording health indicators`
- `all active streams produce indexed recording segments`

**Locked non-goals:**

- `one huge file per stream`

## Scope Decisions / Deviations

These deviations were explicitly approved before planning:

- Phase 4 implements full persisted segment recording for `file` and `simulated_edge`.
- `rtsp` keeps the recorder interface and regression-test contract in Phase 4, but real persisted RTSP segments are deferred to a later phase.
- Recording UI remains inside the existing `/devices` page rather than introducing a new top-level navigation area.

## File Structure Map

### Backend recording domain

- Modify: `apps/api/settings.py`
  - add Phase 4 recording settings for segment duration, retention window, and stale-health threshold
- Create: `apps/api/db/models/recordings.py`
  - define `RecordingSegment`
- Modify: `apps/api/db/models/devices.py`
  - add relationships from `Camera` and `StreamSession` to `RecordingSegment`
- Modify: `apps/api/db/models/__init__.py`
  - export `RecordingSegment`
- Create: `apps/api/recordings/__init__.py`
  - centralize Phase 4 recording constants
- Create: `apps/api/recordings/schemas.py`
  - Pydantic request/response models for recording status, gaps, and segment queries
- Create: `apps/api/recordings/service.py`
  - persistence helpers, degraded-gap resolution, retention evaluation, and status summaries that merge DB state with runtime writer snapshots
- Create: `apps/api/recordings/recorder.py`
  - segment writer / finalizer with a no-op RTSP contract implementation
- Create: `apps/api/routes/recordings.py`
  - `/api/v1/recordings` routes for status and time-range query
- Modify: `apps/api/devices/runtime.py`
  - drive recorder lifecycle from the session worker
- Modify: `apps/api/devices/session_service.py`
  - pass recorder metadata into `RuntimeSessionDescriptor`
- Modify: `apps/api/main.py`
  - register the recordings router
- Modify: `apps/api/routes/system.py`
  - bump phase metadata to `phase-4-recording-index`
- Create: `alembic/versions/20260329_0005_phase4_recordings.py`
  - create `recording_segments` and supporting indexes

### Backend tests

- Create: `tests/system/test_recording_models.py`
  - assert settings defaults, model registration, migration columns, and foreign keys
- Create: `tests/system/test_recording_runtime.py`
  - assert segment writes, rollover, partial segments, write-failure degradation, and RTSP no-op contract
- Create: `tests/system/test_recordings_api.py`
  - assert status summaries, time-range queries, degraded gaps, and expired-segment filtering
- Modify: `tests/system/test_api_health.py`
  - assert Phase 4 meta label
- Modify: `tests/system/test_runtime_files.py`
  - assert env-template and README Phase 4 docs
- Modify: `tests/system/test_settings.py`
  - assert new Phase 4 settings defaults and validation

### Frontend

- Create: `apps/web/src/recordings/types.ts`
  - recording status, gap, and query-result types
- Create: `apps/web/src/recordings/recordingApi.ts`
  - recording status list and time-range query fetch helpers
- Modify: `apps/web/src/pages/DevicesPage.tsx`
  - add per-camera recording health, retention summary, selected-camera recent segments, and time-range query panel
- Modify: `apps/web/src/pages/DevicesPage.test.tsx`
  - cover recording-status rendering and gap-aware query results

### Docs / environment

- Modify: `.env.system.example`
  - document new recording settings
- Modify: `README.md`
  - document the Phase 4 recording workflow and current RTSP limitation

## Canonical Phase 4 Contracts

Use these values consistently across settings, models, services, routes, tests, and frontend code:

```python
RECORDING_SEGMENT_STATUSES = ("writing", "finalized", "partial", "failed", "expired")
RECORDING_INTEGRITY_FLAGS = ("ok", "truncated", "missing_file", "corrupt")
RECORDING_HEALTH_STATES = ("idle", "recording", "degraded", "stale")
DEFAULT_RECORDING_CONTAINER = "jpeg_sequence"
DEFAULT_RECORDING_CODEC = "jpeg"
RECORDING_GAP_REASONS = ("missing_coverage", "degraded_segment")
```

```python
DEFAULT_RECORDING_SEGMENT_DURATION_SECONDS = 15
DEFAULT_RECORDING_RETENTION_DAYS = 7
DEFAULT_RECORDING_HEALTH_STALE_SECONDS = 30
```

```ts
type RecordingSegmentStatus = "writing" | "finalized" | "partial" | "failed" | "expired";
type RecordingIntegrityFlag = "ok" | "truncated" | "missing_file" | "corrupt";
type RecordingHealthState = "idle" | "recording" | "degraded" | "stale";
```

### Task 1: Add Phase 4 Settings, Schema, and Migration

**Files:**
- Modify: `apps/api/settings.py`
- Create: `apps/api/db/models/recordings.py`
- Modify: `apps/api/db/models/devices.py`
- Modify: `apps/api/db/models/__init__.py`
- Create: `apps/api/recordings/__init__.py`
- Create: `apps/api/recordings/schemas.py`
- Create: `alembic/versions/20260329_0005_phase4_recordings.py`
- Create: `tests/system/test_recording_models.py`
- Modify: `tests/system/test_settings.py`
- Modify: `.env.system.example`

- [ ] **Step 1: Write the failing schema and settings tests**

```python
# tests/system/test_recording_models.py
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from apps.api.db.base import Base
from apps.api.settings import Settings


def clear_phase_four_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CITYMOT_RECORDING_SEGMENT_DURATION_SECONDS", raising=False)
    monkeypatch.delenv("CITYMOT_RECORDING_RETENTION_DAYS", raising=False)
    monkeypatch.delenv("CITYMOT_RECORDING_HEALTH_STALE_SECONDS", raising=False)


def test_phase_four_settings_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_phase_four_env(monkeypatch)
    settings = Settings(_env_file=None)

    assert settings.recording_segment_duration_seconds == 15
    assert settings.recording_retention_days == 7
    assert settings.recording_health_stale_seconds == 30


def test_phase_four_tables_are_registered() -> None:
    assert "recording_segments" in Base.metadata.tables


def test_phase_four_migration_creates_recording_segments_table(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase4_recordings.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)

    command.upgrade(Config("alembic.ini"), "head")

    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        columns = {column["name"]: column for column in inspector.get_columns("recording_segments")}

        assert columns["camera_id"]["nullable"] is False
        assert columns["stream_session_id"]["nullable"] is False
        assert columns["segment_index"]["nullable"] is False
        assert columns["local_path"]["nullable"] is False
        assert columns["status"]["nullable"] is False
        assert columns["integrity_flag"]["nullable"] is False
        assert columns["created_at"]["nullable"] is False
        assert columns["updated_at"]["nullable"] is False
    finally:
        engine.dispose()
```

```python
# tests/system/test_settings.py
def test_phase_four_recording_settings_defaults_ignore_env_file(monkeypatch, tmp_path):
    monkeypatch.delenv("CITYMOT_RECORDING_SEGMENT_DURATION_SECONDS", raising=False)
    monkeypatch.delenv("CITYMOT_RECORDING_RETENTION_DAYS", raising=False)
    monkeypatch.delenv("CITYMOT_RECORDING_HEALTH_STALE_SECONDS", raising=False)

    settings = Settings(_env_file=None)

    assert settings.recording_segment_duration_seconds == 15
    assert settings.recording_retention_days == 7
    assert settings.recording_health_stale_seconds == 30
```

- [ ] **Step 2: Run the tests to verify they fail**

Run:

```bash
uv run pytest tests/system/test_recording_models.py tests/system/test_settings.py -q
```

Expected:

- FAIL with `AttributeError: 'Settings' object has no attribute 'recording_segment_duration_seconds'`
- or FAIL because `recording_segments` / revision `20260329_0005` do not exist yet

- [ ] **Step 3: Write the minimal implementation**

```python
# apps/api/settings.py
class Settings(BaseSettings):
    ...
    recording_segment_duration_seconds: int = Field(default=15, gt=0)
    recording_retention_days: int = Field(default=7, gt=0)
    recording_health_stale_seconds: int = Field(default=30, gt=0)
```

```python
# apps/api/recordings/__init__.py
RECORDING_SEGMENT_STATUSES = ("writing", "finalized", "partial", "failed", "expired")
RECORDING_INTEGRITY_FLAGS = ("ok", "truncated", "missing_file", "corrupt")
RECORDING_HEALTH_STATES = ("idle", "recording", "degraded", "stale")
DEFAULT_RECORDING_CONTAINER = "jpeg_sequence"
DEFAULT_RECORDING_CODEC = "jpeg"
```

```python
# apps/api/recordings/schemas.py
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class RecordingSegmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    camera_id: int
    stream_session_id: int
    segment_index: int
    start_timestamp: datetime
    end_timestamp: datetime
    local_path: str
    container: str
    codec: str
    fps: float
    frame_count: int
    duration_seconds: float
    status: str
    integrity_flag: str
    last_error: str | None = None
    retention_expires_at: datetime | None = None
```

```python
# apps/api/db/models/recordings.py
from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from apps.api.db.base import Base


class RecordingSegment(Base):
    __tablename__ = "recording_segments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False, index=True)
    stream_session_id: Mapped[int] = mapped_column(
        ForeignKey("stream_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    segment_index: Mapped[int] = mapped_column(Integer, nullable=False)
    start_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    end_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    local_path: Mapped[str] = mapped_column(Text, nullable=False)
    container: Mapped[str] = mapped_column(String(32), nullable=False)
    codec: Mapped[str] = mapped_column(String(32), nullable=False)
    fps: Mapped[float] = mapped_column(Float, nullable=False)
    frame_count: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_seconds: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    integrity_flag: Mapped[str] = mapped_column(String(32), nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    retention_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    camera = relationship("Camera", back_populates="recording_segments")
    stream_session = relationship("StreamSession", back_populates="recording_segments")
```

```python
# apps/api/db/models/devices.py
class Camera(Base):
    ...
    recording_segments: Mapped[list["RecordingSegment"]] = relationship(
        back_populates="camera",
        cascade="all, delete-orphan",
    )


class StreamSession(Base):
    ...
    recording_segments: Mapped[list["RecordingSegment"]] = relationship(
        back_populates="stream_session",
        cascade="all, delete-orphan",
    )
```

```python
# apps/api/db/models/__init__.py
from apps.api.db.models.recordings import RecordingSegment

__all__ = [
    ...
    "RecordingSegment",
]
```

```python
# alembic/versions/20260329_0005_phase4_recordings.py
revision = "20260329_0005"
down_revision = "20260328_0004"


def upgrade() -> None:
    op.create_table(
        "recording_segments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("camera_id", sa.Integer(), sa.ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "stream_session_id",
            sa.Integer(),
            sa.ForeignKey("stream_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("segment_index", sa.Integer(), nullable=False),
        sa.Column("start_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("local_path", sa.Text(), nullable=False),
        sa.Column("container", sa.String(length=32), nullable=False),
        sa.Column("codec", sa.String(length=32), nullable=False),
        sa.Column("fps", sa.Float(), nullable=False),
        sa.Column("frame_count", sa.Integer(), nullable=False),
        sa.Column("duration_seconds", sa.Float(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("integrity_flag", sa.String(length=32), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("retention_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_recording_segments_camera_id", "recording_segments", ["camera_id"])
    op.create_index("ix_recording_segments_start_timestamp", "recording_segments", ["start_timestamp"])
    op.create_index("ix_recording_segments_end_timestamp", "recording_segments", ["end_timestamp"])
    op.create_index("ix_recording_segments_retention_expires_at", "recording_segments", ["retention_expires_at"])
```

```dotenv
# .env.system.example
CITYMOT_RECORDING_SEGMENT_DURATION_SECONDS=15
CITYMOT_RECORDING_RETENTION_DAYS=7
CITYMOT_RECORDING_HEALTH_STALE_SECONDS=30
```

- [ ] **Step 4: Run the tests to verify they pass**

Run:

```bash
uv run pytest tests/system/test_recording_models.py tests/system/test_settings.py -q
```

Expected:

- PASS with Phase 4 settings defaults and `recording_segments` migration verified

- [ ] **Step 5: Commit**

```bash
git add apps/api/settings.py apps/api/db/models/recordings.py apps/api/db/models/devices.py apps/api/db/models/__init__.py apps/api/recordings/__init__.py apps/api/recordings/schemas.py alembic/versions/20260329_0005_phase4_recordings.py tests/system/test_recording_models.py tests/system/test_settings.py .env.system.example
git commit -m "feat: add phase4 recording segment schema"
```

### Task 2: Add the Recorder and Integrate It with Stream Sessions

**Files:**
- Create: `apps/api/recordings/service.py`
- Create: `apps/api/recordings/recorder.py`
- Modify: `apps/api/devices/runtime.py`
- Modify: `apps/api/devices/session_service.py`
- Create: `tests/system/test_recording_runtime.py`

- [ ] **Step 1: Write the failing runtime tests**

```python
# tests/system/test_recording_runtime.py
import json
from pathlib import Path
import time

import numpy as np
import pytest
from sqlalchemy import select

from apps.api.db.models.devices import Camera, EdgeNode
from apps.api.db.models.recordings import RecordingSegment
from apps.api.db.session import SessionLocal
from apps.api.devices import adapters as device_adapters
from apps.api.devices.session_service import start_stream_session, stop_stream_session


def test_file_session_writes_segment_rows_and_metadata(
    configured_db: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CITYMOT_RECORDINGS_ROOT", str(tmp_path / "recordings"))
    monkeypatch.setenv("CITYMOT_RECORDING_SEGMENT_DURATION_SECONDS", "1")

    class FiniteFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            for _ in range(4):
                time.sleep(0.55)
                yield np.zeros((8, 8, 3), dtype=np.uint8)

    monkeypatch.setattr(device_adapters, "LazyDataLoader", FiniteFrameLoader)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="record-node", name="Record Node", node_type="single_machine")
        camera = Camera(
            slug="record-cam-01",
            name="Record Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(tmp_path / "record-cam-01.mp4"),
        )
        Path(camera.source_uri).write_bytes(b"video")
        session.add_all([edge_node, camera])
        session.commit()

        stream_session = start_stream_session(session, camera.id)
        stop_stream_session(session, camera.id)

        segments = session.scalars(
            select(RecordingSegment).where(RecordingSegment.camera_id == camera.id).order_by(RecordingSegment.segment_index)
        ).all()

        assert len(segments) >= 2
        assert segments[0].status in {"finalized", "partial"}
        metadata_path = Path(segments[0].local_path) / "metadata.json"
        assert metadata_path.exists()
        assert json.loads(metadata_path.read_text(encoding="utf-8"))["camera_id"] == camera.id


def test_simulated_edge_session_writes_segments_under_recordings_root(
    configured_db: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    simulated_root = tmp_path / "demo"
    simulated_root.mkdir()
    source_file = simulated_root / "demo-01.mp4"
    source_file.write_bytes(b"video")
    monkeypatch.setenv("CITYMOT_SIMULATED_EDGE_ROOT", str(simulated_root))
    monkeypatch.setenv("CITYMOT_RECORDINGS_ROOT", str(tmp_path / "recordings"))

    class SimulatedEdgeLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            for _ in range(2):
                yield np.zeros((8, 8, 3), dtype=np.uint8)

    monkeypatch.setattr(device_adapters, "LazyDataLoader", SimulatedEdgeLoader)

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

        start_stream_session(session, camera.id)
        stop_stream_session(session, camera.id)

        segments = session.scalars(select(RecordingSegment).where(RecordingSegment.camera_id == camera.id)).all()
        assert segments
        assert all(str(tmp_path / "recordings") in segment.local_path for segment in segments)


def test_segment_write_failure_marks_segment_failed_and_runtime_degraded(
    configured_db: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CITYMOT_RECORDINGS_ROOT", str(tmp_path / "recordings"))

    class OneFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            yield np.zeros((8, 8, 3), dtype=np.uint8)

    monkeypatch.setattr(device_adapters, "LazyDataLoader", OneFrameLoader)
    monkeypatch.setattr("apps.api.recordings.recorder.cv2.imwrite", lambda *_args, **_kwargs: False)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="failure-node", name="Failure Node", node_type="single_machine")
        camera = Camera(
            slug="failure-cam-01",
            name="Failure Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(tmp_path / "failure-cam-01.mp4"),
        )
        Path(camera.source_uri).write_bytes(b"video")
        session.add_all([edge_node, camera])
        session.commit()

        start_stream_session(session, camera.id)

        failed_segment = session.scalars(
            select(RecordingSegment)
            .where(RecordingSegment.camera_id == camera.id)
            .order_by(RecordingSegment.id.desc())
        ).first()

        assert failed_segment is not None
        assert failed_segment.status == "failed"
        assert failed_segment.integrity_flag == "corrupt"
        assert failed_segment.last_error is not None


def test_rtsp_session_keeps_phase_four_noop_recording_contract(
    configured_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CITYMOT_RTSP_CONNECT_TIMEOUT_SECONDS", "1")

    class EndlessFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            while True:
                yield np.zeros((8, 8, 3), dtype=np.uint8)

    monkeypatch.setattr(device_adapters, "LazyDataLoader", EndlessFrameLoader)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="rtsp-phase4-node", name="RTSP Phase4 Node", node_type="remote_edge")
        camera = Camera(
            slug="rtsp-phase4-cam-01",
            name="RTSP Phase4 Camera 01",
            edge_node=edge_node,
            source_type="rtsp",
            source_uri="rtsp://camera.example/live/phase4",
        )
        session.add_all([edge_node, camera])
        session.commit()

        stream_session = start_stream_session(session, camera.id)
        stop_stream_session(session, camera.id)

        segments = session.scalars(select(RecordingSegment).where(RecordingSegment.camera_id == camera.id)).all()
        assert stream_session.status in {"running", "stopped", "degraded"}
        assert segments == []
```

- [ ] **Step 2: Run the tests to verify they fail**

Run:

```bash
uv run pytest tests/system/test_recording_runtime.py -q
```

Expected:

- FAIL with `ModuleNotFoundError: No module named 'apps.api.recordings.recorder'`
- or FAIL because no `RecordingSegment` rows or `metadata.json` files are produced yet

- [ ] **Step 3: Write the minimal implementation**

```python
# apps/api/recordings/service.py
from sqlalchemy.orm import sessionmaker

from apps.api.db.models.recordings import RecordingSegment
from apps.api.db.session import build_engine


def create_recording_segment(database_url: str, **kwargs) -> int:
    engine = build_engine(database_url)
    try:
        SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
        with SessionLocal() as session:
            segment = RecordingSegment(
                end_timestamp=kwargs["start_timestamp"],
                fps=0.0,
                frame_count=0,
                duration_seconds=0.0,
                status="writing",
                integrity_flag="ok",
                **kwargs,
            )
            session.add(segment)
            session.commit()
            session.refresh(segment)
            return segment.id
    finally:
        engine.dispose()


def finalize_recording_segment(database_url: str, segment_id: int, **kwargs) -> None:
    engine = build_engine(database_url)
    try:
        SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
        with SessionLocal() as session:
            segment = session.get(RecordingSegment, segment_id)
            if segment is None:
                return
            segment.end_timestamp = kwargs["end_timestamp"]
            segment.status = kwargs["status"]
            segment.integrity_flag = kwargs["integrity_flag"]
            segment.frame_count = kwargs["frame_count"]
            segment.duration_seconds = max((segment.end_timestamp - segment.start_timestamp).total_seconds(), 0.0)
            segment.fps = segment.frame_count / max(segment.duration_seconds, 1e-6)
            segment.last_error = kwargs.get("last_error")
            session.add(segment)
            session.commit()
    finally:
        engine.dispose()
```

```python
# apps/api/recordings/recorder.py
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import cv2

from apps.api.recordings import DEFAULT_RECORDING_CODEC, DEFAULT_RECORDING_CONTAINER
from apps.api.recordings.service import create_recording_segment, finalize_recording_segment


@dataclass(frozen=True)
class RecorderDescriptor:
    camera_id: int
    camera_slug: str
    stream_session_id: int
    source_type: str
    recordings_root: Path
    segment_duration_seconds: int
    retention_days: int
    database_url: str


class SegmentRecorder:
    def __init__(self, descriptor: RecorderDescriptor) -> None:
        self.descriptor = descriptor
        self._current_segment_id: int | None = None
        self._segment_index = 0
        self._segment_started_at: datetime | None = None
        self._segment_dir: Path | None = None
        self._frame_count = 0
        self._latest_finalized_at: datetime | None = None

    def has_frames(self) -> bool:
        return self._frame_count > 0

    def is_open(self) -> bool:
        return self._current_segment_id is not None

    @property
    def current_segment_id(self) -> int | None:
        return self._current_segment_id

    @property
    def latest_finalized_at(self) -> datetime | None:
        return self._latest_finalized_at

    def append_frame(self, frame, *, captured_at: datetime) -> None:
        if self.descriptor.source_type == "rtsp":
            return
        if self._current_segment_id is None or self._segment_started_at is None:
            self._open_segment(captured_at)
        assert self._segment_dir is not None
        frame_path = self._segment_dir / f"frame-{self._frame_count:06d}.jpg"
        if not cv2.imwrite(str(frame_path), frame):
            raise OSError(f"Failed to persist frame to {frame_path}")
        self._frame_count += 1
        if (captured_at - self._segment_started_at).total_seconds() >= self.descriptor.segment_duration_seconds:
            self.finalize(status="finalized", integrity_flag="ok", finished_at=captured_at)

    def finalize(
        self,
        *,
        status: str,
        integrity_flag: str,
        finished_at: datetime | None = None,
        last_error: str | None = None,
    ) -> None:
        if self._current_segment_id is None or self._segment_started_at is None or self._segment_dir is None:
            return
        completed_at = finished_at or datetime.now(UTC)
        metadata = {
            "camera_id": self.descriptor.camera_id,
            "stream_session_id": self.descriptor.stream_session_id,
            "segment_index": self._segment_index,
            "start_timestamp": self._segment_started_at.isoformat(),
            "end_timestamp": completed_at.isoformat(),
            "frame_count": self._frame_count,
            "fps": self._frame_count / max((completed_at - self._segment_started_at).total_seconds(), 1e-6),
            "status": status,
            "integrity_flag": integrity_flag,
        }
        (self._segment_dir / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        finalize_recording_segment(
            self.descriptor.database_url,
            self._current_segment_id,
            end_timestamp=completed_at,
            status=status,
            integrity_flag=integrity_flag,
            frame_count=self._frame_count,
            last_error=last_error,
        )
        self._current_segment_id = None
        self._segment_started_at = None
        self._segment_dir = None
        self._frame_count = 0
        self._latest_finalized_at = completed_at
        self._segment_index += 1

    def _open_segment(self, captured_at: datetime) -> None:
        hour_bucket = captured_at.strftime("%Y/%m/%d/%H")
        self._segment_dir = (
            self.descriptor.recordings_root
            / self.descriptor.camera_slug
            / hour_bucket
            / str(self.descriptor.stream_session_id)
            / f"segment-{self._segment_index:06d}"
        )
        self._segment_dir.mkdir(parents=True, exist_ok=True)
        self._segment_started_at = captured_at
        self._current_segment_id = create_recording_segment(
            self.descriptor.database_url,
            camera_id=self.descriptor.camera_id,
            stream_session_id=self.descriptor.stream_session_id,
            segment_index=self._segment_index,
            start_timestamp=captured_at,
            local_path=str(self._segment_dir),
            container=DEFAULT_RECORDING_CONTAINER,
            codec=DEFAULT_RECORDING_CODEC,
            retention_expires_at=captured_at + timedelta(days=self.descriptor.retention_days),
        )
```

```python
# apps/api/devices/runtime.py
from apps.api.recordings.recorder import RecorderDescriptor, SegmentRecorder


@dataclass(frozen=True)
class RecordingRuntimeSnapshot:
    camera_id: int
    writer_active: bool
    active_segment_id: int | None
    last_recorder_error: str | None
    latest_finalized_at: datetime | None


@dataclass(frozen=True)
class RuntimeSessionDescriptor:
    ...
    camera_slug: str
    recordings_root: str
    recording_segment_duration_seconds: int
    recording_retention_days: int


class _SessionWorker:
    def __init__(self, descriptor: RuntimeSessionDescriptor) -> None:
        ...
        self._recording_snapshot = RecordingRuntimeSnapshot(
            camera_id=descriptor.camera_id,
            writer_active=False,
            active_segment_id=None,
            last_recorder_error=None,
            latest_finalized_at=None,
        )
        self._recorder = SegmentRecorder(
            RecorderDescriptor(
                camera_id=descriptor.camera_id,
                camera_slug=descriptor.camera_slug,
                stream_session_id=descriptor.stream_session_id,
                source_type=descriptor.normalized_source.source_type,
                recordings_root=Path(descriptor.recordings_root),
                segment_duration_seconds=descriptor.recording_segment_duration_seconds,
                retention_days=descriptor.recording_retention_days,
                database_url=descriptor.database_url,
            )
        )

    def recording_snapshot(self) -> RecordingRuntimeSnapshot:
        return self._recording_snapshot

    def _set_recording_snapshot(self, *, last_recorder_error: str | None) -> None:
        self._recording_snapshot = RecordingRuntimeSnapshot(
            camera_id=self.descriptor.camera_id,
            writer_active=self._recorder.is_open(),
            active_segment_id=self._recorder.current_segment_id,
            last_recorder_error=last_recorder_error,
            latest_finalized_at=self._recorder.latest_finalized_at,
        )

    def _run(self) -> None:
        ...
                frame = next(active_stream)
                self._recorder.append_frame(frame, captured_at=datetime.now(UTC))
                self._set_recording_snapshot(last_recorder_error=None)
                self._persist_runtime_state(
                    status="running",
                    health_state="healthy",
                    last_error=None,
                    last_heartbeat_at=datetime.now(UTC),
                )
        ...
                except OSError as error:
                    active_stream = None
                    self._recorder.finalize(
                        status="failed",
                        integrity_flag="corrupt",
                        last_error=str(error),
                    )
                    self._set_recording_snapshot(last_recorder_error=str(error))
        ...
        finally:
            self._recorder.finalize(
                status="partial" if self._recorder.has_frames() else "failed",
                integrity_flag="truncated" if self._recorder.has_frames() else "missing_file",
                last_error=self._last_error,
            )
            self._set_recording_snapshot(last_recorder_error=self._last_error)


class IngestionRuntimeManager:
    ...
    def get_recording_snapshot(self, camera_id: int) -> RecordingRuntimeSnapshot | None:
        with self._lock:
            worker = self._workers.get(camera_id)
            return None if worker is None else worker.recording_snapshot()
```

```python
# apps/api/devices/session_service.py
runtime_manager.start_session(
    RuntimeSessionDescriptor(
        camera_id=camera.id,
        camera_slug=camera.slug,
        stream_session_id=stream_session.id,
        normalized_source=normalized_source,
        adapter=source_adapter,
        reconnect_backoff_seconds=stream_session.reconnect_backoff_seconds,
        health_poll_interval_seconds=get_settings().stream_health_poll_interval_seconds,
        recordings_root=str(get_settings().recordings_root),
        recording_segment_duration_seconds=get_settings().recording_segment_duration_seconds,
        recording_retention_days=get_settings().recording_retention_days,
        database_url=_database_url_for_session(db),
    )
)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run:

```bash
uv run pytest tests/system/test_recording_runtime.py tests/system/test_stream_sessions.py -q
```

Expected:

- PASS with persisted `file` / `simulated_edge` segments and no persisted RTSP segments
- PASS with failed frame writes recorded as `failed` / `corrupt` and surfaced as degraded recording state

- [ ] **Step 5: Commit**

```bash
git add apps/api/recordings/service.py apps/api/recordings/recorder.py apps/api/devices/runtime.py apps/api/devices/session_service.py tests/system/test_recording_runtime.py
git commit -m "feat: add phase4 recorder runtime"
```

### Task 3: Add Recording Status and Time-Range Query APIs

**Files:**
- Modify: `apps/api/recordings/schemas.py`
- Modify: `apps/api/recordings/service.py`
- Create: `apps/api/routes/recordings.py`
- Modify: `apps/api/main.py`
- Modify: `apps/api/routes/system.py`
- Create: `tests/system/test_recordings_api.py`
- Modify: `tests/system/test_api_health.py`

- [ ] **Step 1: Write the failing API tests**

```python
# tests/system/test_recordings_api.py
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from apps.api.main import create_app
from apps.api.db.models.devices import Camera, StreamSession
from apps.api.db.models.recordings import RecordingSegment
from apps.api.db.session import SessionLocal
from tests.system.test_auth_api import bearer_headers, build_client_with_seeded_canonical_roles


def test_recordings_query_returns_segments_and_explicit_gaps(monkeypatch, tmp_path) -> None:
    client = build_client_with_seeded_canonical_roles(monkeypatch, tmp_path)
    login_response = client.post("/api/v1/auth/login", json={"email": "admin@citymot.io", "password": "super-secret-pass"})
    headers = bearer_headers(str(login_response.json()["access_token"]))

    with SessionLocal() as session:
        camera = Camera(slug="query-cam-01", name="Query Camera 01", source_type="file", source_uri=str(tmp_path / "q.mp4"))
        session.add(camera)
        session.flush()
        camera_id = camera.id
        stream_session = StreamSession(
            camera_id=camera.id,
            status="stopped",
            health_state="stopped",
            reconnect_backoff_seconds=5,
            normalized_source={"source_type": "file", "resolved_uri": str(tmp_path / "q.mp4")},
        )
        session.add(stream_session)
        session.flush()
        base = datetime(2026, 3, 29, 8, 0, tzinfo=UTC)
        session.add_all(
            [
                RecordingSegment(
                    camera_id=camera.id,
                    stream_session_id=stream_session.id,
                    segment_index=0,
                    start_timestamp=base,
                    end_timestamp=base + timedelta(seconds=10),
                    local_path=str(tmp_path / "segment-0"),
                    container="jpeg_sequence",
                    codec="jpeg",
                    fps=4.0,
                    frame_count=40,
                    duration_seconds=10.0,
                    status="finalized",
                    integrity_flag="ok",
                ),
                RecordingSegment(
                    camera_id=camera.id,
                    stream_session_id=stream_session.id,
                    segment_index=1,
                    start_timestamp=base + timedelta(seconds=20),
                    end_timestamp=base + timedelta(seconds=30),
                    local_path=str(tmp_path / "segment-1"),
                    container="jpeg_sequence",
                    codec="jpeg",
                    fps=4.0,
                    frame_count=40,
                    duration_seconds=10.0,
                    status="failed",
                    integrity_flag="missing_file",
                ),
            ]
        )
        session.commit()

    response = client.get(
        "/api/v1/recordings/segments",
        headers=headers,
        params={
            "camera_id": camera_id,
            "start": "2026-03-29T08:00:00Z",
            "end": "2026-03-29T08:00:35Z",
        },
    )

    assert response.status_code == 200
    assert len(response.json()["segments"]) == 2
    assert response.json()["status"]["health_state"] == "degraded"
    assert response.json()["status"]["latest_segment_status"] == "failed"
    assert response.json()["gaps"] == [
        {
            "start_timestamp": "2026-03-29T08:00:10+00:00",
            "end_timestamp": "2026-03-29T08:00:20+00:00",
            "reason": "missing_coverage",
        },
        {
            "start_timestamp": "2026-03-29T08:00:20+00:00",
            "end_timestamp": "2026-03-29T08:00:30+00:00",
            "reason": "degraded_segment",
        },
        {
            "start_timestamp": "2026-03-29T08:00:30+00:00",
            "end_timestamp": "2026-03-29T08:00:35+00:00",
            "reason": "missing_coverage",
        }
    ]


def test_recordings_query_hides_expired_segments_unless_requested(monkeypatch, tmp_path) -> None:
    client = build_client_with_seeded_canonical_roles(monkeypatch, tmp_path)
    login_response = client.post("/api/v1/auth/login", json={"email": "admin@citymot.io", "password": "super-secret-pass"})
    headers = bearer_headers(str(login_response.json()["access_token"]))

    with SessionLocal() as session:
        camera = Camera(slug="expiry-cam-01", name="Expiry Camera 01", source_type="file", source_uri=str(tmp_path / "expiry.mp4"))
        session.add(camera)
        session.flush()
        stream_session = StreamSession(
            camera_id=camera.id,
            status="stopped",
            health_state="stopped",
            reconnect_backoff_seconds=5,
            normalized_source={"source_type": "file", "resolved_uri": str(tmp_path / "expiry.mp4")},
        )
        session.add(stream_session)
        session.flush()
        session.add(
            RecordingSegment(
                camera_id=camera.id,
                stream_session_id=stream_session.id,
                segment_index=0,
                start_timestamp=datetime(2026, 3, 28, 8, 0, tzinfo=UTC),
                end_timestamp=datetime(2026, 3, 28, 8, 0, 10, tzinfo=UTC),
                local_path=str(tmp_path / "expired-segment"),
                container="jpeg_sequence",
                codec="jpeg",
                fps=4.0,
                frame_count=40,
                duration_seconds=10.0,
                status="expired",
                integrity_flag="ok",
                retention_expires_at=datetime(2026, 3, 29, 8, 0, tzinfo=UTC),
            )
        )
        session.commit()

    hidden = client.get(
        "/api/v1/recordings/segments",
        headers=headers,
        params={
            "camera_id": camera.id,
            "start": "2026-03-28T08:00:00Z",
            "end": "2026-03-28T08:00:15Z",
        },
    )
    shown = client.get(
        "/api/v1/recordings/segments",
        headers=headers,
        params={
            "camera_id": camera.id,
            "start": "2026-03-28T08:00:00Z",
            "end": "2026-03-28T08:00:15Z",
            "include_expired": "true",
        },
    )

    assert hidden.status_code == 200
    assert hidden.json()["segments"] == []
    assert shown.status_code == 200
    assert len(shown.json()["segments"]) == 1


def test_meta_endpoint_reports_phase_four() -> None:
    client = TestClient(create_app())
    response = client.get("/api/v1/meta")
    assert response.json()["phase"] == "phase-4-recording-index"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run:

```bash
uv run pytest tests/system/test_recordings_api.py tests/system/test_api_health.py -q
```

Expected:

- FAIL with `404 Not Found` for `/api/v1/recordings/segments`
- or FAIL because `/api/v1/meta` still reports `phase-3-device-ingestion`

- [ ] **Step 3: Write the minimal implementation**

```python
# apps/api/recordings/schemas.py
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class RecordingGapRead(BaseModel):
    start_timestamp: datetime
    end_timestamp: datetime
    reason: str


class RecordingSegmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    camera_id: int
    stream_session_id: int
    segment_index: int
    start_timestamp: datetime
    end_timestamp: datetime
    local_path: str
    container: str
    codec: str
    fps: float
    frame_count: int
    duration_seconds: float
    status: str
    integrity_flag: str
    last_error: str | None = None
    retention_expires_at: datetime | None = None


class CameraRecordingStatusRead(BaseModel):
    camera_id: int
    health_state: str
    writer_active: bool = False
    active_segment_id: int | None = None
    latest_segment_id: int | None = None
    latest_segment_status: str | None = None
    latest_integrity_flag: str | None = None
    latest_error: str | None = None
    last_finalized_at: datetime | None = None
    retention_days: int
    next_expiry_at: datetime | None = None


class RecordingQueryResponse(BaseModel):
    camera_id: int
    segments: list[RecordingSegmentRead]
    gaps: list[RecordingGapRead]
    status: CameraRecordingStatusRead
```

```python
# apps/api/recordings/service.py
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from apps.api.db.models.recordings import RecordingSegment
from apps.api.db.session import build_engine
from apps.api.devices.runtime import get_ingestion_runtime_manager
from apps.api.settings import get_settings


def create_recording_segment(database_url: str, **kwargs) -> int:
    engine = build_engine(database_url)
    try:
        SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
        with SessionLocal() as session:
            segment = RecordingSegment(
                end_timestamp=kwargs["start_timestamp"],
                fps=0.0,
                frame_count=0,
                duration_seconds=0.0,
                status="writing",
                integrity_flag="ok",
                **kwargs,
            )
            session.add(segment)
            session.commit()
            session.refresh(segment)
            return segment.id
    finally:
        engine.dispose()


def finalize_recording_segment(database_url: str, segment_id: int, **kwargs) -> None:
    engine = build_engine(database_url)
    try:
        SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
        with SessionLocal() as session:
            segment = session.get(RecordingSegment, segment_id)
            if segment is None:
                return
            segment.end_timestamp = kwargs["end_timestamp"]
            segment.status = kwargs["status"]
            segment.integrity_flag = kwargs["integrity_flag"]
            segment.frame_count = kwargs["frame_count"]
            segment.duration_seconds = max((segment.end_timestamp - segment.start_timestamp).total_seconds(), 0.0)
            segment.fps = segment.frame_count / max(segment.duration_seconds, 1e-6)
            segment.last_error = kwargs.get("last_error")
            session.add(segment)
            session.commit()
    finally:
        engine.dispose()


def list_recording_segments(
    db: Session, *, camera_id: int, start: datetime, end: datetime, include_expired: bool = False
) -> list[RecordingSegment]:
    statement = (
        select(RecordingSegment)
        .where(
            RecordingSegment.camera_id == camera_id,
            RecordingSegment.start_timestamp < end,
            RecordingSegment.end_timestamp > start,
        )
        .order_by(RecordingSegment.start_timestamp.asc(), RecordingSegment.segment_index.asc())
    )
    if not include_expired:
        statement = statement.where(RecordingSegment.status != "expired")
    return list(db.scalars(statement).all())


def build_recording_gaps(*, start: datetime, end: datetime, segments: list[RecordingSegment]) -> list[dict[str, datetime | str]]:
    cursor = start
    gaps: list[dict[str, datetime | str]] = []
    for segment in segments:
        if segment.start_timestamp > cursor:
            gaps.append(
                {
                    "start_timestamp": cursor,
                    "end_timestamp": segment.start_timestamp,
                    "reason": "missing_coverage",
                }
            )
        if segment.status in {"partial", "failed"} or segment.integrity_flag != "ok":
            gaps.append(
                {
                    "start_timestamp": max(segment.start_timestamp, start),
                    "end_timestamp": min(segment.end_timestamp, end),
                    "reason": "degraded_segment",
                }
            )
        cursor = max(cursor, segment.end_timestamp)
    if cursor < end:
        gaps.append({"start_timestamp": cursor, "end_timestamp": end, "reason": "missing_coverage"})
    return gaps


def get_camera_recording_status(db: Session, camera_id: int) -> dict[str, object]:
    runtime_snapshot = get_ingestion_runtime_manager().get_recording_snapshot(camera_id)
    latest_segment = db.scalars(
        select(RecordingSegment)
        .where(RecordingSegment.camera_id == camera_id)
        .order_by(RecordingSegment.end_timestamp.desc(), RecordingSegment.id.desc())
    ).first()
    if latest_segment is None:
        return {
            "camera_id": camera_id,
            "health_state": "recording" if runtime_snapshot and runtime_snapshot.writer_active else "idle",
            "writer_active": False if runtime_snapshot is None else runtime_snapshot.writer_active,
            "active_segment_id": None if runtime_snapshot is None else runtime_snapshot.active_segment_id,
            "latest_error": None if runtime_snapshot is None else runtime_snapshot.last_recorder_error,
            "last_finalized_at": None if runtime_snapshot is None else runtime_snapshot.latest_finalized_at,
            "retention_days": get_settings().recording_retention_days,
            "next_expiry_at": None,
        }

    stale_cutoff = datetime.now(UTC).timestamp() - get_settings().recording_health_stale_seconds
    latest_finalize_at = (
        runtime_snapshot.latest_finalized_at
        if runtime_snapshot is not None and runtime_snapshot.latest_finalized_at is not None
        else latest_segment.end_timestamp
    )
    latest_end = latest_finalize_at.timestamp()
    health_state = "recording"
    latest_error = latest_segment.last_error
    if runtime_snapshot is not None and runtime_snapshot.last_recorder_error is not None:
        latest_error = runtime_snapshot.last_recorder_error
    if latest_segment.status in {"failed", "partial"} or latest_segment.integrity_flag != "ok" or latest_error:
        health_state = "degraded"
    elif runtime_snapshot is not None and runtime_snapshot.writer_active:
        health_state = "recording"
    elif latest_end < stale_cutoff:
        health_state = "stale"
    next_expiry_segment = db.scalars(
        select(RecordingSegment)
        .where(
            RecordingSegment.camera_id == camera_id,
            RecordingSegment.retention_expires_at.is_not(None),
            RecordingSegment.status != "expired",
        )
        .order_by(RecordingSegment.retention_expires_at.asc(), RecordingSegment.id.asc())
    ).first()

    return {
        "camera_id": camera_id,
        "health_state": health_state,
        "writer_active": False if runtime_snapshot is None else runtime_snapshot.writer_active,
        "active_segment_id": None if runtime_snapshot is None else runtime_snapshot.active_segment_id,
        "latest_segment_id": latest_segment.id,
        "latest_segment_status": latest_segment.status,
        "latest_integrity_flag": latest_segment.integrity_flag,
        "latest_error": latest_error,
        "last_finalized_at": latest_finalize_at,
        "retention_days": get_settings().recording_retention_days,
        "next_expiry_at": None if next_expiry_segment is None else next_expiry_segment.retention_expires_at,
    }
```

```python
# apps/api/routes/recordings.py
from datetime import datetime

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from apps.api.auth.dependencies import get_db, require_permission
from apps.api.recordings.schemas import CameraRecordingStatusRead, RecordingGapRead, RecordingQueryResponse, RecordingSegmentRead
from apps.api.recordings.service import build_recording_gaps, get_camera_recording_status, list_recording_segments

router = APIRouter(prefix="/recordings", tags=["recordings"])


@router.get("/statuses", response_model=list[CameraRecordingStatusRead])
def get_recording_statuses(
    camera_ids: list[int],
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:view")),
) -> list[CameraRecordingStatusRead]:
    return [CameraRecordingStatusRead(**get_camera_recording_status(db, camera_id)) for camera_id in camera_ids]


@router.get("/cameras/{camera_id}/status", response_model=CameraRecordingStatusRead)
def get_recording_status(
    camera_id: int,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:view")),
) -> CameraRecordingStatusRead:
    return CameraRecordingStatusRead(**get_camera_recording_status(db, camera_id))


@router.get("/segments", response_model=RecordingQueryResponse)
def get_recording_segments(
    camera_id: int,
    start: datetime,
    end: datetime,
    include_expired: bool = False,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:view")),
) -> RecordingQueryResponse:
    segments = list_recording_segments(db, camera_id=camera_id, start=start, end=end, include_expired=include_expired)
    return RecordingQueryResponse(
        camera_id=camera_id,
        segments=[RecordingSegmentRead.model_validate(segment) for segment in segments],
        gaps=[RecordingGapRead(**gap) for gap in build_recording_gaps(start=start, end=end, segments=segments)],
        status=CameraRecordingStatusRead(**get_camera_recording_status(db, camera_id)),
    )
```

```python
# apps/api/main.py
from apps.api.routes.recordings import router as recordings_router
...
app.include_router(recordings_router, prefix=settings.api_prefix)
```

```python
# apps/api/routes/system.py
response: dict[str, object] = {
    ...
    "phase": "phase-4-recording-index",
    ...
}
```

- [ ] **Step 4: Run the tests to verify they pass**

Run:

```bash
uv run pytest tests/system/test_recordings_api.py tests/system/test_api_health.py -q
```

Expected:

- PASS with gap-aware `/api/v1/recordings` responses and Phase 4 meta contract
- PASS with `partial` / `failed` segments emitted as `degraded_segment` gaps and expired rows hidden unless `include_expired=true`

- [ ] **Step 5: Commit**

```bash
git add apps/api/recordings/schemas.py apps/api/recordings/service.py apps/api/routes/recordings.py apps/api/main.py apps/api/routes/system.py tests/system/test_recordings_api.py tests/system/test_api_health.py
git commit -m "feat: add recording index APIs"
```

### Task 4: Surface Recording Health and Segment Queries in `/devices`

**Files:**
- Create: `apps/web/src/recordings/types.ts`
- Create: `apps/web/src/recordings/recordingApi.ts`
- Modify: `apps/web/src/pages/DevicesPage.tsx`
- Modify: `apps/web/src/pages/DevicesPage.test.tsx`

- [ ] **Step 1: Write the failing frontend tests**

```tsx
// apps/web/src/pages/DevicesPage.test.tsx
test("renders per-camera recording health and recent segments for the selected camera", async () => {
  createDevicesFetchMock({
    recordingStatuses: [
      {
        camera_id: 7,
        health_state: "recording",
        writer_active: true,
        latest_segment_id: 201,
        latest_segment_status: "finalized",
        latest_integrity_flag: "ok",
        latest_error: null,
        last_finalized_at: "2026-03-29T08:15:05Z",
        retention_days: 7,
        next_expiry_at: "2026-04-05T08:15:00Z",
      },
    ],
    recordingQuery: {
      camera_id: 7,
      segments: [
        {
          id: 201,
          camera_id: 7,
          stream_session_id: 21,
          segment_index: 0,
          start_timestamp: "2026-03-29T08:15:00Z",
          end_timestamp: "2026-03-29T08:15:10Z",
          local_path: "/tmp/segment-201",
          container: "jpeg_sequence",
          codec: "jpeg",
          fps: 4,
          frame_count: 40,
          duration_seconds: 10,
          status: "finalized",
          integrity_flag: "ok",
          last_error: null,
          retention_expires_at: "2026-04-05T08:15:00Z",
        },
      ],
      gaps: [],
      status: {
        camera_id: 7,
        health_state: "recording",
        writer_active: true,
        latest_segment_id: 201,
        latest_segment_status: "finalized",
        latest_integrity_flag: "ok",
        latest_error: null,
        last_finalized_at: "2026-03-29T08:15:10Z",
        retention_days: 7,
        next_expiry_at: "2026-04-05T08:15:00Z",
      },
    },
  })

  renderAppAtDevices(createSession())

  await screen.findByText("Recording health")
  expect(screen.getByText("recording")).toBeInTheDocument()
  expect(screen.getByText("Retention: 7 days")).toBeInTheDocument()
  expect(screen.getByText("/tmp/segment-201")).toBeInTheDocument()
})


test("renders explicit gap markers after a time-range query", async () => {
  createDevicesFetchMock({
    recordingStatuses: [
      {
        camera_id: 7,
        health_state: "degraded",
        writer_active: false,
        latest_segment_id: 202,
        latest_segment_status: "failed",
        latest_integrity_flag: "missing_file",
        latest_error: "segment write failed",
        last_finalized_at: "2026-03-29T08:20:00Z",
        retention_days: 7,
        next_expiry_at: "2026-04-05T08:15:00Z",
      },
    ],
    recordingQuery: {
      camera_id: 7,
      segments: [],
      gaps: [
        {
          start_timestamp: "2026-03-29T08:15:00Z",
          end_timestamp: "2026-03-29T08:16:00Z",
          reason: "missing_coverage",
        },
        {
          start_timestamp: "2026-03-29T08:16:00Z",
          end_timestamp: "2026-03-29T08:16:20Z",
          reason: "degraded_segment",
        },
      ],
      status: {
        camera_id: 7,
        health_state: "degraded",
        writer_active: false,
        latest_segment_id: 202,
        latest_segment_status: "failed",
        latest_integrity_flag: "missing_file",
        latest_error: "segment write failed",
        last_finalized_at: "2026-03-29T08:20:00Z",
        retention_days: 7,
        next_expiry_at: "2026-04-05T08:15:00Z",
      },
    },
  })

  renderAppAtDevices(createSession())

  await screen.findByLabelText("Recording query start")
  fireEvent.change(screen.getByLabelText("Recording query start"), {
    target: { value: "2026-03-29T08:15:00Z" },
  })
  fireEvent.change(screen.getByLabelText("Recording query end"), {
    target: { value: "2026-03-29T08:16:00Z" },
  })
  fireEvent.click(screen.getByRole("button", { name: "Run recording query" }))

  await screen.findByText("missing_coverage")
  expect(screen.getByText("degraded_segment")).toBeInTheDocument()
  expect(screen.getByText("segment write failed")).toBeInTheDocument()
})
```

- [ ] **Step 2: Run the frontend tests to verify they fail**

Run:

```bash
npm --prefix apps/web test -- --run src/pages/DevicesPage.test.tsx
```

Expected:

- FAIL because `DevicesPage` does not fetch or render recording statuses / query results yet

- [ ] **Step 3: Write the minimal implementation**

```ts
// apps/web/src/recordings/types.ts
export type RecordingSegmentStatus = "writing" | "finalized" | "partial" | "failed" | "expired";
export type RecordingIntegrityFlag = "ok" | "truncated" | "missing_file" | "corrupt";
export type RecordingHealthState = "idle" | "recording" | "degraded" | "stale";

export type CameraRecordingStatus = {
  camera_id: number;
  health_state: RecordingHealthState;
  writer_active: boolean;
  latest_segment_id: number | null;
  latest_segment_status: RecordingSegmentStatus | null;
  latest_integrity_flag: RecordingIntegrityFlag | null;
  latest_error: string | null;
  last_finalized_at: string | null;
  retention_days: number;
  next_expiry_at: string | null;
};

export type RecordingGap = {
  start_timestamp: string;
  end_timestamp: string;
  reason: string;
};

export type RecordingSegment = {
  id: number;
  camera_id: number;
  stream_session_id: number;
  segment_index: number;
  start_timestamp: string;
  end_timestamp: string;
  local_path: string;
  container: string;
  codec: string;
  fps: number;
  frame_count: number;
  duration_seconds: number;
  status: RecordingSegmentStatus;
  integrity_flag: RecordingIntegrityFlag;
  last_error: string | null;
  retention_expires_at: string | null;
};
```

```ts
// apps/web/src/recordings/recordingApi.ts
import { apiRequest } from "../lib/api";
import type { CameraRecordingStatus, RecordingSegment } from "./types";

type RecordingQueryResult = {
  camera_id: number;
  segments: RecordingSegment[];
  gaps: { start_timestamp: string; end_timestamp: string; reason: string }[];
  status: CameraRecordingStatus;
};

export function listRecordingStatuses(cameraIds: number[], accessToken: string) {
  const params = new URLSearchParams();
  cameraIds.forEach((cameraId) => params.append("camera_ids", String(cameraId)));
  return apiRequest<CameraRecordingStatus[]>(`/recordings/statuses?${params.toString()}`, { accessToken });
}

export function queryRecordingSegments(
  cameraId: number,
  start: string,
  end: string,
  accessToken: string,
) {
  const params = new URLSearchParams({ camera_id: String(cameraId), start, end });
  return apiRequest<RecordingQueryResult>(`/recordings/segments?${params.toString()}`, { accessToken });
}
```

```tsx
// apps/web/src/pages/DevicesPage.tsx
import { listRecordingStatuses, queryRecordingSegments } from "../recordings/recordingApi";
import type { CameraRecordingStatus, RecordingSegment } from "../recordings/types";

const [recordingStatuses, setRecordingStatuses] = useState<CameraRecordingStatus[]>([]);
const [selectedRecordingCameraId, setSelectedRecordingCameraId] = useState<number | null>(null);
const [recordingQueryStart, setRecordingQueryStart] = useState("");
const [recordingQueryEnd, setRecordingQueryEnd] = useState("");
const [recordingSegments, setRecordingSegments] = useState<RecordingSegment[]>([]);
const [recordingGaps, setRecordingGaps] = useState<{ start_timestamp: string; end_timestamp: string; reason: string }[]>([]);

async function loadSnapshot() {
  ...
  const nextRecordingStatuses = nextCameras.length
    ? await listRecordingStatuses(nextCameras.map((camera) => camera.id), accessToken)
    : [];
  setRecordingStatuses(nextRecordingStatuses);
  setSelectedRecordingCameraId((current) => current ?? nextCameras[0]?.id ?? null);
}

async function handleRecordingQuery() {
  if (selectedRecordingCameraId === null || !recordingQueryStart || !recordingQueryEnd) {
    return;
  }
  const result = await queryRecordingSegments(
    selectedRecordingCameraId,
    recordingQueryStart,
    recordingQueryEnd,
    accessToken,
  );
  setRecordingSegments(result.segments);
  setRecordingGaps(result.gaps);
}

<section className="devices-panel">
  <h2>Recording health</h2>
  <ul>
    {cameras.map((camera) => {
      const recordingStatus = recordingStatuses.find((status) => status.camera_id === camera.id);
      return (
        <li key={`recording-${camera.id}`}>
          <button type="button" onClick={() => setSelectedRecordingCameraId(camera.id)}>
            {camera.name}
          </button>
          <p>{recordingStatus?.health_state ?? "idle"}</p>
          <p>{`Retention: ${recordingStatus?.retention_days ?? 0} days`}</p>
          <p>{recordingStatus?.next_expiry_at ? `Next expiry: ${recordingStatus.next_expiry_at}` : "Next expiry: none"}</p>
        </li>
      );
    })}
  </ul>
  <label>
    <span>Recording query start</span>
    <input value={recordingQueryStart} onChange={(event) => setRecordingQueryStart(event.target.value)} />
  </label>
  <label>
    <span>Recording query end</span>
    <input value={recordingQueryEnd} onChange={(event) => setRecordingQueryEnd(event.target.value)} />
  </label>
  <button type="button" onClick={() => void handleRecordingQuery()}>
    Run recording query
  </button>
</section>
```

- [ ] **Step 4: Run the frontend tests to verify they pass**

Run:

```bash
npm --prefix apps/web test -- --run src/pages/DevicesPage.test.tsx src/App.test.tsx
```

Expected:

- PASS with recording health, selected-camera segment results, and gap markers rendered on `/devices`
- PASS with retention summary rendered beside per-camera recording health

- [ ] **Step 5: Commit**

```bash
git add apps/web/src/recordings/types.ts apps/web/src/recordings/recordingApi.ts apps/web/src/pages/DevicesPage.tsx apps/web/src/pages/DevicesPage.test.tsx
git commit -m "feat: surface recording index in devices ui"
```

### Task 5: Update Docs and Run the Phase 4 Regression Sweep

**Files:**
- Modify: `README.md`
- Modify: `tests/system/test_runtime_files.py`

- [ ] **Step 1: Write the failing documentation regression test**

```python
# tests/system/test_runtime_files.py
def test_readme_documents_phase_four_recording_workflow() -> None:
    readme = Path("README.md").read_text(encoding="utf-8")

    assert "## Phase 4 Recording Workflow" in readme
    assert "Recording health and recent segments now surface inside `/devices`." in readme
    assert "Use the inline time-range query to inspect indexed segments and explicit gaps." in readme
    assert "RTSP remains contract-only for persisted recording segments in Phase 4." in readme


def test_env_template_declares_phase_four_recording_defaults() -> None:
    lines = set(Path(".env.system.example").read_text(encoding="utf-8").splitlines())

    assert {
        "CITYMOT_RECORDING_SEGMENT_DURATION_SECONDS=15",
        "CITYMOT_RECORDING_RETENTION_DAYS=7",
        "CITYMOT_RECORDING_HEALTH_STALE_SECONDS=30",
    } <= lines
```

- [ ] **Step 2: Run the tests to verify they fail**

Run:

```bash
uv run pytest tests/system/test_runtime_files.py -q
```

Expected:

- FAIL because README does not describe the Phase 4 recording workflow yet

- [ ] **Step 3: Write the minimal documentation updates**

```md
## Phase 4 Recording Workflow

1. Start a `file` or `simulated_edge` camera session from `/devices`.
2. Wait for recording health to become `recording` and inspect the latest finalized or partial segment.
3. Use the inline time-range query to inspect indexed segments and explicit gaps.
4. Treat `failed` or `partial` segments as degraded recording coverage rather than continuous history.
5. RTSP remains contract-only for persisted recording segments in Phase 4.

Recording health and recent segments now surface inside `/devices`.
Use the inline time-range query to inspect indexed segments and explicit gaps.
```

- [ ] **Step 4: Run the regression sweep**

Run:

```bash
uv run pytest tests/system/test_recording_models.py tests/system/test_recording_runtime.py tests/system/test_recordings_api.py tests/system/test_api_health.py tests/system/test_runtime_files.py tests/system/test_settings.py tests/system/test_stream_sessions.py tests/system/test_devices_api.py
npm --prefix apps/web test -- --run src/pages/DevicesPage.test.tsx src/App.test.tsx
```

Expected:

- PASS for the Phase 4 backend and web regression suite

- [ ] **Step 5: Commit**

```bash
git add README.md tests/system/test_runtime_files.py
git commit -m "docs: document phase4 recording workflow"
```
