# Phase 5 Edge Simulator and Structured Result Ingestion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the Phase 5 structured-result pipeline so the cumulative Phase 1-4 system can replay a user-provided 16-channel dataset as realtime edge output, ingest detections/tracks/track-points centrally, and expose a protected verification surface that Phase 6 and Phase 7 can extend directly.

**Architecture:** Keep Phase 3/4 `StreamSession` and recorder runtime as the lifecycle anchor, add a focused `results` domain with a manifest contract, persistence models, ingest/query services, and a replay coordinator that gives every active channel the same dataset clock. Implement dataset onboarding as configuration through one active manifest path plus camera slug mapping, and keep the UI intentionally thin by turning `/realtime` into a Phase 5 verification surface rather than a full dashboard.

**Tech Stack:** Python 3.10-3.12, FastAPI, SQLAlchemy, Alembic, React, TypeScript, Vite, pytest, Vitest

---

## Scope Contract

**Source spec:** `docs/superpowers/specs/2026-03-27-city-mot-system-design.md` and approved design `docs/superpowers/specs/2026-03-30-phase-5-edge-simulator-result-ingestion-design.md`

**Target slice:** `Phase 5: Edge Simulator and Structured Result Ingestion`

**Locked requirements:**

- `make the user-provided 16-camera replay behave like real edge-node output`
- `define result upload protocol`
- `implement the 16-channel replay node for the user-provided video set`
- `ingest detections, tracks, and events centrally`
- `align timestamps with recording timeline`
- `support idempotent writes`
- `16 simulated edge channels feed the center platform in realtime`
- `Phase 5 uses pre-generated structured result files as the primary data source for replay.`
- `events must be present in the replay and ingest protocol as an optional field, but Phase 5 does not require real event generation or event persistence logic beyond empty-or-pass-through support.`
- `The 16 channels share one logical global start time for alignment purposes.`

**Locked non-goals:**

- `reading result files directly inside the frontend`
- `the full Phase 6 multi-camera realtime dashboard`
- `the full Phase 7 playback and synchronized replay UI`
- `Phase 8 re-analysis jobs or selectable result-version switching`
- `Phase 9 rule-driven event generation or statistics pages`
- `a platform-managed offline tracking generation pipeline`
- `direct frontend reads from local result files`

## Scope Decisions / Deviations

These are explicit implementation choices within the approved scope, not silent scope cuts:

- Phase 5 will onboard the active replay dataset as configuration through `CITYMOT_RESULT_MANIFEST_PATH` plus existing `Camera.slug` mapping, rather than introducing a persistent dataset administration table.
- Phase 5 will reuse existing RBAC permission slugs:
  - `devices:manage` for ingest writes
  - `realtime:view` for result-query and verification surfaces
- The manifest keeps `dataset_start_at` as logical dataset metadata, while the replay coordinator assigns a shared runtime anchor when the active dataset starts replaying so persisted result timestamps align with live Phase 4 recording segments.

## File Structure Map

### Backend result domain

- Modify: `apps/api/settings.py`
  - add Phase 5 manifest and replay settings
- Create: `apps/api/db/models/results.py`
  - define `ResultIngestBatch`, `FrameResult`, `TrackObservation`, and `TrackPoint`
- Modify: `apps/api/db/models/__init__.py`
  - export the new result models
- Create: `apps/api/results/__init__.py`
  - centralize Phase 5 enums and defaults
- Create: `apps/api/results/package.py`
  - validate and load the active replay manifest
- Create: `apps/api/results/schemas.py`
  - ingest, status, and overlay Pydantic models
- Create: `apps/api/results/service.py`
  - batch ingest, idempotency, alignment checks, and query helpers
- Create: `apps/api/results/runtime.py`
  - shared dataset coordinator, replay worker, and result runtime snapshot
- Create: `apps/api/routes/results.py`
  - ingest and query API surface
- Modify: `apps/api/devices/runtime.py`
  - attach result replay to existing stream sessions
- Modify: `apps/api/devices/session_service.py`
  - pass Phase 5 replay settings into the runtime descriptor
- Modify: `apps/api/main.py`
  - register the results router
- Modify: `apps/api/routes/system.py`
  - update system phase metadata to Phase 5
- Create: `alembic/versions/20260330_0006_phase5_results.py`
  - create result tables and indexes

### Backend tests

- Create: `tests/system/test_result_models.py`
  - settings, manifest, model-registration, and migration coverage
- Create: `tests/system/test_results_service.py`
  - ingest, duplicate handling, alignment warnings, and overlay query coverage
- Create: `tests/system/test_results_api.py`
  - protected ingest/query route coverage
- Create: `tests/system/test_result_replay_runtime.py`
  - simulated-edge replay integration and runtime snapshot coverage
- Modify: `tests/system/test_api_health.py`
  - assert the Phase 5 meta label
- Modify: `tests/system/test_settings.py`
  - assert new Phase 5 defaults
- Modify: `tests/system/test_runtime_files.py`
  - assert Phase 5 env and README updates

### Frontend realtime verification surface

- Create: `apps/web/src/realtime/types.ts`
  - result-status and overlay types
- Create: `apps/web/src/realtime/realtimeApi.ts`
  - fetch helpers for `/api/v1/results`
- Create: `apps/web/src/pages/RealtimePage.tsx`
  - Phase 5 structured-ingest verification surface
- Create: `apps/web/src/pages/RealtimePage.test.tsx`
  - verification-page tests
- Modify: `apps/web/src/routes.tsx`
  - render `RealtimePage` for the realtime section
- Modify: `apps/web/src/layout/AppShell.tsx`
  - update realtime section copy to describe the Phase 5 verification role
- Modify: `apps/web/src/App.test.tsx`
  - update route-shell tests that now land on a real realtime page

### Docs and environment

- Modify: `.env.system.example`
  - document the active manifest path and replay pacing defaults
- Modify: `scripts/dev/start_system.sh`
  - create the result root alongside recording directories
- Modify: `README.md`
  - document the Phase 5 replay-ingest workflow and verification steps

## Canonical Phase 5 Contracts

Use these values consistently across settings, models, services, routes, tests, and frontend code:

```python
INGEST_BATCH_STATUSES = ("accepted", "duplicate_ignored", "conflict", "failed")
RESULT_ALIGNMENT_STATUSES = ("aligned", "unaligned")
RESULT_REPLAY_STATES = ("idle", "running", "degraded", "completed")
DEFAULT_RESULT_REPLAY_BATCH_SIZE = 12
DEFAULT_RESULT_REPLAY_TICK_SECONDS = 0.25
```

```json
{
  "dataset_slug": "city-demo-16",
  "dataset_start_at": "2026-03-30T08:00:00Z",
  "channels": [
    {
      "camera_slug": "demo-01",
      "video_relpath": "videos/demo-01.mp4",
      "result_relpath": "results/demo-01.jsonl",
      "offset_ms": 0,
      "fps": 25.0
    }
  ]
}
```

```json
{
  "camera_id": 1,
  "stream_session_id": 7,
  "dataset_slug": "city-demo-16",
  "dataset_started_at": "2026-03-30T08:30:00Z",
  "channel_offset_ms": 0,
  "batch_sequence": 1,
  "frames": [
    {
      "frame_index": 1,
      "frame_timestamp_ms": 40,
      "detections": [{"bbox": [10, 20, 30, 40], "score": 0.9, "class_id": 0}],
      "tracks": [{"track_id": 7, "bbox": [10, 20, 30, 40], "score": 0.88, "class_id": 0}],
      "track_points": [{"track_id": 7, "anchor_x": 20.0, "anchor_y": 40.0}],
      "events": []
    }
  ]
}
```

```ts
export type ResultReplayState = "idle" | "running" | "degraded" | "completed";
export type ResultAlignmentStatus = "aligned" | "unaligned";
```

### Task 1: Add Phase 5 Settings, Manifest Contract, Result Models, and Migration

**Files:**
- Modify: `apps/api/settings.py`
- Create: `apps/api/results/__init__.py`
- Create: `apps/api/results/package.py`
- Create: `apps/api/db/models/results.py`
- Modify: `apps/api/db/models/__init__.py`
- Create: `alembic/versions/20260330_0006_phase5_results.py`
- Create: `tests/system/test_result_models.py`
- Modify: `tests/system/test_settings.py`

- [ ] **Step 1: Write the failing settings, manifest, and migration tests**

```python
# tests/system/test_result_models.py
import json
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from apps.api.db.base import Base
from apps.api.results.package import load_replay_dataset_manifest
from apps.api.settings import Settings


def clear_phase_five_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CITYMOT_RESULTS_ROOT", raising=False)
    monkeypatch.delenv("CITYMOT_RESULT_MANIFEST_PATH", raising=False)
    monkeypatch.delenv("CITYMOT_RESULT_REPLAY_BATCH_SIZE", raising=False)
    monkeypatch.delenv("CITYMOT_RESULT_REPLAY_TICK_SECONDS", raising=False)


def test_phase_five_settings_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_phase_five_env(monkeypatch)

    settings = Settings(_env_file=None)

    assert settings.results_root == Path("runtime/demo/results")
    assert settings.result_manifest_path == Path("runtime/demo/results/manifest.json")
    assert settings.result_replay_batch_size == 12
    assert settings.result_replay_tick_seconds == 0.25


def test_replay_manifest_loader_preserves_channel_mapping(tmp_path: Path) -> None:
    dataset_dir = tmp_path / "city-demo"
    dataset_dir.mkdir()
    manifest_path = dataset_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "dataset_slug": "city-demo-16",
                "dataset_start_at": "2026-03-30T08:00:00Z",
                "channels": [
                    {
                        "camera_slug": "demo-01",
                        "video_relpath": "videos/demo-01.mp4",
                        "result_relpath": "results/demo-01.jsonl",
                        "offset_ms": 0,
                        "fps": 25.0,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    manifest = load_replay_dataset_manifest(manifest_path)

    assert manifest.dataset_slug == "city-demo-16"
    assert manifest.channels_by_camera_slug["demo-01"].result_path == dataset_dir / "results/demo-01.jsonl"


def test_phase_five_tables_are_registered() -> None:
    assert {"result_ingest_batches", "frame_results", "track_observations", "track_points"} <= set(
        Base.metadata.tables
    )


def test_phase_five_migration_creates_result_tables(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase5_results.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)

    command.upgrade(Config("alembic.ini"), "head")

    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        assert "result_ingest_batches" in inspector.get_table_names()
        assert "frame_results" in inspector.get_table_names()
        assert "track_observations" in inspector.get_table_names()
        assert "track_points" in inspector.get_table_names()
    finally:
        engine.dispose()
```

```python
# tests/system/test_settings.py
def test_phase_five_result_settings_defaults_ignore_env_file(monkeypatch) -> None:
    monkeypatch.delenv("CITYMOT_RESULTS_ROOT", raising=False)
    monkeypatch.delenv("CITYMOT_RESULT_MANIFEST_PATH", raising=False)
    monkeypatch.delenv("CITYMOT_RESULT_REPLAY_BATCH_SIZE", raising=False)
    monkeypatch.delenv("CITYMOT_RESULT_REPLAY_TICK_SECONDS", raising=False)

    settings = Settings(_env_file=None)

    assert settings.results_root == Path("runtime/demo/results")
    assert settings.result_manifest_path == Path("runtime/demo/results/manifest.json")
    assert settings.result_replay_batch_size == 12
    assert settings.result_replay_tick_seconds == 0.25
```

- [ ] **Step 2: Run the tests to verify they fail**

Run:

```bash
uv run pytest tests/system/test_result_models.py tests/system/test_settings.py -v
```

Expected:

- FAIL because the new settings fields, manifest loader, result models, and Alembic revision do not exist yet

- [ ] **Step 3: Write the minimal implementation**

```python
# apps/api/settings.py
from pathlib import Path

from pydantic import EmailStr, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CITYMOT_",
        env_file=".env",
        extra="ignore",
    )

    app_name: str = "City MOT Platform"
    api_prefix: str = "/api/v1"
    database_url: str = "postgresql+psycopg://citymot:citymot@localhost:5432/citymot"
    redis_url: str = "redis://localhost:6379/0"
    recordings_root: Path = Field(default_factory=lambda: Path("runtime/recordings"))
    simulated_edge_root: Path = Field(default_factory=lambda: Path("runtime/demo/streams"))
    results_root: Path = Field(default_factory=lambda: Path("runtime/demo/results"))
    result_manifest_path: Path = Field(default_factory=lambda: Path("runtime/demo/results/manifest.json"))
    ui_origin: str = "http://localhost:5173"
    timezone: str = "UTC"
    rtsp_connect_timeout_seconds: int = Field(default=10, gt=0)
    stream_reconnect_backoff_seconds: int = Field(default=5, gt=0)
    stream_health_poll_interval_seconds: float = Field(default=1.0, gt=0)
    recording_segment_duration_seconds: int = Field(default=15, gt=0)
    recording_retention_days: int = Field(default=7, gt=0)
    recording_health_stale_seconds: int = Field(default=30, gt=0)
    result_replay_batch_size: int = Field(default=12, gt=0)
    result_replay_tick_seconds: float = Field(default=0.25, gt=0)
    auth_secret_key: SecretStr | None = None
    auth_algorithm: str = "HS256"
    auth_access_token_ttl_minutes: int = 60
    bootstrap_admin_email: EmailStr | None = None
    bootstrap_admin_password: SecretStr | None = None
    bootstrap_admin_name: str = "System Administrator"
```

```python
# apps/api/results/__init__.py
INGEST_BATCH_STATUSES = ("accepted", "duplicate_ignored", "conflict", "failed")
RESULT_ALIGNMENT_STATUSES = ("aligned", "unaligned")
RESULT_REPLAY_STATES = ("idle", "running", "degraded", "completed")

DEFAULT_RESULT_REPLAY_BATCH_SIZE = 12
DEFAULT_RESULT_REPLAY_TICK_SECONDS = 0.25

__all__ = [
    "DEFAULT_RESULT_REPLAY_BATCH_SIZE",
    "DEFAULT_RESULT_REPLAY_TICK_SECONDS",
    "INGEST_BATCH_STATUSES",
    "RESULT_ALIGNMENT_STATUSES",
    "RESULT_REPLAY_STATES",
]
```

```python
# apps/api/results/package.py
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


class ReplayDatasetManifestError(ValueError):
    """Raised when the active replay manifest is missing or malformed."""


@dataclass(frozen=True)
class ReplayChannelManifest:
    camera_slug: str
    video_path: Path
    result_path: Path
    offset_ms: int
    fps: float


@dataclass(frozen=True)
class ReplayDatasetManifest:
    dataset_slug: str
    dataset_start_at: datetime
    manifest_path: Path
    channels: tuple[ReplayChannelManifest, ...]

    @property
    def channels_by_camera_slug(self) -> dict[str, ReplayChannelManifest]:
        return {channel.camera_slug: channel for channel in self.channels}


def _require_string(raw: dict[str, object], key: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ReplayDatasetManifestError(f"Manifest field '{key}' must be a non-empty string")
    return value


def _require_number(raw: dict[str, object], key: str) -> int | float:
    value = raw.get(key)
    if not isinstance(value, (int, float)):
        raise ReplayDatasetManifestError(f"Manifest field '{key}' must be numeric")
    return value


def load_replay_dataset_manifest(manifest_path: Path) -> ReplayDatasetManifest:
    if not manifest_path.exists():
        raise ReplayDatasetManifestError(f"Replay dataset manifest does not exist: {manifest_path}")

    raw_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(raw_manifest, dict):
        raise ReplayDatasetManifestError("Replay dataset manifest must be a JSON object")

    dataset_slug = _require_string(raw_manifest, "dataset_slug").strip()
    dataset_start_at = datetime.fromisoformat(
        _require_string(raw_manifest, "dataset_start_at").replace("Z", "+00:00")
    )
    channels_raw = raw_manifest.get("channels")
    if not isinstance(channels_raw, list) or not channels_raw:
        raise ReplayDatasetManifestError("Replay dataset manifest must include a non-empty channels list")

    base_dir = manifest_path.parent
    seen_camera_slugs: set[str] = set()
    channels: list[ReplayChannelManifest] = []
    for index, channel_raw in enumerate(channels_raw, start=1):
        if not isinstance(channel_raw, dict):
            raise ReplayDatasetManifestError(f"Channel {index} must be an object")

        camera_slug = _require_string(channel_raw, "camera_slug").strip()
        if camera_slug in seen_camera_slugs:
            raise ReplayDatasetManifestError(f"Duplicate camera_slug '{camera_slug}' in replay manifest")
        seen_camera_slugs.add(camera_slug)

        channels.append(
            ReplayChannelManifest(
                camera_slug=camera_slug,
                video_path=(base_dir / _require_string(channel_raw, "video_relpath")).resolve(strict=False),
                result_path=(base_dir / _require_string(channel_raw, "result_relpath")).resolve(strict=False),
                offset_ms=int(_require_number(channel_raw, "offset_ms")),
                fps=float(_require_number(channel_raw, "fps")),
            )
        )

    return ReplayDatasetManifest(
        dataset_slug=dataset_slug,
        dataset_start_at=dataset_start_at,
        manifest_path=manifest_path.resolve(strict=False),
        channels=tuple(channels),
    )
```

```python
# apps/api/db/models/results.py
from datetime import datetime

from sqlalchemy import DateTime, Enum, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.db.base import Base
from apps.api.results import INGEST_BATCH_STATUSES, RESULT_ALIGNMENT_STATUSES

ingest_batch_status_enum = Enum(
    *INGEST_BATCH_STATUSES,
    name="result_ingest_batch_status",
    native_enum=False,
    create_constraint=True,
    validate_strings=True,
)
result_alignment_status_enum = Enum(
    *RESULT_ALIGNMENT_STATUSES,
    name="result_alignment_status",
    native_enum=False,
    create_constraint=True,
    validate_strings=True,
)


class ResultIngestBatch(Base):
    __tablename__ = "result_ingest_batches"
    __table_args__ = (
        UniqueConstraint(
            "camera_id",
            "stream_session_id",
            "batch_sequence",
            name="uq_result_ingest_batches_camera_session_sequence",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False, index=True)
    stream_session_id: Mapped[int] = mapped_column(
        ForeignKey("stream_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    dataset_slug: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    batch_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    payload_checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    dataset_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    frame_count: Mapped[int] = mapped_column(Integer, nullable=False)
    duplicate_frame_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    alignment_warning_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    status: Mapped[str] = mapped_column(ingest_batch_status_enum, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class FrameResult(Base):
    __tablename__ = "frame_results"
    __table_args__ = (
        UniqueConstraint(
            "camera_id",
            "stream_session_id",
            "absolute_timestamp",
            "source_frame_index",
            name="uq_frame_results_camera_session_timestamp_frame",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ingest_batch_id: Mapped[int] = mapped_column(
        ForeignKey("result_ingest_batches.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False, index=True)
    stream_session_id: Mapped[int] = mapped_column(
        ForeignKey("stream_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    dataset_slug: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    source_frame_index: Mapped[int] = mapped_column(Integer, nullable=False)
    source_timestamp_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    absolute_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    alignment_status: Mapped[str] = mapped_column(result_alignment_status_enum, nullable=False)
    raw_detections: Mapped[list[dict[str, object]]] = mapped_column(JSON, nullable=False)
    raw_events: Mapped[list[dict[str, object]]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class TrackObservation(Base):
    __tablename__ = "track_observations"
    __table_args__ = (UniqueConstraint("frame_result_id", "track_id", name="uq_track_observations_frame_track"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    frame_result_id: Mapped[int] = mapped_column(
        ForeignKey("frame_results.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    track_id: Mapped[int] = mapped_column(Integer, nullable=False)
    class_id: Mapped[int] = mapped_column(Integer, nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    bbox_x1: Mapped[float] = mapped_column(Float, nullable=False)
    bbox_y1: Mapped[float] = mapped_column(Float, nullable=False)
    bbox_x2: Mapped[float] = mapped_column(Float, nullable=False)
    bbox_y2: Mapped[float] = mapped_column(Float, nullable=False)


class TrackPoint(Base):
    __tablename__ = "track_points"
    __table_args__ = (
        UniqueConstraint(
            "camera_id",
            "stream_session_id",
            "track_id",
            "absolute_timestamp",
            name="uq_track_points_camera_session_track_timestamp",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False, index=True)
    stream_session_id: Mapped[int] = mapped_column(
        ForeignKey("stream_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    track_id: Mapped[int] = mapped_column(Integer, nullable=False)
    absolute_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    anchor_x: Mapped[float] = mapped_column(Float, nullable=False)
    anchor_y: Mapped[float] = mapped_column(Float, nullable=False)
```

```python
# apps/api/db/models/__init__.py
from apps.api.db.models.auth import AuditLog, Permission, Role, User, role_permissions, user_roles
from apps.api.db.models.devices import Camera, CameraGroup, EdgeNode, StreamSession, camera_group_members
from apps.api.db.models.recordings import RecordingSegment
from apps.api.db.models.results import FrameResult, ResultIngestBatch, TrackObservation, TrackPoint
from apps.api.db.models.system_info import SystemInfo

__all__ = [
    "AuditLog",
    "Camera",
    "CameraGroup",
    "EdgeNode",
    "FrameResult",
    "Permission",
    "RecordingSegment",
    "ResultIngestBatch",
    "Role",
    "StreamSession",
    "SystemInfo",
    "TrackObservation",
    "TrackPoint",
    "User",
    "camera_group_members",
    "role_permissions",
    "user_roles",
]
```

```python
# alembic/versions/20260330_0006_phase5_results.py
"""phase5 results"""

from alembic import op
import sqlalchemy as sa


revision = "20260330_0006_phase5_results"
down_revision = "20260329_0005_phase4_recordings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "result_ingest_batches",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("camera_id", sa.Integer(), nullable=False),
        sa.Column("stream_session_id", sa.Integer(), nullable=False),
        sa.Column("dataset_slug", sa.String(length=128), nullable=False),
        sa.Column("batch_sequence", sa.Integer(), nullable=False),
        sa.Column("payload_checksum", sa.String(length=64), nullable=False),
        sa.Column("dataset_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("frame_count", sa.Integer(), nullable=False),
        sa.Column("duplicate_frame_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("alignment_warning_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "status",
            sa.Enum("accepted", "duplicate_ignored", "conflict", "failed", name="result_ingest_batch_status", native_enum=False),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["camera_id"], ["cameras.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["stream_session_id"], ["stream_sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("camera_id", "stream_session_id", "batch_sequence", name="uq_result_ingest_batches_camera_session_sequence"),
    )
    op.create_index("ix_result_ingest_batches_camera_id", "result_ingest_batches", ["camera_id"])
    op.create_index("ix_result_ingest_batches_stream_session_id", "result_ingest_batches", ["stream_session_id"])
    op.create_index("ix_result_ingest_batches_dataset_slug", "result_ingest_batches", ["dataset_slug"])

    op.create_table(
        "frame_results",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("ingest_batch_id", sa.Integer(), nullable=False),
        sa.Column("camera_id", sa.Integer(), nullable=False),
        sa.Column("stream_session_id", sa.Integer(), nullable=False),
        sa.Column("dataset_slug", sa.String(length=128), nullable=False),
        sa.Column("source_frame_index", sa.Integer(), nullable=False),
        sa.Column("source_timestamp_ms", sa.Integer(), nullable=False),
        sa.Column("absolute_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "alignment_status",
            sa.Enum("aligned", "unaligned", name="result_alignment_status", native_enum=False),
            nullable=False,
        ),
        sa.Column("raw_detections", sa.JSON(), nullable=False),
        sa.Column("raw_events", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["ingest_batch_id"], ["result_ingest_batches.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["camera_id"], ["cameras.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["stream_session_id"], ["stream_sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("camera_id", "stream_session_id", "absolute_timestamp", "source_frame_index", name="uq_frame_results_camera_session_timestamp_frame"),
    )
    op.create_index("ix_frame_results_camera_id", "frame_results", ["camera_id"])
    op.create_index("ix_frame_results_stream_session_id", "frame_results", ["stream_session_id"])
    op.create_index("ix_frame_results_dataset_slug", "frame_results", ["dataset_slug"])
    op.create_index("ix_frame_results_absolute_timestamp", "frame_results", ["absolute_timestamp"])

    op.create_table(
        "track_observations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("frame_result_id", sa.Integer(), nullable=False),
        sa.Column("track_id", sa.Integer(), nullable=False),
        sa.Column("class_id", sa.Integer(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("bbox_x1", sa.Float(), nullable=False),
        sa.Column("bbox_y1", sa.Float(), nullable=False),
        sa.Column("bbox_x2", sa.Float(), nullable=False),
        sa.Column("bbox_y2", sa.Float(), nullable=False),
        sa.ForeignKeyConstraint(["frame_result_id"], ["frame_results.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("frame_result_id", "track_id", name="uq_track_observations_frame_track"),
    )
    op.create_index("ix_track_observations_frame_result_id", "track_observations", ["frame_result_id"])

    op.create_table(
        "track_points",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("camera_id", sa.Integer(), nullable=False),
        sa.Column("stream_session_id", sa.Integer(), nullable=False),
        sa.Column("track_id", sa.Integer(), nullable=False),
        sa.Column("absolute_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("anchor_x", sa.Float(), nullable=False),
        sa.Column("anchor_y", sa.Float(), nullable=False),
        sa.ForeignKeyConstraint(["camera_id"], ["cameras.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["stream_session_id"], ["stream_sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("camera_id", "stream_session_id", "track_id", "absolute_timestamp", name="uq_track_points_camera_session_track_timestamp"),
    )
    op.create_index("ix_track_points_camera_id", "track_points", ["camera_id"])
    op.create_index("ix_track_points_stream_session_id", "track_points", ["stream_session_id"])
    op.create_index("ix_track_points_absolute_timestamp", "track_points", ["absolute_timestamp"])


def downgrade() -> None:
    op.drop_index("ix_track_points_absolute_timestamp", table_name="track_points")
    op.drop_index("ix_track_points_stream_session_id", table_name="track_points")
    op.drop_index("ix_track_points_camera_id", table_name="track_points")
    op.drop_table("track_points")

    op.drop_index("ix_track_observations_frame_result_id", table_name="track_observations")
    op.drop_table("track_observations")

    op.drop_index("ix_frame_results_absolute_timestamp", table_name="frame_results")
    op.drop_index("ix_frame_results_dataset_slug", table_name="frame_results")
    op.drop_index("ix_frame_results_stream_session_id", table_name="frame_results")
    op.drop_index("ix_frame_results_camera_id", table_name="frame_results")
    op.drop_table("frame_results")

    op.drop_index("ix_result_ingest_batches_dataset_slug", table_name="result_ingest_batches")
    op.drop_index("ix_result_ingest_batches_stream_session_id", table_name="result_ingest_batches")
    op.drop_index("ix_result_ingest_batches_camera_id", table_name="result_ingest_batches")
    op.drop_table("result_ingest_batches")
```

- [ ] **Step 4: Run the tests to verify they pass**

Run:

```bash
uv run pytest tests/system/test_result_models.py tests/system/test_settings.py -v
```

Expected:

- PASS with the Phase 5 defaults, manifest loader, and migration covered

- [ ] **Step 5: Commit**

```bash
git add apps/api/settings.py apps/api/results/__init__.py apps/api/results/package.py apps/api/db/models/results.py apps/api/db/models/__init__.py alembic/versions/20260330_0006_phase5_results.py tests/system/test_result_models.py tests/system/test_settings.py
git commit -m "feat: add phase5 result schema and manifest contract"
```

### Task 2: Implement Batch Ingest, Idempotency, Alignment Checks, and Overlay Queries

**Files:**
- Create: `apps/api/results/schemas.py`
- Create: `apps/api/results/service.py`
- Create: `tests/system/test_results_service.py`

- [ ] **Step 1: Write the failing service tests**

```python
# tests/system/test_results_service.py
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select

from apps.api.db.models.devices import Camera, EdgeNode, StreamSession
from apps.api.db.models.recordings import RecordingSegment
from apps.api.db.models.results import FrameResult, ResultIngestBatch, TrackObservation, TrackPoint
from apps.api.db.session import SessionLocal, configure_session_local
from apps.api.results.schemas import ResultFrameIngest, ResultIngestBatchCreate, ResultTrackIngest, ResultTrackPointIngest
from apps.api.results.service import ingest_result_batch, list_camera_result_statuses, query_camera_result_overlay


@pytest.fixture(autouse=True)
def restore_session_local_bind() -> None:
    original_bind = SessionLocal.kw.get("bind")
    yield
    SessionLocal.configure(bind=original_bind)


@pytest.fixture
def configured_db(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase5_results_service.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    command.upgrade(Config("alembic.ini"), "head")
    configure_session_local(database_url)


def seed_runtime_objects() -> tuple[int, int]:
    with SessionLocal() as session:
        edge_node = EdgeNode(slug="result-node", name="Result Node", node_type="simulated_edge")
        camera = Camera(
            slug="demo-01",
            name="Demo Camera 01",
            edge_node=edge_node,
            source_type="simulated_edge",
            source_uri="videos/demo-01.mp4",
        )
        stream_session = StreamSession(
            camera=camera,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"source_type": "simulated_edge", "resolved_uri": "videos/demo-01.mp4", "health_state": "healthy", "last_error": None},
        )
        recording_segment = RecordingSegment(
            camera=camera,
            stream_session=stream_session,
            segment_index=0,
            start_timestamp=datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
            end_timestamp=datetime(2026, 3, 30, 8, 31, tzinfo=UTC),
            local_path="runtime/recordings/demo-01/segment-000000",
            container="jpeg_sequence",
            codec="jpeg",
            fps=25.0,
            frame_count=25,
            duration_seconds=1.0,
            status="finalized",
            integrity_flag="ok",
        )
        session.add_all([edge_node, camera, stream_session, recording_segment])
        session.commit()
        return camera.id, stream_session.id


def build_payload(camera_id: int, stream_session_id: int) -> ResultIngestBatchCreate:
    return ResultIngestBatchCreate(
        camera_id=camera_id,
        stream_session_id=stream_session_id,
        dataset_slug="city-demo-16",
        dataset_started_at=datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
        channel_offset_ms=0,
        batch_sequence=1,
        frames=[
            ResultFrameIngest(
                frame_index=1,
                frame_timestamp_ms=40,
                detections=[{"bbox": [10, 20, 30, 40], "score": 0.90, "class_id": 0}],
                tracks=[ResultTrackIngest(track_id=7, bbox=[10, 20, 30, 40], score=0.88, class_id=0)],
                track_points=[ResultTrackPointIngest(track_id=7, anchor_x=20.0, anchor_y=40.0)],
                events=[],
            ),
            ResultFrameIngest(
                frame_index=2,
                frame_timestamp_ms=80,
                detections=[{"bbox": [12, 20, 32, 40], "score": 0.91, "class_id": 0}],
                tracks=[ResultTrackIngest(track_id=7, bbox=[12, 20, 32, 40], score=0.89, class_id=0)],
                track_points=[ResultTrackPointIngest(track_id=7, anchor_x=22.0, anchor_y=40.0)],
                events=[],
            ),
        ],
    )


def test_ingest_result_batch_persists_frames_tracks_and_points(configured_db) -> None:
    camera_id, stream_session_id = seed_runtime_objects()

    with SessionLocal() as session:
        ack = ingest_result_batch(session, build_payload(camera_id, stream_session_id))

        assert ack.status == "accepted"
        assert ack.duplicate_frame_count == 0
        assert len(session.scalars(select(ResultIngestBatch)).all()) == 1

    with SessionLocal() as session:
        assert session.scalars(select(FrameResult)).all()
        assert len(session.scalars(select(TrackObservation)).all()) == 2
        assert len(session.scalars(select(TrackPoint)).all()) == 2


def test_ingest_result_batch_treats_identical_sequence_as_duplicate(configured_db) -> None:
    camera_id, stream_session_id = seed_runtime_objects()

    with SessionLocal() as session:
        first_ack = ingest_result_batch(session, build_payload(camera_id, stream_session_id))
        duplicate_ack = ingest_result_batch(session, build_payload(camera_id, stream_session_id))

        assert first_ack.status == "accepted"
        assert duplicate_ack.status == "duplicate_ignored"


def test_ingest_result_batch_marks_missing_recording_alignment_as_warning(configured_db) -> None:
    camera_id, stream_session_id = seed_runtime_objects()
    payload = build_payload(camera_id, stream_session_id).model_copy(
        update={"dataset_started_at": datetime(2026, 3, 30, 9, 30, tzinfo=UTC)}
    )

    with SessionLocal() as session:
        ack = ingest_result_batch(session, payload)

        assert ack.alignment_warning_count == 2


def test_result_status_and_overlay_queries_expose_recent_frames(configured_db) -> None:
    camera_id, stream_session_id = seed_runtime_objects()

    with SessionLocal() as session:
        ingest_result_batch(session, build_payload(camera_id, stream_session_id))
        statuses = list_camera_result_statuses(session, [camera_id], {})
        overlay = query_camera_result_overlay(
            session,
            camera_id,
            start=datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
            end=datetime(2026, 3, 30, 8, 31, tzinfo=UTC),
        )

        assert statuses[0].dataset_slug == "city-demo-16"
        assert statuses[0].latest_batch_sequence == 1
        assert overlay.frames[0].tracks[0].track_id == 7
```

- [ ] **Step 2: Run the tests to verify they fail**

Run:

```bash
uv run pytest tests/system/test_results_service.py -v
```

Expected:

- FAIL because the result schemas and service functions do not exist yet

- [ ] **Step 3: Write the minimal implementation**

```python
# apps/api/results/schemas.py
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ResultTrackIngest(BaseModel):
    track_id: int
    bbox: list[float] = Field(min_length=4, max_length=4)
    score: float
    class_id: int


class ResultTrackPointIngest(BaseModel):
    track_id: int
    anchor_x: float
    anchor_y: float


class ResultFrameIngest(BaseModel):
    frame_index: int
    frame_timestamp_ms: int
    detections: list[dict[str, object]]
    tracks: list[ResultTrackIngest]
    track_points: list[ResultTrackPointIngest]
    events: list[dict[str, object]] = Field(default_factory=list)


class ResultIngestBatchCreate(BaseModel):
    camera_id: int
    stream_session_id: int
    dataset_slug: str
    dataset_started_at: datetime
    channel_offset_ms: int = 0
    batch_sequence: int
    frames: list[ResultFrameIngest]


class ResultIngestBatchRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    camera_id: int
    stream_session_id: int
    dataset_slug: str
    batch_sequence: int
    status: str
    duplicate_frame_count: int
    alignment_warning_count: int


class CameraResultStatusRead(BaseModel):
    camera_id: int
    dataset_slug: str | None
    replay_state: str
    publisher_active: bool
    latest_stream_session_id: int | None
    latest_batch_sequence: int | None
    last_ingested_at: datetime | None
    latest_frame_timestamp: datetime | None
    alignment_warning_count: int
    latest_error: str | None


class ResultOverlayTrackRead(BaseModel):
    track_id: int
    bbox: list[float]
    score: float
    class_id: int


class ResultOverlayFrameRead(BaseModel):
    id: int
    absolute_timestamp: datetime
    alignment_status: str
    detections: list[dict[str, object]]
    tracks: list[ResultOverlayTrackRead]


class ResultOverlayRead(BaseModel):
    camera_id: int
    dataset_slug: str | None
    frames: list[ResultOverlayFrameRead]
    alignment_warning_count: int
```

```python
# apps/api/results/service.py
import hashlib
import json
from datetime import datetime, timedelta
from typing import Mapping

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from apps.api.db.models.devices import Camera, StreamSession
from apps.api.db.models.recordings import RecordingSegment
from apps.api.db.models.results import FrameResult, ResultIngestBatch, TrackObservation, TrackPoint
from apps.api.results.schemas import (
    CameraResultStatusRead,
    ResultFrameIngest,
    ResultIngestBatchCreate,
    ResultIngestBatchRead,
    ResultOverlayFrameRead,
    ResultOverlayRead,
    ResultOverlayTrackRead,
)


class ResultIngestConflictError(ValueError):
    """Raised when an ingest batch conflicts with existing persisted state."""


def _checksum(payload: ResultIngestBatchCreate) -> str:
    return hashlib.sha256(
        json.dumps(payload.model_dump(mode="json"), sort_keys=True).encode("utf-8")
    ).hexdigest()


def _absolute_timestamp(payload: ResultIngestBatchCreate, frame: ResultFrameIngest) -> datetime:
    return payload.dataset_started_at + timedelta(
        milliseconds=payload.channel_offset_ms + frame.frame_timestamp_ms
    )


def _frame_is_aligned(
    db: Session,
    *,
    camera_id: int,
    stream_session_id: int,
    absolute_timestamp: datetime,
) -> bool:
    statement = select(RecordingSegment.id).where(
        RecordingSegment.camera_id == camera_id,
        RecordingSegment.stream_session_id == stream_session_id,
        RecordingSegment.start_timestamp <= absolute_timestamp,
        RecordingSegment.end_timestamp >= absolute_timestamp,
    )
    return db.scalar(statement) is not None


def ingest_result_batch(db: Session, payload: ResultIngestBatchCreate) -> ResultIngestBatchRead:
    stream_session = db.get(StreamSession, payload.stream_session_id)
    if stream_session is None or stream_session.camera_id != payload.camera_id:
        raise ResultIngestConflictError(
            f"Stream session {payload.stream_session_id} is not active for camera {payload.camera_id}"
        )
    if db.get(Camera, payload.camera_id) is None:
        raise ResultIngestConflictError(f"Camera {payload.camera_id} does not exist")

    checksum = _checksum(payload)
    existing_batch = db.scalar(
        select(ResultIngestBatch).where(
            ResultIngestBatch.camera_id == payload.camera_id,
            ResultIngestBatch.stream_session_id == payload.stream_session_id,
            ResultIngestBatch.batch_sequence == payload.batch_sequence,
        )
    )
    if existing_batch is not None:
        if existing_batch.payload_checksum != checksum:
            raise ResultIngestConflictError(
                f"Batch sequence {payload.batch_sequence} conflicts with an existing checksum"
            )
        return ResultIngestBatchRead(
            camera_id=payload.camera_id,
            stream_session_id=payload.stream_session_id,
            dataset_slug=payload.dataset_slug,
            batch_sequence=payload.batch_sequence,
            status="duplicate_ignored",
            duplicate_frame_count=len(payload.frames),
            alignment_warning_count=existing_batch.alignment_warning_count,
        )

    batch = ResultIngestBatch(
        camera_id=payload.camera_id,
        stream_session_id=payload.stream_session_id,
        dataset_slug=payload.dataset_slug,
        batch_sequence=payload.batch_sequence,
        payload_checksum=checksum,
        dataset_started_at=payload.dataset_started_at,
        frame_count=len(payload.frames),
        duplicate_frame_count=0,
        alignment_warning_count=0,
        status="accepted",
    )
    db.add(batch)
    db.flush()

    alignment_warning_count = 0
    duplicate_frame_count = 0
    for frame in payload.frames:
        absolute_timestamp = _absolute_timestamp(payload, frame)
        existing_frame = db.scalar(
            select(FrameResult).where(
                FrameResult.camera_id == payload.camera_id,
                FrameResult.stream_session_id == payload.stream_session_id,
                FrameResult.absolute_timestamp == absolute_timestamp,
                FrameResult.source_frame_index == frame.frame_index,
            )
        )
        if existing_frame is not None:
            duplicate_frame_count += 1
            continue
        aligned = _frame_is_aligned(
            db,
            camera_id=payload.camera_id,
            stream_session_id=payload.stream_session_id,
            absolute_timestamp=absolute_timestamp,
        )
        if not aligned:
            alignment_warning_count += 1

        frame_row = FrameResult(
            ingest_batch_id=batch.id,
            camera_id=payload.camera_id,
            stream_session_id=payload.stream_session_id,
            dataset_slug=payload.dataset_slug,
            source_frame_index=frame.frame_index,
            source_timestamp_ms=frame.frame_timestamp_ms,
            absolute_timestamp=absolute_timestamp,
            alignment_status="aligned" if aligned else "unaligned",
            raw_detections=frame.detections,
            raw_events=frame.events,
        )
        db.add(frame_row)
        db.flush()

        for track in frame.tracks:
            db.add(
                TrackObservation(
                    frame_result_id=frame_row.id,
                    track_id=track.track_id,
                    class_id=track.class_id,
                    score=track.score,
                    bbox_x1=track.bbox[0],
                    bbox_y1=track.bbox[1],
                    bbox_x2=track.bbox[2],
                    bbox_y2=track.bbox[3],
                )
            )

        for point in frame.track_points:
            existing_track_point = db.scalar(
                select(TrackPoint).where(
                    TrackPoint.camera_id == payload.camera_id,
                    TrackPoint.stream_session_id == payload.stream_session_id,
                    TrackPoint.track_id == point.track_id,
                    TrackPoint.absolute_timestamp == absolute_timestamp,
                )
            )
            if existing_track_point is None:
                db.add(
                    TrackPoint(
                        camera_id=payload.camera_id,
                        stream_session_id=payload.stream_session_id,
                        track_id=point.track_id,
                        absolute_timestamp=absolute_timestamp,
                        anchor_x=point.anchor_x,
                        anchor_y=point.anchor_y,
                    )
                )

    batch.alignment_warning_count = alignment_warning_count
    batch.duplicate_frame_count = duplicate_frame_count
    db.add(batch)
    db.commit()

    return ResultIngestBatchRead(
        camera_id=payload.camera_id,
        stream_session_id=payload.stream_session_id,
        dataset_slug=payload.dataset_slug,
        batch_sequence=payload.batch_sequence,
        status="accepted",
        duplicate_frame_count=duplicate_frame_count,
        alignment_warning_count=alignment_warning_count,
    )


def list_camera_result_statuses(
    db: Session,
    camera_ids: list[int],
    runtime_snapshots: Mapping[int, object],
) -> list[CameraResultStatusRead]:
    statuses: list[CameraResultStatusRead] = []

    for camera_id in camera_ids:
        latest_batch = db.scalar(
            select(ResultIngestBatch)
            .where(ResultIngestBatch.camera_id == camera_id)
            .order_by(desc(ResultIngestBatch.created_at), desc(ResultIngestBatch.id))
        )
        latest_frame = db.scalar(
            select(FrameResult)
            .where(FrameResult.camera_id == camera_id)
            .order_by(desc(FrameResult.absolute_timestamp), desc(FrameResult.id))
        )
        runtime_snapshot = runtime_snapshots.get(camera_id)

        statuses.append(
            CameraResultStatusRead(
                camera_id=camera_id,
                dataset_slug=getattr(runtime_snapshot, "dataset_slug", None)
                or (latest_batch.dataset_slug if latest_batch is not None else None),
                replay_state=getattr(runtime_snapshot, "replay_state", "idle"),
                publisher_active=getattr(runtime_snapshot, "publisher_active", False),
                latest_stream_session_id=latest_batch.stream_session_id if latest_batch is not None else None,
                latest_batch_sequence=latest_batch.batch_sequence if latest_batch is not None else None,
                last_ingested_at=latest_batch.created_at if latest_batch is not None else None,
                latest_frame_timestamp=latest_frame.absolute_timestamp if latest_frame is not None else None,
                alignment_warning_count=latest_batch.alignment_warning_count if latest_batch is not None else 0,
                latest_error=getattr(runtime_snapshot, "last_publish_error", None),
            )
        )

    return statuses


def query_camera_result_overlay(
    db: Session,
    camera_id: int,
    *,
    start: datetime,
    end: datetime,
) -> ResultOverlayRead:
    frame_rows = db.scalars(
        select(FrameResult)
        .where(
            FrameResult.camera_id == camera_id,
            FrameResult.absolute_timestamp >= start,
            FrameResult.absolute_timestamp <= end,
        )
        .order_by(FrameResult.absolute_timestamp.asc(), FrameResult.id.asc())
    ).all()

    frames: list[ResultOverlayFrameRead] = []
    for frame_row in frame_rows:
        track_rows = db.scalars(
            select(TrackObservation)
            .where(TrackObservation.frame_result_id == frame_row.id)
            .order_by(TrackObservation.track_id.asc())
        ).all()
        frames.append(
            ResultOverlayFrameRead(
                id=frame_row.id,
                absolute_timestamp=frame_row.absolute_timestamp,
                alignment_status=frame_row.alignment_status,
                detections=frame_row.raw_detections,
                tracks=[
                    ResultOverlayTrackRead(
                        track_id=track.track_id,
                        bbox=[track.bbox_x1, track.bbox_y1, track.bbox_x2, track.bbox_y2],
                        score=track.score,
                        class_id=track.class_id,
                    )
                    for track in track_rows
                ],
            )
        )

    return ResultOverlayRead(
        camera_id=camera_id,
        dataset_slug=frame_rows[0].dataset_slug if frame_rows else None,
        frames=frames,
        alignment_warning_count=sum(1 for frame in frame_rows if frame.alignment_status == "unaligned"),
    )
```

- [ ] **Step 4: Run the tests to verify they pass**

Run:

```bash
uv run pytest tests/system/test_results_service.py -v
```

Expected:

- PASS with ingest, duplicate handling, alignment warnings, and overlay queries covered

- [ ] **Step 5: Commit**

```bash
git add apps/api/results/schemas.py apps/api/results/service.py tests/system/test_results_service.py
git commit -m "feat: implement phase5 result ingest services"
```

### Task 3: Add Protected Result APIs and Phase 5 Meta Wiring

**Files:**
- Create: `apps/api/routes/results.py`
- Modify: `apps/api/main.py`
- Modify: `apps/api/routes/system.py`
- Create: `tests/system/test_results_api.py`
- Modify: `tests/system/test_api_health.py`

- [ ] **Step 1: Write the failing API and meta tests**

```python
# tests/system/test_results_api.py
from datetime import UTC, datetime
from pathlib import Path

import pytest

from apps.api.db.models.devices import Camera, EdgeNode, StreamSession
from apps.api.db.models.recordings import RecordingSegment
from apps.api.db.session import SessionLocal
from tests.system.test_auth_api import bearer_headers
from tests.system.test_devices_api import create_system_admin_client


def seed_result_targets() -> tuple[int, int]:
    with SessionLocal() as session:
        edge_node = EdgeNode(slug="api-node", name="API Node", node_type="simulated_edge")
        camera = Camera(
            slug="demo-01",
            name="Demo Camera 01",
            edge_node=edge_node,
            source_type="simulated_edge",
            source_uri="videos/demo-01.mp4",
        )
        stream_session = StreamSession(
            camera=camera,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"source_type": "simulated_edge", "resolved_uri": "videos/demo-01.mp4", "health_state": "healthy", "last_error": None},
        )
        recording_segment = RecordingSegment(
            camera=camera,
            stream_session=stream_session,
            segment_index=0,
            start_timestamp=datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
            end_timestamp=datetime(2026, 3, 30, 8, 31, tzinfo=UTC),
            local_path="runtime/recordings/demo-01/segment-000000",
            container="jpeg_sequence",
            codec="jpeg",
            fps=25.0,
            frame_count=25,
            duration_seconds=1.0,
            status="finalized",
            integrity_flag="ok",
        )
        session.add_all([edge_node, camera, stream_session, recording_segment])
        session.commit()
        return camera.id, stream_session.id


def build_ingest_payload(camera_id: int, stream_session_id: int) -> dict[str, object]:
    return {
        "camera_id": camera_id,
        "stream_session_id": stream_session_id,
        "dataset_slug": "city-demo-16",
        "dataset_started_at": "2026-03-30T08:30:00Z",
        "channel_offset_ms": 0,
        "batch_sequence": 1,
        "frames": [
            {
                "frame_index": 1,
                "frame_timestamp_ms": 40,
                "detections": [{"bbox": [10, 20, 30, 40], "score": 0.9, "class_id": 0}],
                "tracks": [{"track_id": 7, "bbox": [10, 20, 30, 40], "score": 0.88, "class_id": 0}],
                "track_points": [{"track_id": 7, "anchor_x": 20.0, "anchor_y": 40.0}],
                "events": [],
            }
        ],
    }


def test_result_ingest_and_query_routes_are_permission_guarded(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, access_token = create_system_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id = seed_result_targets()
    headers = bearer_headers(access_token)

    ingest_response = client.post(
        "/api/v1/results/ingest/batches",
        headers=headers,
        json=build_ingest_payload(camera_id, stream_session_id),
    )
    assert ingest_response.status_code == 202
    assert ingest_response.json()["status"] == "accepted"

    statuses_response = client.get(
        "/api/v1/results/statuses",
        headers=headers,
        params={"camera_ids": camera_id},
    )
    assert statuses_response.status_code == 200
    assert statuses_response.json()[0]["dataset_slug"] == "city-demo-16"

    overlay_response = client.get(
        f"/api/v1/results/cameras/{camera_id}/overlay",
        headers=headers,
        params={"start": "2026-03-30T08:30:00Z", "end": "2026-03-30T08:31:00Z"},
    )
    assert overlay_response.status_code == 200
    assert overlay_response.json()["frames"][0]["tracks"][0]["track_id"] == 7
```

```python
# tests/system/test_api_health.py
def test_meta_endpoint_returns_current_phase_navigation() -> None:
    client, settings = build_client()

    response = client.get(f"{settings.api_prefix}/meta")

    assert response.status_code == 200
    assert response.json()["phase"] == "phase-5-edge-simulator-result-ingestion"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run:

```bash
uv run pytest tests/system/test_results_api.py tests/system/test_api_health.py -v
```

Expected:

- FAIL because the `/api/v1/results/*` routes are not registered and the system phase label is still Phase 4

- [ ] **Step 3: Write the minimal implementation**

```python
# apps/api/routes/results.py
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from apps.api.auth.dependencies import get_db, require_permission
from apps.api.devices.runtime import get_ingestion_runtime_manager
from apps.api.results.schemas import CameraResultStatusRead, ResultIngestBatchCreate, ResultIngestBatchRead, ResultOverlayRead
from apps.api.results.service import ResultIngestConflictError, ingest_result_batch, list_camera_result_statuses, query_camera_result_overlay

router = APIRouter(prefix="/results", tags=["results"])


@router.post("/ingest/batches", response_model=ResultIngestBatchRead, status_code=status.HTTP_202_ACCEPTED)
def post_ingest_batch(
    payload: ResultIngestBatchCreate,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:manage")),
) -> ResultIngestBatchRead:
    try:
        return ingest_result_batch(db, payload)
    except ResultIngestConflictError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error


@router.get("/statuses", response_model=list[CameraResultStatusRead])
def get_result_statuses(
    camera_ids: list[int] = Query(description="Camera ids to query"),
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("realtime:view")),
) -> list[CameraResultStatusRead]:
    runtime_manager = get_ingestion_runtime_manager()
    runtime_snapshots = {camera_id: runtime_manager.get_result_snapshot(camera_id) for camera_id in camera_ids}
    return list_camera_result_statuses(db, camera_ids, runtime_snapshots)


@router.get("/cameras/{camera_id}/overlay", response_model=ResultOverlayRead)
def get_camera_overlay(
    camera_id: int,
    start: datetime,
    end: datetime,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("realtime:view")),
) -> ResultOverlayRead:
    return query_camera_result_overlay(db, camera_id, start=start, end=end)
```

```python
# apps/api/main.py
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from apps.api.devices.runtime import get_ingestion_runtime_manager
from apps.api.routes.auth import router as auth_router
from apps.api.routes.devices import router as devices_router
from apps.api.routes.recordings import router as recordings_router
from apps.api.routes.results import router as results_router
from apps.api.routes.shell import router as shell_router
from apps.api.routes.system import runtime_router, system_router
from apps.api.settings import get_settings


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name, lifespan=app_lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.ui_origin],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(runtime_router)
    app.include_router(system_router, prefix=settings.api_prefix)
    app.include_router(auth_router, prefix=settings.api_prefix)
    app.include_router(devices_router, prefix=settings.api_prefix)
    app.include_router(recordings_router, prefix=settings.api_prefix)
    app.include_router(results_router, prefix=settings.api_prefix)
    app.include_router(shell_router, prefix=settings.api_prefix)
    return app
```

```python
# apps/api/routes/system.py
@system_router.get("/meta")
def meta() -> dict[str, object]:
    settings = get_settings()
    response: dict[str, object] = {
        "app_name": settings.app_name,
        "api_prefix": settings.api_prefix,
        "phase": "phase-5-edge-simulator-result-ingestion",
        "sections": [
            "overview",
            "realtime",
            "history",
            "algorithm-lab",
            "devices",
            "system",
        ],
    }
    response.update(build_phase_one_contract())
    return response
```

- [ ] **Step 4: Run the tests to verify they pass**

Run:

```bash
uv run pytest tests/system/test_results_api.py tests/system/test_api_health.py -v
```

Expected:

- PASS with protected ingest/query routes and Phase 5 meta wiring covered

- [ ] **Step 5: Commit**

```bash
git add apps/api/routes/results.py apps/api/main.py apps/api/routes/system.py tests/system/test_results_api.py tests/system/test_api_health.py
git commit -m "feat: add phase5 result APIs"
```

### Task 4: Integrate Structured Result Replay into Simulated-Edge Stream Sessions

**Files:**
- Create: `apps/api/results/runtime.py`
- Modify: `apps/api/devices/runtime.py`
- Modify: `apps/api/devices/session_service.py`
- Create: `tests/system/test_result_replay_runtime.py`

- [ ] **Step 1: Write the failing replay-runtime tests**

```python
# tests/system/test_result_replay_runtime.py
import json
import time
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select

from apps.api.db.models.devices import Camera, EdgeNode, StreamSession
from apps.api.db.models.results import FrameResult
from apps.api.db.session import SessionLocal, configure_session_local
from apps.api.devices import adapters as device_adapters
from apps.api.devices.runtime import get_ingestion_runtime_manager, reset_ingestion_runtime_manager
from apps.api.devices.session_service import start_stream_session, stop_stream_session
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


@pytest.fixture(autouse=True)
def reset_runtime_manager() -> None:
    reset_ingestion_runtime_manager()
    yield
    reset_ingestion_runtime_manager()


@pytest.fixture
def configured_db(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase5_result_runtime.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    command.upgrade(Config("alembic.ini"), "head")
    configure_session_local(database_url)


def write_manifest(root: Path) -> Path:
    (root / "results").mkdir(parents=True, exist_ok=True)
    manifest_path = root / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "dataset_slug": "city-demo-16",
                "dataset_start_at": "2026-03-30T08:00:00Z",
                "channels": [
                    {
                        "camera_slug": "demo-01",
                        "video_relpath": "videos/demo-01.mp4",
                        "result_relpath": "results/demo-01.jsonl",
                        "offset_ms": 0,
                        "fps": 25.0,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (root / "results/demo-01.jsonl").write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "frame_index": 1,
                        "frame_timestamp_ms": 40,
                        "detections": [{"bbox": [10, 20, 30, 40], "score": 0.9, "class_id": 0}],
                        "tracks": [{"track_id": 7, "bbox": [10, 20, 30, 40], "score": 0.88, "class_id": 0}],
                        "track_points": [{"track_id": 7, "anchor_x": 20.0, "anchor_y": 40.0}],
                        "events": [],
                    }
                ),
                json.dumps(
                    {
                        "frame_index": 2,
                        "frame_timestamp_ms": 80,
                        "detections": [{"bbox": [12, 20, 32, 40], "score": 0.91, "class_id": 0}],
                        "tracks": [{"track_id": 7, "bbox": [12, 20, 32, 40], "score": 0.89, "class_id": 0}],
                        "track_points": [{"track_id": 7, "anchor_x": 22.0, "anchor_y": 40.0}],
                        "events": [],
                    }
                ),
            ]
        ),
        encoding="utf-8",
    )
    return manifest_path


def wait_for_frame_results(camera_id: int, *, expected_count: int, timeout_seconds: float = 5.0) -> list[FrameResult]:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        with SessionLocal() as session:
            rows = session.scalars(
                select(FrameResult).where(FrameResult.camera_id == camera_id).order_by(FrameResult.source_frame_index.asc())
            ).all()
            if len(rows) >= expected_count:
                return rows
        time.sleep(0.05)
    raise AssertionError(f"Timed out waiting for {expected_count} frame results for camera {camera_id}")


def wait_for_result_snapshot(camera_id: int, predicate, *, timeout_seconds: float = 5.0):
    deadline = time.monotonic() + timeout_seconds
    manager = get_ingestion_runtime_manager()
    while time.monotonic() < deadline:
        snapshot = manager.get_result_snapshot(camera_id)
        if predicate(snapshot):
            return snapshot
        time.sleep(0.05)
    raise AssertionError(f"Timed out waiting for result snapshot for camera {camera_id}")


def test_simulated_edge_session_replays_structured_results(configured_db, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    manifest_path = write_manifest(tmp_path / "result-dataset")
    monkeypatch.setenv("CITYMOT_RESULT_MANIFEST_PATH", str(manifest_path))
    monkeypatch.setenv("CITYMOT_RESULT_REPLAY_TICK_SECONDS", "0.01")

    class EndlessFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            while True:
                yield np.zeros((8, 8, 3), dtype=np.uint8)

    monkeypatch.setattr(device_adapters, "LazyDataLoader", EndlessFrameLoader)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="result-node", name="Result Node", node_type="simulated_edge")
        camera = Camera(
            slug="demo-01",
            name="Demo Camera 01",
            edge_node=edge_node,
            source_type="simulated_edge",
            source_uri="videos/demo-01.mp4",
        )
        session.add_all([edge_node, camera])
        session.commit()

        stream_session = start_stream_session(session, camera.id)
        frame_rows = wait_for_frame_results(camera.id, expected_count=2)
        snapshot = wait_for_result_snapshot(
            camera.id,
            lambda current: current is not None and current.publisher_active and current.latest_batch_sequence == 1,
        )
        stop_stream_session(session, camera.id)

        assert stream_session.id > 0
        assert [row.source_frame_index for row in frame_rows] == [1, 2]
        assert snapshot.dataset_slug == "city-demo-16"
        assert snapshot.replay_state == "running"


def test_missing_manifest_channel_marks_replay_degraded(configured_db, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    manifest_path = write_manifest(tmp_path / "result-dataset")
    monkeypatch.setenv("CITYMOT_RESULT_MANIFEST_PATH", str(manifest_path))
    monkeypatch.setenv("CITYMOT_RESULT_REPLAY_TICK_SECONDS", "0.01")

    class EndlessFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            while True:
                yield np.zeros((8, 8, 3), dtype=np.uint8)

    monkeypatch.setattr(device_adapters, "LazyDataLoader", EndlessFrameLoader)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="result-node", name="Result Node", node_type="simulated_edge")
        camera = Camera(
            slug="demo-99",
            name="Missing Manifest Camera",
            edge_node=edge_node,
            source_type="simulated_edge",
            source_uri="videos/demo-99.mp4",
        )
        session.add_all([edge_node, camera])
        session.commit()

        start_stream_session(session, camera.id)
        snapshot = wait_for_result_snapshot(
            camera.id,
            lambda current: current is not None and current.replay_state == "degraded",
        )
        stop_stream_session(session, camera.id)

        assert "demo-99" in str(snapshot.last_publish_error)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run:

```bash
uv run pytest tests/system/test_result_replay_runtime.py -v
```

Expected:

- FAIL because the replay coordinator, result runtime snapshot, and result publishing path do not exist yet

- [ ] **Step 3: Write the minimal implementation**

```python
# apps/api/results/runtime.py
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Lock

from sqlalchemy.orm import sessionmaker

from apps.api.db.session import build_engine
from apps.api.results import RESULT_REPLAY_STATES
from apps.api.results.package import ReplayDatasetManifestError, load_replay_dataset_manifest
from apps.api.results.schemas import ResultFrameIngest, ResultIngestBatchCreate, ResultTrackIngest, ResultTrackPointIngest
from apps.api.results.service import ResultIngestConflictError, ingest_result_batch


@dataclass(frozen=True)
class ResultRuntimeSnapshot:
    camera_id: int
    dataset_slug: str | None
    replay_state: str
    publisher_active: bool
    latest_batch_sequence: int | None
    last_published_at: datetime | None
    latest_frame_timestamp: datetime | None
    alignment_warning_count: int
    last_publish_error: str | None


class ReplayDatasetCoordinator:
    def __init__(self) -> None:
        self._lock = Lock()
        self._anchors: dict[str, datetime] = {}
        self._refcounts: dict[str, int] = {}

    def acquire_anchor(self, dataset_slug: str) -> datetime:
        with self._lock:
            anchor = self._anchors.get(dataset_slug)
            if anchor is None:
                anchor = datetime.now(UTC)
                self._anchors[dataset_slug] = anchor
                self._refcounts[dataset_slug] = 0
            self._refcounts[dataset_slug] += 1
            return anchor

    def release_anchor(self, dataset_slug: str) -> None:
        with self._lock:
            if dataset_slug not in self._refcounts:
                return
            self._refcounts[dataset_slug] -= 1
            if self._refcounts[dataset_slug] <= 0:
                self._refcounts.pop(dataset_slug, None)
                self._anchors.pop(dataset_slug, None)


_coordinator_lock = Lock()
_coordinator: ReplayDatasetCoordinator | None = None


def get_replay_dataset_coordinator() -> ReplayDatasetCoordinator:
    global _coordinator
    with _coordinator_lock:
        if _coordinator is None:
            _coordinator = ReplayDatasetCoordinator()
        return _coordinator


class StructuredResultReplayer:
    def __init__(
        self,
        *,
        manifest_path: Path,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int,
        database_url: str,
        batch_size: int,
        coordinator: ReplayDatasetCoordinator,
    ) -> None:
        self._camera_id = camera_id
        self._camera_slug = camera_slug
        self._stream_session_id = stream_session_id
        self._batch_size = batch_size
        self._coordinator = coordinator
        self._manifest = load_replay_dataset_manifest(manifest_path)
        channel = self._manifest.channels_by_camera_slug.get(camera_slug)
        if channel is None:
            raise ReplayDatasetManifestError(
                f"Replay dataset '{self._manifest.dataset_slug}' has no channel for camera '{camera_slug}'"
            )
        self._channel = channel
        self._dataset_started_at = coordinator.acquire_anchor(self._manifest.dataset_slug)
        self._engine = build_engine(database_url)
        self._session_factory = sessionmaker(bind=self._engine, autoflush=False, autocommit=False, future=True)
        self._batch_sequence = 1
        self._cursor = 0
        self._records = [
            json.loads(line)
            for line in channel.result_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        self._snapshot = ResultRuntimeSnapshot(
            camera_id=camera_id,
            dataset_slug=self._manifest.dataset_slug,
            replay_state="idle",
            publisher_active=False,
            latest_batch_sequence=None,
            last_published_at=None,
            latest_frame_timestamp=None,
            alignment_warning_count=0,
            last_publish_error=None,
        )

    def snapshot(self) -> ResultRuntimeSnapshot:
        return self._snapshot

    def publish_due(self, now: datetime) -> ResultRuntimeSnapshot:
        due_frames: list[ResultFrameIngest] = []
        while self._cursor < len(self._records):
            record = self._records[self._cursor]
            source_timestamp_ms = int(record["frame_timestamp_ms"])
            target_time = self._dataset_started_at + timedelta(
                milliseconds=self._channel.offset_ms + source_timestamp_ms
            )
            if target_time > now:
                break
            due_frames.append(
                ResultFrameIngest(
                    frame_index=int(record["frame_index"]),
                    frame_timestamp_ms=source_timestamp_ms,
                    detections=list(record.get("detections", [])),
                    tracks=[
                        ResultTrackIngest(
                            track_id=int(track["track_id"]),
                            bbox=list(track["bbox"]),
                            score=float(track["score"]),
                            class_id=int(track["class_id"]),
                        )
                        for track in record.get("tracks", [])
                    ],
                    track_points=[
                        ResultTrackPointIngest(
                            track_id=int(point["track_id"]),
                            anchor_x=float(point["anchor_x"]),
                            anchor_y=float(point["anchor_y"]),
                        )
                        for point in record.get("track_points", [])
                    ],
                    events=list(record.get("events", [])),
                )
            )
            self._cursor += 1
            if len(due_frames) >= self._batch_size:
                break

        if not due_frames:
            if self._cursor >= len(self._records):
                self._snapshot = ResultRuntimeSnapshot(
                    camera_id=self._camera_id,
                    dataset_slug=self._manifest.dataset_slug,
                    replay_state="completed",
                    publisher_active=False,
                    latest_batch_sequence=self._snapshot.latest_batch_sequence,
                    last_published_at=self._snapshot.last_published_at,
                    latest_frame_timestamp=self._snapshot.latest_frame_timestamp,
                    alignment_warning_count=self._snapshot.alignment_warning_count,
                    last_publish_error=self._snapshot.last_publish_error,
                )
            return self._snapshot

        payload = ResultIngestBatchCreate(
            camera_id=self._camera_id,
            stream_session_id=self._stream_session_id,
            dataset_slug=self._manifest.dataset_slug,
            dataset_started_at=self._dataset_started_at,
            channel_offset_ms=self._channel.offset_ms,
            batch_sequence=self._batch_sequence,
            frames=due_frames,
        )
        try:
            with self._session_factory() as session:
                ack = ingest_result_batch(session, payload)
        except (ReplayDatasetManifestError, ResultIngestConflictError) as error:
            self._snapshot = ResultRuntimeSnapshot(
                camera_id=self._camera_id,
                dataset_slug=self._manifest.dataset_slug,
                replay_state="degraded",
                publisher_active=False,
                latest_batch_sequence=self._snapshot.latest_batch_sequence,
                last_published_at=self._snapshot.last_published_at,
                latest_frame_timestamp=self._snapshot.latest_frame_timestamp,
                alignment_warning_count=self._snapshot.alignment_warning_count,
                last_publish_error=str(error),
            )
            return self._snapshot

        latest_frame_timestamp = self._dataset_started_at + timedelta(
            milliseconds=self._channel.offset_ms + due_frames[-1].frame_timestamp_ms
        )
        self._snapshot = ResultRuntimeSnapshot(
            camera_id=self._camera_id,
            dataset_slug=self._manifest.dataset_slug,
            replay_state="running" if self._cursor < len(self._records) else "completed",
            publisher_active=self._cursor < len(self._records),
            latest_batch_sequence=self._batch_sequence,
            last_published_at=now,
            latest_frame_timestamp=latest_frame_timestamp,
            alignment_warning_count=ack.alignment_warning_count,
            last_publish_error=None,
        )
        self._batch_sequence += 1
        return self._snapshot

    def close(self) -> None:
        self._coordinator.release_anchor(self._manifest.dataset_slug)
        self._engine.dispose()
```

```python
# apps/api/devices/runtime.py
from apps.api.results.runtime import ResultRuntimeSnapshot, StructuredResultReplayer, get_replay_dataset_coordinator


@dataclass(frozen=True)
class RuntimeSessionDescriptor:
    camera_id: int
    camera_slug: str
    stream_session_id: int
    normalized_source: NormalizedSource
    adapter: SourceAdapter
    reconnect_backoff_seconds: int
    health_poll_interval_seconds: float
    recordings_root: str
    recording_segment_duration_seconds: int
    recording_retention_days: int
    result_manifest_path: str
    result_replay_batch_size: int
    database_url: str


class _SessionWorker:
    def __init__(self, descriptor: RuntimeSessionDescriptor) -> None:
        self.descriptor = descriptor
        self._stop_event = Event()
        self._initial_state_ready = Event()
        self._thread = Thread(
            target=self._run,
            name=f"citymot-ingest-{descriptor.camera_id}",
            daemon=True,
        )
        self._reconnect_attempts = 0
        self._last_error: str | None = None
        self._engine = build_engine(descriptor.database_url)
        self._session_factory = sessionmaker(
            bind=self._engine,
            autoflush=False,
            autocommit=False,
            future=True,
        )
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
        self._result_snapshot = ResultRuntimeSnapshot(
            camera_id=descriptor.camera_id,
            dataset_slug=None,
            replay_state="idle",
            publisher_active=False,
            latest_batch_sequence=None,
            last_published_at=None,
            latest_frame_timestamp=None,
            alignment_warning_count=0,
            last_publish_error=None,
        )
        self._result_replayer = None
        if descriptor.normalized_source.source_type == "simulated_edge":
            self._result_replayer = StructuredResultReplayer(
                manifest_path=Path(descriptor.result_manifest_path),
                camera_id=descriptor.camera_id,
                camera_slug=descriptor.camera_slug,
                stream_session_id=descriptor.stream_session_id,
                database_url=descriptor.database_url,
                batch_size=descriptor.result_replay_batch_size,
                coordinator=get_replay_dataset_coordinator(),
            )

    def result_snapshot(self) -> ResultRuntimeSnapshot:
        return self._result_snapshot

    def _run(self) -> None:
        active_stream = None

        try:
            while not self._stop_event.is_set():
                if active_stream is None:
                    probe = self.descriptor.adapter.probe(self.descriptor.normalized_source)
                    if probe.stream is None:
                        self._reconnect_attempts += 1
                        self._persist_probe(probe, status="degraded")
                        if self._stop_event.wait(timeout=self._retry_delay_seconds()):
                            break
                        continue
                    active_stream = iter(probe.stream)
                    self._persist_probe(probe, status="running")
                    continue

                frame = next(active_stream)
                self._recorder.append_frame(frame, captured_at=datetime.now(UTC))
                self._set_recording_snapshot(last_recorder_error=None)
                if self._result_replayer is not None:
                    self._result_snapshot = self._result_replayer.publish_due(datetime.now(UTC))
                self._persist_runtime_state(
                    status="running",
                    health_state="healthy",
                    last_error=self._result_snapshot.last_publish_error,
                    last_heartbeat_at=datetime.now(UTC),
                )
                self._mark_initial_state_ready()
                if self._stop_event.wait(timeout=self.descriptor.health_poll_interval_seconds):
                    break
        finally:
            if self._result_replayer is not None:
                self._result_replayer.close()
            recorder_error = self._finalize_recorder(
                status="partial" if self._recorder.has_frames() else "failed",
                integrity_flag="truncated" if self._recorder.has_frames() else "missing_file",
                last_error=self._last_error,
            )
            self._set_recording_snapshot(last_recorder_error=recorder_error)
            now = datetime.now(UTC)
            self._persist_runtime_state(
                status="stopped",
                health_state="stopped",
                last_error=recorder_error,
                last_heartbeat_at=now,
                stopped_at=now,
            )
            self._mark_initial_state_ready()
            self._engine.dispose()


class IngestionRuntimeManager:
    def __init__(self) -> None:
        self._lock = Lock()
        self._workers: dict[int, _SessionWorker] = {}

    def get_result_snapshot(self, camera_id: int) -> ResultRuntimeSnapshot | None:
        with self._lock:
            worker = self._workers.get(camera_id)
            return None if worker is None else worker.result_snapshot()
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
            result_manifest_path=str(get_settings().result_manifest_path),
            result_replay_batch_size=get_settings().result_replay_batch_size,
            database_url=_database_url_for_session(db),
        )
    )
```

- [ ] **Step 4: Run the tests to verify they pass**

Run:

```bash
uv run pytest tests/system/test_result_replay_runtime.py tests/system/test_stream_sessions.py -v
```

Expected:

- PASS with simulated-edge replay, degraded-manifest handling, and stream-session integration covered

- [ ] **Step 5: Commit**

```bash
git add apps/api/results/runtime.py apps/api/devices/runtime.py apps/api/devices/session_service.py tests/system/test_result_replay_runtime.py
git commit -m "feat: wire phase5 result replay runtime"
```

### Task 5: Add the Phase 5 Realtime Verification Surface

**Files:**
- Create: `apps/web/src/realtime/types.ts`
- Create: `apps/web/src/realtime/realtimeApi.ts`
- Create: `apps/web/src/pages/RealtimePage.tsx`
- Create: `apps/web/src/pages/RealtimePage.test.tsx`
- Modify: `apps/web/src/routes.tsx`
- Modify: `apps/web/src/layout/AppShell.tsx`
- Modify: `apps/web/src/App.test.tsx`

- [ ] **Step 1: Write the failing frontend tests**

```tsx
// apps/web/src/pages/RealtimePage.test.tsx
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";

import App from "../App";
import type { SessionPayload } from "../auth/types";
import { resetApiRuntimeConfigForTests } from "../lib/api";

const RUNTIME_CONFIG = {
  app_name: "City MOT Platform",
  api_prefix: "/api/v1",
  api_base_url: "http://localhost:8000/api/v1",
};

const session: SessionPayload = {
  access_token: "operator-token",
  token_type: "bearer",
  expires_in: 3600,
  user: {
    id: 2,
    email: "operator@citymot.io",
    display_name: "Monitoring Operator",
    roles: ["monitoring_operator"],
  },
  permissions: ["overview:view", "realtime:view", "history:view"],
  sections: ["overview", "realtime", "history"],
};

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

test("realtime page shows dataset status cards and recent overlay frames", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = input.toString();

      if (url === "/citymot-runtime.json") {
        return jsonResponse(RUNTIME_CONFIG);
      }
      if (url.includes("/devices/cameras")) {
        return jsonResponse([
          {
            id: 1,
            slug: "demo-01",
            name: "Demo Camera 01",
            edge_node_id: 1,
            source_type: "simulated_edge",
            source_uri: "videos/demo-01.mp4",
            status: "running",
            last_error: null,
            config: null,
            created_at: "2026-03-30T08:29:00Z",
          },
        ]);
      }
      if (url.includes("/results/statuses")) {
        return jsonResponse([
          {
            camera_id: 1,
            dataset_slug: "city-demo-16",
            replay_state: "running",
            publisher_active: true,
            latest_stream_session_id: 7,
            latest_batch_sequence: 1,
            last_ingested_at: "2026-03-30T08:30:02Z",
            latest_frame_timestamp: "2026-03-30T08:30:00.080000Z",
            alignment_warning_count: 0,
            latest_error: null,
          },
        ]);
      }
      if (url.includes("/results/cameras/1/overlay")) {
        return jsonResponse({
          camera_id: 1,
          dataset_slug: "city-demo-16",
          alignment_warning_count: 0,
          frames: [
            {
              id: 11,
              absolute_timestamp: "2026-03-30T08:30:00.080000Z",
              alignment_status: "aligned",
              detections: [{ bbox: [12, 20, 32, 40], score: 0.91, class_id: 0 }],
              tracks: [{ track_id: 7, bbox: [12, 20, 32, 40], score: 0.89, class_id: 0 }],
            },
          ],
        });
      }

      throw new Error(`Unhandled request: ${url}`);
    }),
  );

  render(
    <MemoryRouter
      future={{ v7_relativeSplatPath: true, v7_startTransition: true }}
      initialEntries={["/realtime"]}
    >
      <App initialSession={session} />
    </MemoryRouter>,
  );

  expect(await screen.findByText("Structured result ingest verification")).toBeInTheDocument();
  expect(screen.getByText("city-demo-16")).toBeInTheDocument();
  expect(screen.getByText("running")).toBeInTheDocument();
  expect(screen.getByText("Demo Camera 01")).toBeInTheDocument();
  expect(screen.getByText("Track 7")).toBeInTheDocument();
});
```

```tsx
// apps/web/src/App.test.tsx
test("shows only monitoring operator sections in the shell navigation", async () => {
  const session = createSession({
    permissions: ["overview:view", "realtime:view", "history:view"],
    sections: ["overview", "realtime", "history"],
    user: {
      id: 2,
      email: "operator@citymot.io",
      display_name: "Monitoring Operator",
      roles: ["monitoring_operator"],
    },
  });

  const fetchMock = mockFetch((input) => {
    const url = input.toString();

    if (url.includes("/devices/cameras")) {
      return jsonResponse([]);
    }
    if (url.includes("/results/statuses")) {
      return jsonResponse([]);
    }
    if (url.includes("/results/cameras/")) {
      return jsonResponse({ camera_id: 0, dataset_slug: null, alignment_warning_count: 0, frames: [] });
    }

    return jsonResponse(session);
  });

  renderApp(["/realtime"], { initialSession: session });

  expect(
    await screen.findByRole("heading", {
      level: 1,
      name: "Realtime Monitoring",
    }),
  ).toBeInTheDocument();
  expect(await screen.findByText("Structured result ingest verification")).toBeInTheDocument();
  expect(fetchMock).toHaveBeenCalled();
});
```

- [ ] **Step 2: Run the tests to verify they fail**

Run:

```bash
npm --prefix apps/web test -- --run src/pages/RealtimePage.test.tsx src/App.test.tsx
```

Expected:

- FAIL because the realtime verification page, API helpers, and route wiring do not exist yet

- [ ] **Step 3: Write the minimal implementation**

```ts
// apps/web/src/realtime/types.ts
export type ResultReplayState = "idle" | "running" | "degraded" | "completed";
export type ResultAlignmentStatus = "aligned" | "unaligned";

export type CameraResultStatus = {
  camera_id: number;
  dataset_slug: string | null;
  replay_state: ResultReplayState;
  publisher_active: boolean;
  latest_stream_session_id: number | null;
  latest_batch_sequence: number | null;
  last_ingested_at: string | null;
  latest_frame_timestamp: string | null;
  alignment_warning_count: number;
  latest_error: string | null;
};

export type ResultOverlayTrack = {
  track_id: number;
  bbox: number[];
  score: number;
  class_id: number;
};

export type ResultOverlayFrame = {
  id: number;
  absolute_timestamp: string;
  alignment_status: ResultAlignmentStatus;
  detections: Record<string, unknown>[];
  tracks: ResultOverlayTrack[];
};

export type ResultOverlayQuery = {
  camera_id: number;
  dataset_slug: string | null;
  alignment_warning_count: number;
  frames: ResultOverlayFrame[];
};
```

```ts
// apps/web/src/realtime/realtimeApi.ts
import { apiRequest } from "../lib/api";

import type { CameraResultStatus, ResultOverlayQuery } from "./types";

export function listResultStatuses(cameraIds: number[], accessToken: string) {
  const params = new URLSearchParams();
  for (const cameraId of cameraIds) {
    params.append("camera_ids", String(cameraId));
  }
  return apiRequest<CameraResultStatus[]>(`/results/statuses?${params.toString()}`, {
    accessToken,
  });
}

export function queryResultOverlay(
  cameraId: number,
  start: string,
  end: string,
  accessToken: string,
) {
  const params = new URLSearchParams({ start, end });
  return apiRequest<ResultOverlayQuery>(
    `/results/cameras/${cameraId}/overlay?${params.toString()}`,
    { accessToken },
  );
}
```

```tsx
// apps/web/src/pages/RealtimePage.tsx
import { useEffect, useMemo, useState } from "react";

import { listCameras } from "../devices/deviceApi";
import type { Camera } from "../devices/types";
import { listResultStatuses, queryResultOverlay } from "../realtime/realtimeApi";
import type { CameraResultStatus, ResultOverlayQuery } from "../realtime/types";

type RealtimePageProps = {
  accessToken: string;
};

function buildRecentWindow() {
  const end = new Date();
  const start = new Date(end.getTime() - 5 * 60 * 1000);
  return { start: start.toISOString(), end: end.toISOString() };
}

function formatErrorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Request failed.";
}

export function RealtimePage({ accessToken }: RealtimePageProps) {
  const [cameras, setCameras] = useState<Camera[]>([]);
  const [statuses, setStatuses] = useState<CameraResultStatus[]>([]);
  const [selectedCameraId, setSelectedCameraId] = useState<number | null>(null);
  const [overlay, setOverlay] = useState<ResultOverlayQuery | null>(null);
  const [pageError, setPageError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;

    async function load() {
      try {
        const nextCameras = await listCameras({ accessToken });
        const nextStatuses =
          nextCameras.length === 0
            ? []
            : await listResultStatuses(nextCameras.map((camera) => camera.id), accessToken);
        if (cancelled) {
          return;
        }
        setCameras(nextCameras);
        setStatuses(nextStatuses);
        setSelectedCameraId((current) => current ?? nextCameras[0]?.id ?? null);
      } catch (error) {
        if (!cancelled) {
          setPageError(formatErrorMessage(error));
        }
      }
    }

    void load();
    return () => {
      cancelled = true;
    };
  }, [accessToken]);

  useEffect(() => {
    if (selectedCameraId === null) {
      setOverlay(null);
      return;
    }

    let cancelled = false;
    const window = buildRecentWindow();

    async function loadOverlay() {
      try {
        const nextOverlay = await queryResultOverlay(
          selectedCameraId,
          window.start,
          window.end,
          accessToken,
        );
        if (!cancelled) {
          setOverlay(nextOverlay);
        }
      } catch (error) {
        if (!cancelled) {
          setPageError(formatErrorMessage(error));
        }
      }
    }

    void loadOverlay();
    return () => {
      cancelled = true;
    };
  }, [selectedCameraId, accessToken]);

  const statusByCameraId = useMemo(
    () => new Map(statuses.map((status) => [status.camera_id, status])),
    [statuses],
  );

  return (
    <section className="page">
      <div className="page__lead">
        <div>
          <p className="page__eyebrow">Phase 5 verification</p>
          <h2 className="page__title">Structured result ingest verification</h2>
        </div>
      </div>

      <p className="page__description">
        This page verifies replay dataset state, ingest health, and recent overlay output
        before Phase 6 expands the realtime workspace into the full monitoring dashboard.
      </p>

      {pageError ? <p className="page__description">{pageError}</p> : null}

      <div className="devices-grid">
        <section className="devices-card">
          <h3>Replay dataset status</h3>
          <ul>
            {cameras.map((camera) => {
              const status = statusByCameraId.get(camera.id);
              return (
                <li key={camera.id}>
                  <button type="button" onClick={() => setSelectedCameraId(camera.id)}>
                    {camera.name}
                  </button>
                  <div>{status?.dataset_slug ?? "No dataset"}</div>
                  <div>{status?.replay_state ?? "idle"}</div>
                  <div>Warnings: {status?.alignment_warning_count ?? 0}</div>
                </li>
              );
            })}
          </ul>
        </section>

        <section className="devices-card">
          <h3>Recent overlay window</h3>
          <div>Dataset: {overlay?.dataset_slug ?? "No active dataset"}</div>
          <div>Frames: {overlay?.frames.length ?? 0}</div>
          <ul>
            {(overlay?.frames ?? []).map((frame) => (
              <li key={frame.id}>
                <div>{frame.absolute_timestamp}</div>
                <div>{frame.alignment_status}</div>
                <ul>
                  {frame.tracks.map((track) => (
                    <li key={track.track_id}>Track {track.track_id}</li>
                  ))}
                </ul>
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
import { RealtimePage } from "./pages/RealtimePage";

function renderSection(section: ShellSection, accessToken: string, canManageDevices: boolean) {
  if (section.key === "devices") {
    return <DevicesPage accessToken={accessToken} canManageDevices={canManageDevices} />;
  }

  if (section.key === "realtime") {
    return <RealtimePage accessToken={accessToken} />;
  }

  return renderPlaceholderPage(section);
}
```

```tsx
// apps/web/src/layout/AppShell.tsx
{
  key: "realtime",
  path: "/realtime",
  label: "Realtime Monitoring",
  navPhase: "Phase 5-6",
  description:
    "Phase 5 verifies structured replay ingest here before Phase 6 expands this section into the full monitoring dashboard.",
  phaseTag: "Phase 5 verification, Phase 6 dashboard",
  futurePhases: [
    "Multi-camera live view",
    "Main analysis channel selection",
    "Realtime overlays and device health",
  ],
},
```

- [ ] **Step 4: Run the tests to verify they pass**

Run:

```bash
npm --prefix apps/web test -- --run src/pages/RealtimePage.test.tsx src/App.test.tsx
```

Expected:

- PASS with the Phase 5 realtime verification surface and shell route integration covered

- [ ] **Step 5: Commit**

```bash
git add apps/web/src/realtime/types.ts apps/web/src/realtime/realtimeApi.ts apps/web/src/pages/RealtimePage.tsx apps/web/src/pages/RealtimePage.test.tsx apps/web/src/routes.tsx apps/web/src/layout/AppShell.tsx apps/web/src/App.test.tsx
git commit -m "feat: add phase5 realtime verification page"
```

### Task 6: Document the Replay Workflow and Run the Phase 5 Regression Sweep

**Files:**
- Modify: `.env.system.example`
- Modify: `scripts/dev/start_system.sh`
- Modify: `README.md`
- Modify: `tests/system/test_runtime_files.py`

- [ ] **Step 1: Write the failing docs/runtime-file tests**

```python
# tests/system/test_runtime_files.py
def test_env_template_declares_exact_system_defaults() -> None:
    lines = set(Path(".env.system.example").read_text(encoding="utf-8").splitlines())

    assert {
        "CITYMOT_RESULTS_ROOT=runtime/demo/results",
        "CITYMOT_RESULT_MANIFEST_PATH=runtime/demo/results/manifest.json",
        "CITYMOT_RESULT_REPLAY_BATCH_SIZE=12",
        "CITYMOT_RESULT_REPLAY_TICK_SECONDS=0.25",
    } <= lines


def test_start_system_script_uses_preflight_wait_and_env_driven_flow() -> None:
    script = Path("scripts/dev/start_system.sh").read_text(encoding="utf-8")

    assert 'mkdir -p runtime/demo/results' in script


def test_readme_documents_phase_five_result_replay_workflow() -> None:
    readme = Path("README.md").read_text(encoding="utf-8")

    assert "## Phase 5 Structured Result Replay Workflow" in readme
    assert "CITYMOT_RESULT_MANIFEST_PATH=runtime/demo/results/manifest.json" in readme
    assert "Open `/realtime` to verify replay dataset status and recent overlay output." in readme
    assert "curl \"http://localhost:8000/api/v1/results/statuses?camera_ids=1\"" in readme
```

- [ ] **Step 2: Run the tests to verify they fail**

Run:

```bash
uv run pytest tests/system/test_runtime_files.py -v
```

Expected:

- FAIL because the env template, bootstrap script, and README do not document Phase 5 yet

- [ ] **Step 3: Write the minimal documentation and runtime-file updates**

```dotenv
# .env.system.example
CITYMOT_RESULTS_ROOT=runtime/demo/results
CITYMOT_RESULT_MANIFEST_PATH=runtime/demo/results/manifest.json
CITYMOT_RESULT_REPLAY_BATCH_SIZE=12
CITYMOT_RESULT_REPLAY_TICK_SECONDS=0.25
```

```bash
# scripts/dev/start_system.sh
mkdir -p runtime/recordings
mkdir -p runtime/demo/results
```

```md
<!-- README.md -->
## Phase 5 Structured Result Replay Workflow

1. Put the active replay manifest and per-camera JSONL outputs under `runtime/demo/results`.
2. Keep the manifest camera slugs aligned with the platform cameras, for example `demo-01` through `demo-16`.
3. Set `CITYMOT_RESULT_MANIFEST_PATH=runtime/demo/results/manifest.json` in `.env`.
4. Start the API and web shells, then start the simulated-edge camera sessions from `/devices`.
5. Open `/realtime` to verify replay dataset status and recent overlay output.
6. Query the protected result status API directly when needed with `curl "http://localhost:8000/api/v1/results/statuses?camera_ids=1"`.
```

- [ ] **Step 4: Run the regression sweep**

Run:

```bash
uv run pytest tests/system/test_result_models.py tests/system/test_results_service.py tests/system/test_results_api.py tests/system/test_result_replay_runtime.py tests/system/test_api_health.py tests/system/test_runtime_files.py tests/system/test_settings.py tests/system/test_stream_sessions.py tests/system/test_recording_runtime.py tests/system/test_devices_api.py -v
npm --prefix apps/web test -- --run src/pages/RealtimePage.test.tsx src/App.test.tsx src/pages/DevicesPage.test.tsx
```

Expected:

- PASS for the Phase 5 backend and web regression suite

- [ ] **Step 5: Commit**

```bash
git add .env.system.example scripts/dev/start_system.sh README.md tests/system/test_runtime_files.py
git commit -m "docs: document phase5 replay ingestion workflow"
```

## Phase 5 Final Verification

- [ ] Run the focused backend regression suite

```bash
uv run pytest tests/system/test_result_models.py tests/system/test_results_service.py tests/system/test_results_api.py tests/system/test_result_replay_runtime.py tests/system/test_api_health.py tests/system/test_settings.py tests/system/test_stream_sessions.py tests/system/test_recording_runtime.py tests/system/test_devices_api.py -v
```

Expected:

- PASS with the Phase 5 result schema, ingest, replay runtime, and protected API surface covered

- [ ] Run the focused frontend regression suite

```bash
npm --prefix apps/web test -- --run src/pages/RealtimePage.test.tsx src/App.test.tsx src/pages/DevicesPage.test.tsx
```

Expected:

- PASS with the realtime verification page and shell route integration covered

- [ ] Perform one manual smoke flow in the configured environment

```bash
uv run uvicorn apps.api.main:app --host 0.0.0.0 --port 8000
npm --prefix apps/web run dev -- --host 0.0.0.0 --port 5173
```

Then:

- log in with a system-admin or monitoring-operator account
- start one or more simulated-edge sessions from `/devices`
- open `/realtime`
- confirm that dataset slug, replay state, and recent frames appear

- [ ] Create the final Phase 5 completion commit

```bash
git status --short
git log --oneline -n 6
```

Expected:

- a clean worktree apart from intended Phase 5 changes
- the latest commits match the task sequence above

## Handoff Notes for Phase 6

Phase 6 must assume:

- `/api/v1/results/statuses` is the canonical per-camera realtime status feed
- `/api/v1/results/cameras/{camera_id}/overlay` is the canonical per-camera overlay query
- the `/realtime` page already exists as a Phase 5 verification surface and should be extended, not replaced
- the structured result pipeline is the only supported source for realtime overlay data
