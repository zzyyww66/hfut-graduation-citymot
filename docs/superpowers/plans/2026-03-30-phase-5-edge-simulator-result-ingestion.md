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
- `The center platform accepts structured result uploads through authenticated APIs.`
- `Minimal result query APIs exist for later realtime and playback surfaces.`
- `A minimal operator-facing verification surface exists so the ingest pipeline can be validated before Phase 6 begins.`
- `Phase 5 may persist only one logical mode such as realtime, but the model should leave a later extension point rather than hard-coding “only one result universe exists forever”.`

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
- Phase 5 operator-facing reads stay under the existing `realtime:view` RBAC permission, while replay publishers authenticate on the ingest API with a dedicated edge-ingest bearer token.
- Phase 5 will add a minimal `AnalysisResultVersion` anchor with a default `realtime` row so Phase 8 can extend the same persistence and query boundaries later without redefining the schema.
- The manifest-provided `dataset_start_at` remains the authoritative dataset clock anchor. The replay runtime may pace delivery relative to wall-clock time, but it must not rewrite persisted absolute timestamps away from the manifest contract.

## File Structure Map

### Backend result domain

- Modify: `pyproject.toml`
  - add `httpx` to the system runtime extras so the replay publisher can call the authenticated ingest API boundary
- Modify: `apps/api/settings.py`
  - add Phase 5 manifest, replay, and edge-ingest auth settings
- Create: `apps/api/db/models/results.py`
  - define `AnalysisResultVersion`, `ResultIngestBatch`, `FrameResult`, `TrackObservation`, and `TrackPoint`
- Modify: `apps/api/db/models/__init__.py`
  - export the new result models
- Create: `apps/api/results/__init__.py`
  - centralize Phase 5 enums and defaults
- Create: `apps/api/results/package.py`
  - validate and load the active replay manifest, including timestamp fallback support
- Create: `apps/api/results/publisher.py`
  - send authenticated result batches through the ingest API boundary
- Create: `apps/api/results/schemas.py`
  - ingest, status, and overlay Pydantic models, including result-version selectors
- Create: `apps/api/results/service.py`
  - result-version lookup, batch ingest, idempotency, alignment checks, and query helpers
- Create: `apps/api/results/runtime.py`
  - replay worker and result runtime snapshot, publishing through the authenticated ingest API
- Create: `apps/api/routes/results.py`
  - ingest and query API surface
- Modify: `apps/api/auth/dependencies.py`
  - add a dedicated dependency for Phase 5 edge-ingest bearer tokens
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
  - settings, manifest, model-registration, migration, version-anchor, and timestamp-fallback coverage
- Create: `tests/system/test_results_service.py`
  - ingest, duplicate handling, transactional rollback, alignment warnings, result-version, and overlay query coverage
- Create: `tests/system/test_results_api.py`
  - protected ingest/query route coverage, including auth-target errors
- Create: `tests/system/test_result_replay_runtime.py`
  - multi-channel simulated-edge replay integration, malformed package handling, channel-isolated failure, shared-clock behavior, and restart-safe duplicate resend coverage
- Modify: `tests/system/test_api_health.py`
  - assert the Phase 5 meta label
- Modify: `tests/system/test_settings.py`
  - assert new Phase 5 defaults
- Modify: `tests/system/test_runtime_files.py`
  - assert Phase 5 env and README updates

### Frontend realtime verification surface

- Create: `apps/web/src/realtime/types.ts`
  - result-status and overlay types, including last-ingest and duplicate counters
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
RESULT_SOURCE_TYPES = ("realtime", "offline_reanalysis")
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
    },
    {
      "camera_slug": "demo-02",
      "video_relpath": "videos/demo-02.mp4",
      "result_relpath": "results/demo-02.jsonl",
      "offset_ms": 400
    }
  ]
}
```

```json
{
  "camera_id": 1,
  "camera_slug": "demo-01",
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
export type ResultSourceType = "realtime" | "offline_reanalysis";
```

### Task 1: Add Phase 5 Settings, Manifest Contract, Result-Version Anchor, and Migration

**Files:**
- Modify: `pyproject.toml`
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
from apps.api.results.package import (
    ReplayDatasetManifestError,
    load_replay_dataset_manifest,
    resolve_result_frame_timestamp_ms,
)
from apps.api.settings import Settings


def clear_phase_five_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CITYMOT_RESULTS_ROOT", raising=False)
    monkeypatch.delenv("CITYMOT_RESULT_MANIFEST_PATH", raising=False)
    monkeypatch.delenv("CITYMOT_RESULT_REPLAY_BATCH_SIZE", raising=False)
    monkeypatch.delenv("CITYMOT_RESULT_REPLAY_TICK_SECONDS", raising=False)
    monkeypatch.delenv("CITYMOT_EDGE_INGEST_API_BASE_URL", raising=False)
    monkeypatch.delenv("CITYMOT_EDGE_INGEST_TOKEN", raising=False)


def test_phase_five_settings_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_phase_five_env(monkeypatch)

    settings = Settings(_env_file=None)

    assert settings.results_root == Path("runtime/demo/results")
    assert settings.result_manifest_path == Path("runtime/demo/results/manifest.json")
    assert settings.result_replay_batch_size == 12
    assert settings.result_replay_tick_seconds == 0.25
    assert settings.edge_ingest_api_base_url == "http://127.0.0.1:8000/api/v1"
    assert settings.edge_ingest_token.get_secret_value() == "dev-phase5-edge-token"


def test_replay_manifest_loader_preserves_channel_mapping_without_forcing_fps(tmp_path: Path) -> None:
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
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    manifest = load_replay_dataset_manifest(manifest_path)

    assert manifest.dataset_slug == "city-demo-16"
    assert manifest.channels_by_camera_slug["demo-01"].result_path == dataset_dir / "results/demo-01.jsonl"
    assert manifest.channels_by_camera_slug["demo-01"].fps is None


def test_manifest_timestamp_helper_falls_back_to_frame_index_and_fps(tmp_path: Path) -> None:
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
    channel = manifest.channels_by_camera_slug["demo-01"]

    assert resolve_result_frame_timestamp_ms({"frame_index": 10}, channel) == 400


def test_replay_manifest_loader_rejects_missing_required_fields(tmp_path: Path) -> None:
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "dataset_slug": "city-demo-16",
                "channels": [
                    {
                        "camera_slug": "demo-01",
                        "video_relpath": "videos/demo-01.mp4",
                        "result_relpath": "results/demo-01.jsonl",
                        "offset_ms": 0,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ReplayDatasetManifestError, match="dataset_start_at"):
        load_replay_dataset_manifest(manifest_path)


def test_phase_five_tables_are_registered() -> None:
    assert {
        "analysis_result_versions",
        "result_ingest_batches",
        "frame_results",
        "track_observations",
        "track_points",
    } <= set(Base.metadata.tables)


def test_phase_five_migration_creates_result_tables(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase5_results.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)

    command.upgrade(Config("alembic.ini"), "head")

    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        assert "analysis_result_versions" in inspector.get_table_names()
        assert "result_ingest_batches" in inspector.get_table_names()
        assert "frame_results" in inspector.get_table_names()
        assert "track_observations" in inspector.get_table_names()
        assert "track_points" in inspector.get_table_names()
    finally:
        engine.dispose()
```

```python
# tests/system/test_settings.py
from pathlib import Path

from apps.api.settings import Settings


def test_phase_five_result_settings_defaults_ignore_env_file(monkeypatch) -> None:
    monkeypatch.delenv("CITYMOT_RESULTS_ROOT", raising=False)
    monkeypatch.delenv("CITYMOT_RESULT_MANIFEST_PATH", raising=False)
    monkeypatch.delenv("CITYMOT_RESULT_REPLAY_BATCH_SIZE", raising=False)
    monkeypatch.delenv("CITYMOT_RESULT_REPLAY_TICK_SECONDS", raising=False)
    monkeypatch.delenv("CITYMOT_EDGE_INGEST_API_BASE_URL", raising=False)
    monkeypatch.delenv("CITYMOT_EDGE_INGEST_TOKEN", raising=False)

    settings = Settings(_env_file=None)

    assert settings.results_root == Path("runtime/demo/results")
    assert settings.result_manifest_path == Path("runtime/demo/results/manifest.json")
    assert settings.result_replay_batch_size == 12
    assert settings.result_replay_tick_seconds == 0.25
    assert settings.edge_ingest_api_base_url == "http://127.0.0.1:8000/api/v1"
    assert settings.edge_ingest_token.get_secret_value() == "dev-phase5-edge-token"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run:

```bash
uv run pytest tests/system/test_result_models.py tests/system/test_settings.py -v
```

Expected:

- FAIL because the new settings, manifest timestamp fallback helper, result-version anchor, and Phase 5 migration do not exist yet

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
  "httpx>=0.28.1",
]
```

```python
# apps/api/settings.py
class Settings(BaseSettings):
    ...
    results_root: Path = Field(default_factory=lambda: Path("runtime/demo/results"))
    result_manifest_path: Path = Field(default_factory=lambda: Path("runtime/demo/results/manifest.json"))
    result_replay_batch_size: int = Field(default=12, gt=0)
    result_replay_tick_seconds: float = Field(default=0.25, gt=0)
    edge_ingest_api_base_url: str = "http://127.0.0.1:8000/api/v1"
    edge_ingest_token: SecretStr = SecretStr("dev-phase5-edge-token")
```

```python
# apps/api/results/__init__.py
INGEST_BATCH_STATUSES = ("accepted", "duplicate_ignored", "conflict", "failed")
RESULT_ALIGNMENT_STATUSES = ("aligned", "unaligned")
RESULT_REPLAY_STATES = ("idle", "running", "degraded", "completed")
RESULT_SOURCE_TYPES = ("realtime", "offline_reanalysis")

DEFAULT_RESULT_REPLAY_BATCH_SIZE = 12
DEFAULT_RESULT_REPLAY_TICK_SECONDS = 0.25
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
    fps: float | None


@dataclass(frozen=True)
class ReplayDatasetManifest:
    dataset_slug: str
    dataset_start_at: datetime
    manifest_path: Path
    channels: tuple[ReplayChannelManifest, ...]

    @property
    def channels_by_camera_slug(self) -> dict[str, ReplayChannelManifest]:
        return {channel.camera_slug: channel for channel in self.channels}


def resolve_result_frame_timestamp_ms(
    raw_record: dict[str, object],
    channel: ReplayChannelManifest,
) -> int:
    explicit_timestamp = raw_record.get("frame_timestamp_ms")
    if isinstance(explicit_timestamp, (int, float)):
        return int(explicit_timestamp)

    frame_index = raw_record.get("frame_index")
    if not isinstance(frame_index, int):
        raise ReplayDatasetManifestError("Result record must include integer frame_index")
    if channel.fps is None or channel.fps <= 0:
        raise ReplayDatasetManifestError(
            f"Channel '{channel.camera_slug}' requires fps when frame_timestamp_ms is absent"
        )
    return int(round((frame_index / channel.fps) * 1000))


def load_replay_dataset_manifest(manifest_path: Path) -> ReplayDatasetManifest:
    raw_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    ...
    channels.append(
        ReplayChannelManifest(
            camera_slug=camera_slug,
            video_path=(base_dir / video_relpath).resolve(strict=False),
            result_path=(base_dir / result_relpath).resolve(strict=False),
            offset_ms=int(offset_ms),
            fps=float(channel_raw["fps"]) if "fps" in channel_raw else None,
        )
    )
```

```python
# apps/api/db/models/results.py
from sqlalchemy import Boolean, DateTime, Enum, Float, ForeignKey, Integer, JSON, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.db.base import Base
from apps.api.results import INGEST_BATCH_STATUSES, RESULT_ALIGNMENT_STATUSES, RESULT_SOURCE_TYPES

result_source_type_enum = Enum(
    *RESULT_SOURCE_TYPES,
    name="result_source_type",
    native_enum=False,
    create_constraint=True,
    validate_strings=True,
)


class AnalysisResultVersion(Base):
    __tablename__ = "analysis_result_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    source_type: Mapped[str] = mapped_column(result_source_type_enum, nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class ResultIngestBatch(Base):
    __tablename__ = "result_ingest_batches"
    __table_args__ = (
        UniqueConstraint(
            "analysis_result_version_id",
            "camera_id",
            "stream_session_id",
            "batch_sequence",
            name="uq_result_ingest_batches_version_camera_session_sequence",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    analysis_result_version_id: Mapped[int] = mapped_column(
        ForeignKey("analysis_result_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False, index=True)
    stream_session_id: Mapped[int] = mapped_column(ForeignKey("stream_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    dataset_slug: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    batch_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    payload_checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    dataset_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    frame_count: Mapped[int] = mapped_column(Integer, nullable=False)
    duplicate_frame_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    duplicate_delivery_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    alignment_warning_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    status: Mapped[str] = mapped_column(ingest_batch_status_enum, nullable=False)
    last_received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class FrameResult(Base):
    __tablename__ = "frame_results"
    __table_args__ = (
        UniqueConstraint(
            "analysis_result_version_id",
            "camera_id",
            "stream_session_id",
            "absolute_timestamp",
            "source_frame_index",
            name="uq_frame_results_version_camera_session_timestamp_frame",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    analysis_result_version_id: Mapped[int] = mapped_column(
        ForeignKey("analysis_result_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    ingest_batch_id: Mapped[int] = mapped_column(ForeignKey("result_ingest_batches.id", ondelete="CASCADE"), nullable=False, index=True)
    ...


class TrackPoint(Base):
    __tablename__ = "track_points"
    __table_args__ = (
        UniqueConstraint(
            "analysis_result_version_id",
            "camera_id",
            "stream_session_id",
            "track_id",
            "absolute_timestamp",
            name="uq_track_points_version_camera_session_track_timestamp",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    analysis_result_version_id: Mapped[int] = mapped_column(
        ForeignKey("analysis_result_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    ...
```

```python
# apps/api/db/models/__init__.py
from apps.api.db.models.results import (
    AnalysisResultVersion,
    FrameResult,
    ResultIngestBatch,
    TrackObservation,
    TrackPoint,
)
...
__all__ = [
    "AnalysisResultVersion",
    ...,
]
```

```python
# alembic/versions/20260330_0006_phase5_results.py
def upgrade() -> None:
    op.create_table(
        "analysis_result_versions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column(
            "source_type",
            sa.Enum("realtime", "offline_reanalysis", name="result_source_type", native_enum=False),
            nullable=False,
        ),
        sa.Column("display_name", sa.String(length=128), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
    )
    op.create_index("ix_analysis_result_versions_slug", "analysis_result_versions", ["slug"])

    op.create_table(
        "result_ingest_batches",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("analysis_result_version_id", sa.Integer(), nullable=False),
        ...
        sa.Column("duplicate_delivery_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_received_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["analysis_result_version_id"], ["analysis_result_versions.id"], ondelete="CASCADE"),
        sa.UniqueConstraint(
            "analysis_result_version_id",
            "camera_id",
            "stream_session_id",
            "batch_sequence",
            name="uq_result_ingest_batches_version_camera_session_sequence",
        ),
    )

    op.create_table(
        "frame_results",
        sa.Column("analysis_result_version_id", sa.Integer(), nullable=False),
        ...
    )

    op.create_table(
        "track_points",
        sa.Column("analysis_result_version_id", sa.Integer(), nullable=False),
        ...
    )


def downgrade() -> None:
    op.drop_table("track_points")
    op.drop_table("track_observations")
    op.drop_table("frame_results")
    op.drop_table("result_ingest_batches")
    op.drop_table("analysis_result_versions")
```

- [ ] **Step 4: Run the tests to verify they pass**

Run:

```bash
uv run pytest tests/system/test_result_models.py tests/system/test_settings.py -v
```

Expected:

- PASS with Phase 5 defaults, manifest timestamp fallback support, and the versioned result schema covered

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml apps/api/settings.py apps/api/results/__init__.py apps/api/results/package.py apps/api/db/models/results.py apps/api/db/models/__init__.py alembic/versions/20260330_0006_phase5_results.py tests/system/test_result_models.py tests/system/test_settings.py
git commit -m "feat: add phase5 result version anchor and manifest contract"
```

### Task 2: Implement Batch Ingest, Idempotency, Alignment Checks, and Overlay Queries

**Files:**
- Create: `apps/api/results/schemas.py`
- Create: `apps/api/results/service.py`
- Create: `tests/system/test_results_service.py`

- [ ] **Step 1: Write the failing service tests**

```python
# tests/system/test_results_service.py
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select

from apps.api.db.models.devices import Camera, EdgeNode, StreamSession
from apps.api.db.models.recordings import RecordingSegment
from apps.api.db.models.results import (
    AnalysisResultVersion,
    FrameResult,
    ResultIngestBatch,
    TrackObservation,
    TrackPoint,
)
from apps.api.db.session import SessionLocal, configure_session_local
from apps.api.results.schemas import (
    ResultFrameIngest,
    ResultIngestBatchCreate,
    ResultTrackIngest,
    ResultTrackPointIngest,
)
from apps.api.results import service as results_service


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
        camera_slug="demo-01",
        stream_session_id=stream_session_id,
        dataset_slug="city-demo-16",
        dataset_started_at=datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
        result_source_type="realtime",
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
            )
        ],
    )


def test_ingest_result_batch_persists_versioned_frames_tracks_and_points(configured_db) -> None:
    camera_id, stream_session_id = seed_runtime_objects()

    with SessionLocal() as session:
        ack = results_service.ingest_result_batch(session, build_payload(camera_id, stream_session_id))

        assert ack.status == "accepted"
        assert ack.result_version_slug == "realtime"
        assert ack.duplicate_delivery_count == 0
        assert session.scalar(select(AnalysisResultVersion.slug)) == "realtime"

    with SessionLocal() as session:
        assert session.scalars(select(FrameResult)).all()
        assert len(session.scalars(select(TrackObservation)).all()) == 1
        assert len(session.scalars(select(TrackPoint)).all()) == 1


def test_duplicate_resend_increments_duplicate_delivery_counter(configured_db) -> None:
    camera_id, stream_session_id = seed_runtime_objects()

    with SessionLocal() as session:
        first_ack = results_service.ingest_result_batch(session, build_payload(camera_id, stream_session_id))
        second_ack = results_service.ingest_result_batch(session, build_payload(camera_id, stream_session_id))

        assert first_ack.status == "accepted"
        assert second_ack.status == "duplicate_ignored"
        assert second_ack.duplicate_delivery_count == 1

    with SessionLocal() as session:
        batch = session.scalars(select(ResultIngestBatch)).one()
        assert batch.duplicate_delivery_count == 1
        assert len(session.scalars(select(FrameResult)).all()) == 1


def test_same_sequence_different_checksum_is_rejected_as_conflict(configured_db) -> None:
    camera_id, stream_session_id = seed_runtime_objects()
    conflicting_payload = build_payload(camera_id, stream_session_id).model_copy(
        update={
            "frames": [
                ResultFrameIngest(
                    frame_index=1,
                    frame_timestamp_ms=40,
                    detections=[{"bbox": [99, 99, 120, 120], "score": 0.50, "class_id": 0}],
                    tracks=[],
                    track_points=[],
                    events=[],
                )
            ]
        }
    )

    with SessionLocal() as session:
        results_service.ingest_result_batch(session, build_payload(camera_id, stream_session_id))
        with pytest.raises(results_service.ResultIngestConflictError, match="conflicts with an existing checksum"):
            results_service.ingest_result_batch(session, conflicting_payload)


def test_partially_retried_frames_are_safe_noops_at_record_level(configured_db) -> None:
    camera_id, stream_session_id = seed_runtime_objects()
    partial_retry = ResultIngestBatchCreate(
        camera_id=camera_id,
        camera_slug="demo-01",
        stream_session_id=stream_session_id,
        dataset_slug="city-demo-16",
        dataset_started_at=datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
        result_source_type="realtime",
        channel_offset_ms=0,
        batch_sequence=2,
        frames=[
            ResultFrameIngest(frame_index=1, frame_timestamp_ms=40, detections=[], tracks=[], track_points=[], events=[]),
            ResultFrameIngest(frame_index=2, frame_timestamp_ms=80, detections=[], tracks=[], track_points=[], events=[]),
        ],
    )

    with SessionLocal() as session:
        results_service.ingest_result_batch(session, build_payload(camera_id, stream_session_id))
        ack = results_service.ingest_result_batch(session, partial_retry)

        assert ack.status == "accepted"
        assert ack.duplicate_frame_count == 1

    with SessionLocal() as session:
        assert len(session.scalars(select(FrameResult)).all()) == 2


def test_out_of_order_frame_timestamps_are_rejected_as_conflict(configured_db) -> None:
    camera_id, stream_session_id = seed_runtime_objects()
    payload = ResultIngestBatchCreate(
        camera_id=camera_id,
        camera_slug="demo-01",
        stream_session_id=stream_session_id,
        dataset_slug="city-demo-16",
        dataset_started_at=datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
        result_source_type="realtime",
        channel_offset_ms=0,
        batch_sequence=1,
        frames=[
            ResultFrameIngest(frame_index=1, frame_timestamp_ms=80, detections=[], tracks=[], track_points=[], events=[]),
            ResultFrameIngest(frame_index=2, frame_timestamp_ms=40, detections=[], tracks=[], track_points=[], events=[]),
        ],
    )

    with SessionLocal() as session:
        with pytest.raises(results_service.ResultIngestConflictError, match="out of order"):
            results_service.ingest_result_batch(session, payload)


def test_ingest_result_batch_rejects_camera_slug_mismatch(configured_db) -> None:
    camera_id, stream_session_id = seed_runtime_objects()
    payload = build_payload(camera_id, stream_session_id).model_copy(
        update={"camera_slug": "wrong-camera"}
    )

    with SessionLocal() as session:
        with pytest.raises(results_service.ResultIngestConflictError, match="Camera slug"):
            results_service.ingest_result_batch(session, payload)


def test_ingest_result_batch_rolls_back_on_track_point_failure(configured_db, monkeypatch: pytest.MonkeyPatch) -> None:
    camera_id, stream_session_id = seed_runtime_objects()

    def explode(*args, **kwargs):
        raise RuntimeError("track point persistence failed")

    monkeypatch.setattr(results_service, "_persist_track_points", explode)

    with SessionLocal() as session:
        with pytest.raises(RuntimeError, match="track point persistence failed"):
            results_service.ingest_result_batch(session, build_payload(camera_id, stream_session_id))

    with SessionLocal() as session:
        assert session.scalars(select(ResultIngestBatch)).all() == []
        assert session.scalars(select(FrameResult)).all() == []


def test_result_status_and_overlay_queries_include_version_last_ingest_and_duplicate_counters(configured_db) -> None:
    camera_id, stream_session_id = seed_runtime_objects()

    with SessionLocal() as session:
        accepted = results_service.ingest_result_batch(session, build_payload(camera_id, stream_session_id))
        results_service.ingest_result_batch(session, build_payload(camera_id, stream_session_id))
        statuses = results_service.list_camera_result_statuses(
            session,
            [camera_id],
            {},
            result_version_id=accepted.result_version_id,
        )
        overlay = results_service.query_camera_result_overlay(
            session,
            camera_id,
            start=datetime(2026, 3, 30, 8, 30, tzinfo=UTC),
            end=datetime(2026, 3, 30, 8, 31, tzinfo=UTC),
            result_version_id=accepted.result_version_id,
        )

        assert statuses[0].result_version_slug == "realtime"
        assert statuses[0].last_successful_ingest_at is not None
        assert statuses[0].duplicate_delivery_count_total == 1
        assert statuses[0].alignment_warning_count_total == 0
        assert overlay.result_version_slug == "realtime"
        assert overlay.frames[0].tracks[0].track_id == 7


def test_ingest_result_batch_generates_alignment_warnings_when_recording_segment_missing(configured_db) -> None:
    camera_id, stream_session_id = seed_runtime_objects()
    payload = build_payload(camera_id, stream_session_id).model_copy(
        update={"dataset_started_at": datetime(2026, 3, 30, 9, 30, tzinfo=UTC)}
    )

    with SessionLocal() as session:
        ack = results_service.ingest_result_batch(session, payload)

        assert ack.alignment_warning_count == 1
```

- [ ] **Step 2: Run the tests to verify they fail**

Run:

```bash
uv run pytest tests/system/test_results_service.py -v
```

Expected:

- FAIL because the version-aware result schemas and ingest/query service functions do not exist yet

- [ ] **Step 3: Write the minimal implementation**

```python
# apps/api/results/schemas.py
from datetime import datetime
from typing import Literal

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
    camera_slug: str
    stream_session_id: int
    dataset_slug: str
    dataset_started_at: datetime
    result_source_type: Literal["realtime", "offline_reanalysis"] = "realtime"
    channel_offset_ms: int = 0
    batch_sequence: int
    frames: list[ResultFrameIngest]


class ResultIngestBatchRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    camera_id: int
    stream_session_id: int
    result_version_id: int
    result_version_slug: str
    dataset_slug: str
    batch_sequence: int
    status: str
    duplicate_frame_count: int
    duplicate_delivery_count: int
    alignment_warning_count: int
    last_received_at: datetime


class CameraResultStatusRead(BaseModel):
    camera_id: int
    result_version_id: int | None
    result_version_slug: str | None
    dataset_slug: str | None
    replay_state: str
    publisher_active: bool
    latest_stream_session_id: int | None
    latest_batch_sequence: int | None
    last_successful_ingest_at: datetime | None
    latest_frame_timestamp: datetime | None
    duplicate_delivery_count_total: int
    alignment_warning_count_total: int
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
    result_version_id: int | None
    result_version_slug: str | None
    dataset_slug: str | None
    frames: list[ResultOverlayFrameRead]
    alignment_warning_count_total: int
```

```python
# apps/api/results/service.py
import hashlib
import json
from datetime import datetime, timedelta
from typing import Mapping

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from apps.api.db.models.devices import Camera, StreamSession
from apps.api.db.models.recordings import RecordingSegment
from apps.api.db.models.results import (
    AnalysisResultVersion,
    FrameResult,
    ResultIngestBatch,
    TrackObservation,
    TrackPoint,
)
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


def ensure_analysis_result_version(db: Session, source_type: str) -> AnalysisResultVersion:
    existing = db.scalar(
        select(AnalysisResultVersion).where(AnalysisResultVersion.slug == source_type)
    )
    if existing is not None:
        return existing

    version = AnalysisResultVersion(
        slug=source_type,
        source_type=source_type,
        display_name=source_type.replace("_", " ").title(),
        is_active=True,
    )
    db.add(version)
    db.flush()
    return version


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


def _persist_track_points(
    db: Session,
    *,
    version_id: int,
    camera_id: int,
    stream_session_id: int,
    absolute_timestamp: datetime,
    points,
) -> None:
    for point in points:
        existing = db.scalar(
            select(TrackPoint).where(
                TrackPoint.analysis_result_version_id == version_id,
                TrackPoint.camera_id == camera_id,
                TrackPoint.stream_session_id == stream_session_id,
                TrackPoint.track_id == point.track_id,
                TrackPoint.absolute_timestamp == absolute_timestamp,
            )
        )
        if existing is None:
            db.add(
                TrackPoint(
                    analysis_result_version_id=version_id,
                    camera_id=camera_id,
                    stream_session_id=stream_session_id,
                    track_id=point.track_id,
                    absolute_timestamp=absolute_timestamp,
                    anchor_x=point.anchor_x,
                    anchor_y=point.anchor_y,
                )
            )


def _validate_frame_ordering(frames: list[ResultFrameIngest]) -> None:
    previous_timestamp_ms: int | None = None
    for frame in frames:
        if previous_timestamp_ms is not None and frame.frame_timestamp_ms < previous_timestamp_ms:
            raise ResultIngestConflictError(
                f"Result batch contains out of order timestamps: {frame.frame_timestamp_ms} < {previous_timestamp_ms}"
            )
        previous_timestamp_ms = frame.frame_timestamp_ms


def ingest_result_batch(db: Session, payload: ResultIngestBatchCreate) -> ResultIngestBatchRead:
    version = ensure_analysis_result_version(db, payload.result_source_type)
    stream_session = db.get(StreamSession, payload.stream_session_id)
    camera = db.get(Camera, payload.camera_id)
    if stream_session is None or stream_session.camera_id != payload.camera_id:
        raise ResultIngestConflictError(
            f"Stream session {payload.stream_session_id} is not active for camera {payload.camera_id}"
        )
    if camera is None:
        raise ResultIngestConflictError(f"Camera {payload.camera_id} does not exist")
    if camera.slug != payload.camera_slug:
        raise ResultIngestConflictError(
            f"Camera slug '{payload.camera_slug}' does not match camera {payload.camera_id}"
        )

    _validate_frame_ordering(payload.frames)

    checksum = _checksum(payload)
    existing_batch = db.scalar(
        select(ResultIngestBatch).where(
            ResultIngestBatch.analysis_result_version_id == version.id,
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
        existing_batch.duplicate_delivery_count += 1
        existing_batch.last_received_at = datetime.now(existing_batch.last_received_at.tzinfo)
        db.add(existing_batch)
        db.commit()
        return ResultIngestBatchRead(
            camera_id=payload.camera_id,
            stream_session_id=payload.stream_session_id,
            result_version_id=version.id,
            result_version_slug=version.slug,
            dataset_slug=payload.dataset_slug,
            batch_sequence=payload.batch_sequence,
            status="duplicate_ignored",
            duplicate_frame_count=len(payload.frames),
            duplicate_delivery_count=existing_batch.duplicate_delivery_count,
            alignment_warning_count=existing_batch.alignment_warning_count,
            last_received_at=existing_batch.last_received_at,
        )

    batch = ResultIngestBatch(
        analysis_result_version_id=version.id,
        camera_id=payload.camera_id,
        stream_session_id=payload.stream_session_id,
        dataset_slug=payload.dataset_slug,
        batch_sequence=payload.batch_sequence,
        payload_checksum=checksum,
        dataset_started_at=payload.dataset_started_at,
        frame_count=len(payload.frames),
        duplicate_frame_count=0,
        duplicate_delivery_count=0,
        alignment_warning_count=0,
        status="accepted",
    )

    try:
        with db.begin():
            db.add(batch)
            db.flush()

            for frame in payload.frames:
                absolute_timestamp = _absolute_timestamp(payload, frame)
                existing_frame = db.scalar(
                    select(FrameResult).where(
                        FrameResult.analysis_result_version_id == version.id,
                        FrameResult.camera_id == payload.camera_id,
                        FrameResult.stream_session_id == payload.stream_session_id,
                        FrameResult.absolute_timestamp == absolute_timestamp,
                        FrameResult.source_frame_index == frame.frame_index,
                    )
                )
                if existing_frame is not None:
                    batch.duplicate_frame_count += 1
                    continue

                aligned = _frame_is_aligned(
                    db,
                    camera_id=payload.camera_id,
                    stream_session_id=payload.stream_session_id,
                    absolute_timestamp=absolute_timestamp,
                )
                if not aligned:
                    batch.alignment_warning_count += 1

                frame_row = FrameResult(
                    analysis_result_version_id=version.id,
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

                _persist_track_points(
                    db,
                    version_id=version.id,
                    camera_id=payload.camera_id,
                    stream_session_id=payload.stream_session_id,
                    absolute_timestamp=absolute_timestamp,
                    points=frame.track_points,
                )
    except Exception:
        db.rollback()
        raise

    db.refresh(batch)
    return ResultIngestBatchRead(
        camera_id=payload.camera_id,
        stream_session_id=payload.stream_session_id,
        result_version_id=version.id,
        result_version_slug=version.slug,
        dataset_slug=payload.dataset_slug,
        batch_sequence=payload.batch_sequence,
        status="accepted",
        duplicate_frame_count=batch.duplicate_frame_count,
        duplicate_delivery_count=batch.duplicate_delivery_count,
        alignment_warning_count=batch.alignment_warning_count,
        last_received_at=batch.last_received_at,
    )


def list_camera_result_statuses(
    db: Session,
    camera_ids: list[int],
    runtime_snapshots: Mapping[int, object],
    *,
    result_version_id: int | None = None,
) -> list[CameraResultStatusRead]:
    statuses: list[CameraResultStatusRead] = []
    for camera_id in camera_ids:
        batch_filters = [ResultIngestBatch.camera_id == camera_id]
        frame_filters = [FrameResult.camera_id == camera_id]
        if result_version_id is not None:
            batch_filters.append(ResultIngestBatch.analysis_result_version_id == result_version_id)
            frame_filters.append(FrameResult.analysis_result_version_id == result_version_id)

        latest_batch = db.scalar(
            select(ResultIngestBatch)
            .where(*batch_filters)
            .order_by(desc(ResultIngestBatch.last_received_at), desc(ResultIngestBatch.id))
        )
        latest_frame = db.scalar(
            select(FrameResult)
            .where(*frame_filters)
            .order_by(desc(FrameResult.absolute_timestamp), desc(FrameResult.id))
        )
        duplicate_delivery_count_total = db.scalar(
            select(func.coalesce(func.sum(ResultIngestBatch.duplicate_delivery_count), 0)).where(*batch_filters)
        )
        alignment_warning_count_total = db.scalar(
            select(func.coalesce(func.sum(ResultIngestBatch.alignment_warning_count), 0)).where(*batch_filters)
        )
        runtime_snapshot = runtime_snapshots.get(camera_id)
        version = (
            db.get(AnalysisResultVersion, latest_batch.analysis_result_version_id)
            if latest_batch is not None
            else None
        )

        statuses.append(
            CameraResultStatusRead(
                camera_id=camera_id,
                result_version_id=latest_batch.analysis_result_version_id if latest_batch else None,
                result_version_slug=version.slug if version is not None else None,
                dataset_slug=getattr(runtime_snapshot, "dataset_slug", None) or (latest_batch.dataset_slug if latest_batch else None),
                replay_state=getattr(runtime_snapshot, "replay_state", "idle"),
                publisher_active=getattr(runtime_snapshot, "publisher_active", False),
                latest_stream_session_id=latest_batch.stream_session_id if latest_batch else None,
                latest_batch_sequence=latest_batch.batch_sequence if latest_batch else None,
                last_successful_ingest_at=latest_batch.last_received_at if latest_batch else None,
                latest_frame_timestamp=latest_frame.absolute_timestamp if latest_frame else None,
                duplicate_delivery_count_total=int(duplicate_delivery_count_total or 0),
                alignment_warning_count_total=int(alignment_warning_count_total or 0),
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
    result_version_id: int | None = None,
) -> ResultOverlayRead:
    frame_filters = [
        FrameResult.camera_id == camera_id,
        FrameResult.absolute_timestamp >= start,
        FrameResult.absolute_timestamp <= end,
    ]
    if result_version_id is not None:
        frame_filters.append(FrameResult.analysis_result_version_id == result_version_id)

    frame_rows = db.scalars(
        select(FrameResult)
        .where(*frame_filters)
        .order_by(FrameResult.absolute_timestamp.asc(), FrameResult.id.asc())
    ).all()
    ...
    version = (
        db.get(AnalysisResultVersion, frame_rows[0].analysis_result_version_id)
        if frame_rows
        else None
    )
    return ResultOverlayRead(
        camera_id=camera_id,
        result_version_id=frame_rows[0].analysis_result_version_id if frame_rows else result_version_id,
        result_version_slug=version.slug if version is not None else None,
        dataset_slug=frame_rows[0].dataset_slug if frame_rows else None,
        frames=frames,
        alignment_warning_count_total=sum(1 for frame in frame_rows if frame.alignment_status == "unaligned"),
    )
```

- [ ] **Step 4: Run the tests to verify they pass**

Run:

```bash
uv run pytest tests/system/test_results_service.py -v
```

Expected:

- PASS with version-aware ingest, checksum conflicts, record-level no-op retries, alignment warnings, transactional rollback, and overlay queries covered

- [ ] **Step 5: Commit**

```bash
git add apps/api/results/schemas.py apps/api/results/service.py tests/system/test_results_service.py
git commit -m "feat: implement phase5 versioned result ingest services"
```

### Task 3: Add Protected Result APIs and Phase 5 Meta Wiring

**Files:**
- Modify: `apps/api/auth/dependencies.py`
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
        "camera_slug": "demo-01",
        "stream_session_id": stream_session_id,
        "dataset_slug": "city-demo-16",
        "dataset_started_at": "2026-03-30T08:30:00Z",
        "result_source_type": "realtime",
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


def test_result_ingest_route_requires_edge_token_and_reports_target_errors(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_EDGE_INGEST_TOKEN", "phase5-edge-token")
    client, access_token = create_system_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id = seed_result_targets()

    missing_auth = client.post(
        "/api/v1/results/ingest/batches",
        json=build_ingest_payload(camera_id, stream_session_id),
    )
    assert missing_auth.status_code == 401

    invalid_target = client.post(
        "/api/v1/results/ingest/batches",
        headers={"Authorization": "Bearer phase5-edge-token"},
        json=build_ingest_payload(camera_id, 999),
    )
    assert invalid_target.status_code == 409
    assert "Stream session 999" in invalid_target.json()["detail"]

    slug_mismatch = client.post(
        "/api/v1/results/ingest/batches",
        headers={"Authorization": "Bearer phase5-edge-token"},
        json={**build_ingest_payload(camera_id, stream_session_id), "camera_slug": "wrong-camera"},
    )
    assert slug_mismatch.status_code == 409
    assert "Camera slug" in slug_mismatch.json()["detail"]

    accepted = client.post(
        "/api/v1/results/ingest/batches",
        headers={"Authorization": "Bearer phase5-edge-token"},
        json=build_ingest_payload(camera_id, stream_session_id),
    )
    assert accepted.status_code == 202
    assert accepted.json()["status"] == "accepted"


def test_result_query_routes_require_realtime_view_permission(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_EDGE_INGEST_TOKEN", "phase5-edge-token")
    client, access_token = create_system_admin_client(monkeypatch, tmp_path)
    camera_id, stream_session_id = seed_result_targets()

    ingest = client.post(
        "/api/v1/results/ingest/batches",
        headers={"Authorization": "Bearer phase5-edge-token"},
        json=build_ingest_payload(camera_id, stream_session_id),
    )
    assert ingest.status_code == 202
    version_id = ingest.json()["result_version_id"]

    query_headers = bearer_headers(access_token)
    statuses = client.get(
        "/api/v1/results/statuses",
        headers=query_headers,
        params={"camera_ids": camera_id, "result_version_id": version_id},
    )
    assert statuses.status_code == 200
    assert statuses.json()[0]["result_version_slug"] == "realtime"

    overlay = client.get(
        f"/api/v1/results/cameras/{camera_id}/overlay",
        headers=query_headers,
        params={
            "start": "2026-03-30T08:30:00Z",
            "end": "2026-03-30T08:31:00Z",
            "result_version_id": version_id,
        },
    )
    assert overlay.status_code == 200
    assert overlay.json()["frames"][0]["tracks"][0]["track_id"] == 7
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

- FAIL because the edge-ingest dependency, `/api/v1/results/*` routes, and Phase 5 meta label do not exist yet

- [ ] **Step 3: Write the minimal implementation**

```python
# apps/api/auth/dependencies.py
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from apps.api.settings import get_settings

edge_bearer = HTTPBearer(auto_error=False)


def require_edge_ingest_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(edge_bearer),
) -> str:
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    expected = get_settings().edge_ingest_token.get_secret_value()
    if credentials.credentials != expected:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid edge ingest token")
    return credentials.credentials
```

```python
# apps/api/routes/results.py
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from apps.api.auth.dependencies import get_db, require_edge_ingest_token, require_permission
from apps.api.devices.runtime import get_ingestion_runtime_manager
from apps.api.results.schemas import (
    CameraResultStatusRead,
    ResultIngestBatchCreate,
    ResultIngestBatchRead,
    ResultOverlayRead,
)
from apps.api.results.service import (
    ResultIngestConflictError,
    ingest_result_batch,
    list_camera_result_statuses,
    query_camera_result_overlay,
)

router = APIRouter(prefix="/results", tags=["results"])


@router.post("/ingest/batches", response_model=ResultIngestBatchRead, status_code=status.HTTP_202_ACCEPTED)
def post_ingest_batch(
    payload: ResultIngestBatchCreate,
    db: Session = Depends(get_db),
    _: str = Depends(require_edge_ingest_token),
) -> ResultIngestBatchRead:
    try:
        return ingest_result_batch(db, payload)
    except ResultIngestConflictError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error


@router.get("/statuses", response_model=list[CameraResultStatusRead])
def get_result_statuses(
    camera_ids: list[int] = Query(description="Camera ids to query"),
    result_version_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("realtime:view")),
) -> list[CameraResultStatusRead]:
    runtime_manager = get_ingestion_runtime_manager()
    runtime_snapshots = {camera_id: runtime_manager.get_result_snapshot(camera_id) for camera_id in camera_ids}
    return list_camera_result_statuses(
        db,
        camera_ids,
        runtime_snapshots,
        result_version_id=result_version_id,
    )


@router.get("/cameras/{camera_id}/overlay", response_model=ResultOverlayRead)
def get_camera_overlay(
    camera_id: int,
    start: datetime,
    end: datetime,
    result_version_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("realtime:view")),
) -> ResultOverlayRead:
    return query_camera_result_overlay(
        db,
        camera_id,
        start=start,
        end=end,
        result_version_id=result_version_id,
    )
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

- PASS with edge-token ingest auth, `realtime:view` query auth, target errors, and Phase 5 meta wiring covered

- [ ] **Step 5: Commit**

```bash
git add apps/api/auth/dependencies.py apps/api/routes/results.py apps/api/main.py apps/api/routes/system.py tests/system/test_results_api.py tests/system/test_api_health.py
git commit -m "feat: add phase5 protected result APIs"
```

### Task 4: Integrate Structured Result Replay into Simulated-Edge Stream Sessions

**Files:**
- Create: `apps/api/results/publisher.py`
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
from apps.api.main import create_app
from apps.api.results.publisher import build_result_ingest_publisher
from apps.api.results.runtime import ReplayDatasetCoordinator, StructuredResultReplayer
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
    monkeypatch.setenv("CITYMOT_EDGE_INGEST_TOKEN", "phase5-edge-token")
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
                    },
                    {
                        "camera_slug": "demo-02",
                        "video_relpath": "videos/demo-02.mp4",
                        "result_relpath": "results/demo-02.jsonl",
                        "offset_ms": 400,
                        "fps": 25.0,
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    (root / "results/demo-01.jsonl").write_text(
        json.dumps(
            {
                "frame_index": 1,
                "frame_timestamp_ms": 40,
                "detections": [{"bbox": [10, 20, 30, 40], "score": 0.9, "class_id": 0}],
                "tracks": [{"track_id": 7, "bbox": [10, 20, 30, 40], "score": 0.88, "class_id": 0}],
                "track_points": [{"track_id": 7, "anchor_x": 20.0, "anchor_y": 40.0}],
                "events": [],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    (root / "results/demo-02.jsonl").write_text(
        json.dumps(
            {
                "frame_index": 10,
                "detections": [{"bbox": [12, 22, 32, 42], "score": 0.91, "class_id": 0}],
                "tracks": [{"track_id": 9, "bbox": [12, 22, 32, 42], "score": 0.89, "class_id": 0}],
                "track_points": [{"track_id": 9, "anchor_x": 22.0, "anchor_y": 42.0}],
                "events": [],
            }
        )
        + "\n",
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


def test_simulated_edge_sessions_replay_through_authenticated_ingest_api_with_shared_clock(
    configured_db,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    manifest_path = write_manifest(tmp_path / "result-dataset")
    monkeypatch.setenv("CITYMOT_RESULT_MANIFEST_PATH", str(manifest_path))
    monkeypatch.setenv("CITYMOT_RESULT_REPLAY_TICK_SECONDS", "0.01")

    def build_local_publisher(**kwargs):
        return build_result_ingest_publisher(app=create_app(), **kwargs)

    monkeypatch.setattr("apps.api.devices.runtime.build_result_ingest_publisher", build_local_publisher)

    class EndlessFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            while True:
                yield np.zeros((8, 8, 3), dtype=np.uint8)

    monkeypatch.setattr(device_adapters, "LazyDataLoader", EndlessFrameLoader)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="result-node", name="Result Node", node_type="simulated_edge")
        camera_one = Camera(slug="demo-01", name="Demo Camera 01", edge_node=edge_node, source_type="simulated_edge", source_uri="videos/demo-01.mp4")
        camera_two = Camera(slug="demo-02", name="Demo Camera 02", edge_node=edge_node, source_type="simulated_edge", source_uri="videos/demo-02.mp4")
        session.add_all([edge_node, camera_one, camera_two])
        session.commit()

        start_stream_session(session, camera_one.id)
        start_stream_session(session, camera_two.id)
        first_rows = wait_for_frame_results(camera_one.id, expected_count=1)
        second_rows = wait_for_frame_results(camera_two.id, expected_count=1)
        first_snapshot = wait_for_result_snapshot(camera_one.id, lambda current: current and current.latest_batch_sequence == 1)
        second_snapshot = wait_for_result_snapshot(camera_two.id, lambda current: current and current.latest_batch_sequence == 1)
        stop_stream_session(session, camera_one.id)
        stop_stream_session(session, camera_two.id)

        assert first_rows[0].absolute_timestamp == datetime(2026, 3, 30, 8, 0, 0, 40000, tzinfo=UTC)
        assert second_rows[0].absolute_timestamp == datetime(2026, 3, 30, 8, 0, 0, 800000, tzinfo=UTC)
        assert first_snapshot.dataset_slug == "city-demo-16"
        assert second_snapshot.dataset_slug == "city-demo-16"


def test_malformed_result_file_degrades_only_affected_channel(configured_db, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    manifest_path = write_manifest(tmp_path / "result-dataset")
    (manifest_path.parent / "results/demo-02.jsonl").write_text("{broken json}\n", encoding="utf-8")
    monkeypatch.setenv("CITYMOT_RESULT_MANIFEST_PATH", str(manifest_path))
    monkeypatch.setenv("CITYMOT_RESULT_REPLAY_TICK_SECONDS", "0.01")

    def build_local_publisher(**kwargs):
        return build_result_ingest_publisher(app=create_app(), **kwargs)

    monkeypatch.setattr("apps.api.devices.runtime.build_result_ingest_publisher", build_local_publisher)
    monkeypatch.setattr(device_adapters, "LazyDataLoader", lambda source: iter([np.zeros((8, 8, 3), dtype=np.uint8)] * 100))

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="result-node", name="Result Node", node_type="simulated_edge")
        camera_one = Camera(slug="demo-01", name="Demo Camera 01", edge_node=edge_node, source_type="simulated_edge", source_uri="videos/demo-01.mp4")
        camera_two = Camera(slug="demo-02", name="Demo Camera 02", edge_node=edge_node, source_type="simulated_edge", source_uri="videos/demo-02.mp4")
        session.add_all([edge_node, camera_one, camera_two])
        session.commit()

        start_stream_session(session, camera_one.id)
        start_stream_session(session, camera_two.id)
        good_rows = wait_for_frame_results(camera_one.id, expected_count=1)
        bad_snapshot = wait_for_result_snapshot(camera_two.id, lambda current: current and current.replay_state == "degraded")
        stop_stream_session(session, camera_one.id)
        stop_stream_session(session, camera_two.id)

        assert len(good_rows) == 1
        assert "malformed" in str(bad_snapshot.last_publish_error).lower() or "json" in str(bad_snapshot.last_publish_error).lower()


def test_out_of_order_replay_file_marks_channel_degraded_after_ingest_conflict(
    configured_db,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    manifest_path = write_manifest(tmp_path / "result-dataset")
    (manifest_path.parent / "results/demo-01.jsonl").write_text(
        "\n".join(
            [
                json.dumps({"frame_index": 1, "frame_timestamp_ms": 80, "detections": [], "tracks": [], "track_points": [], "events": []}),
                json.dumps({"frame_index": 2, "frame_timestamp_ms": 40, "detections": [], "tracks": [], "track_points": [], "events": []}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("CITYMOT_RESULT_MANIFEST_PATH", str(manifest_path))
    monkeypatch.setenv("CITYMOT_RESULT_REPLAY_TICK_SECONDS", "0.01")

    def build_local_publisher(**kwargs):
        return build_result_ingest_publisher(app=create_app(), **kwargs)

    monkeypatch.setattr("apps.api.devices.runtime.build_result_ingest_publisher", build_local_publisher)
    monkeypatch.setattr(device_adapters, "LazyDataLoader", lambda source: iter([np.zeros((8, 8, 3), dtype=np.uint8)] * 100))

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="result-node", name="Result Node", node_type="simulated_edge")
        camera = Camera(slug="demo-01", name="Demo Camera 01", edge_node=edge_node, source_type="simulated_edge", source_uri="videos/demo-01.mp4")
        session.add_all([edge_node, camera])
        session.commit()

        start_stream_session(session, camera.id)
        degraded = wait_for_result_snapshot(camera.id, lambda current: current and current.replay_state == "degraded")
        stop_stream_session(session, camera.id)

        assert "out of order" in str(degraded.last_publish_error).lower()


def test_replayer_duplicate_resend_is_idempotent_after_restart(configured_db, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    manifest_path = write_manifest(tmp_path / "result-dataset")
    publisher = build_result_ingest_publisher(app=create_app(), api_base_url="http://testserver/api/v1", edge_ingest_token="phase5-edge-token")
    coordinator = ReplayDatasetCoordinator()

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="result-node", name="Result Node", node_type="simulated_edge")
        camera = Camera(slug="demo-01", name="Demo Camera 01", edge_node=edge_node, source_type="simulated_edge", source_uri="videos/demo-01.mp4")
        stream_session = StreamSession(
            camera=camera,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"source_type": "simulated_edge", "resolved_uri": "videos/demo-01.mp4", "health_state": "healthy", "last_error": None},
        )
        session.add_all([edge_node, camera, stream_session])
        session.commit()
        camera_id = camera.id
        stream_session_id = stream_session.id

    replayer = StructuredResultReplayer(
        manifest_path=manifest_path,
        camera_id=camera_id,
        camera_slug="demo-01",
        stream_session_id=stream_session_id,
        batch_size=12,
        publisher=publisher,
        replay_tick_seconds=0.01,
        coordinator=coordinator,
    )
    duplicate = StructuredResultReplayer(
        manifest_path=manifest_path,
        camera_id=camera_id,
        camera_slug="demo-01",
        stream_session_id=stream_session_id,
        batch_size=12,
        publisher=publisher,
        replay_tick_seconds=0.01,
        coordinator=coordinator,
    )

    replayer.publish_due(datetime.now(UTC))
    duplicate_snapshot = duplicate.publish_due(datetime.now(UTC))

    with SessionLocal() as session:
        assert len(session.scalars(select(FrameResult)).all()) == 1
    assert duplicate_snapshot.latest_duplicate_delivery_count == 1
```

- [ ] **Step 2: Run the tests to verify they fail**

Run:

```bash
uv run pytest tests/system/test_result_replay_runtime.py -v
```

Expected:

- FAIL because the authenticated publisher, shared dataset pacing clock, and version-aware replay runtime do not exist yet

- [ ] **Step 3: Write the minimal implementation**

```python
# apps/api/results/publisher.py
import httpx
from fastapi import FastAPI

from apps.api.results.schemas import ResultIngestBatchCreate, ResultIngestBatchRead


class ResultPublishError(RuntimeError):
    """Raised when the authenticated ingest API rejects a replay batch."""


class ResultIngestPublisher:
    def __init__(
        self,
        *,
        api_base_url: str,
        edge_ingest_token: str,
        app: FastAPI | None = None,
    ) -> None:
        transport = httpx.ASGITransport(app=app) if app is not None else None
        self._client = httpx.Client(base_url=api_base_url, transport=transport, timeout=5.0)
        self._headers = {"Authorization": f"Bearer {edge_ingest_token}"}

    def publish_batch(self, payload: ResultIngestBatchCreate) -> ResultIngestBatchRead:
        response = self._client.post(
            "/results/ingest/batches",
            headers=self._headers,
            json=payload.model_dump(mode="json"),
        )
        if response.status_code != 202:
            raise ResultPublishError(f"ingest rejected batch: {response.status_code} {response.text}")
        return ResultIngestBatchRead.model_validate(response.json())


def build_result_ingest_publisher(
    *,
    api_base_url: str,
    edge_ingest_token: str,
    app: FastAPI | None = None,
) -> ResultIngestPublisher:
    return ResultIngestPublisher(
        api_base_url=api_base_url,
        edge_ingest_token=edge_ingest_token,
        app=app,
    )
```

```python
# apps/api/results/runtime.py
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Lock

from apps.api.results.package import (
    ReplayDatasetManifestError,
    load_replay_dataset_manifest,
    resolve_result_frame_timestamp_ms,
)
from apps.api.results.publisher import ResultIngestPublisher, ResultPublishError
from apps.api.results.schemas import (
    ResultFrameIngest,
    ResultIngestBatchCreate,
    ResultTrackIngest,
    ResultTrackPointIngest,
)


@dataclass(frozen=True)
class ResultRuntimeSnapshot:
    camera_id: int
    dataset_slug: str | None
    replay_state: str
    publisher_active: bool
    latest_batch_sequence: int | None
    latest_frame_timestamp: datetime | None
    last_successful_ingest_at: datetime | None
    latest_duplicate_delivery_count: int
    alignment_warning_count: int
    last_publish_error: str | None


class ReplayDatasetCoordinator:
    def __init__(self) -> None:
        self._lock = Lock()
        self._wall_clock_starts: dict[str, datetime] = {}
        self._refcounts: dict[str, int] = {}

    def acquire_wall_clock_start(self, dataset_slug: str) -> datetime:
        with self._lock:
            start = self._wall_clock_starts.get(dataset_slug)
            if start is None:
                start = datetime.now(UTC)
                self._wall_clock_starts[dataset_slug] = start
                self._refcounts[dataset_slug] = 0
            self._refcounts[dataset_slug] += 1
            return start

    def release(self, dataset_slug: str) -> None:
        with self._lock:
            if dataset_slug not in self._refcounts:
                return
            self._refcounts[dataset_slug] -= 1
            if self._refcounts[dataset_slug] <= 0:
                self._refcounts.pop(dataset_slug, None)
                self._wall_clock_starts.pop(dataset_slug, None)


class StructuredResultReplayer:
    def __init__(
        self,
        *,
        manifest_path: Path,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int,
        batch_size: int,
        replay_tick_seconds: float,
        publisher: ResultIngestPublisher,
        coordinator: ReplayDatasetCoordinator,
    ) -> None:
        self._camera_id = camera_id
        self._camera_slug = camera_slug
        self._stream_session_id = stream_session_id
        self._batch_size = batch_size
        self._replay_tick_seconds = replay_tick_seconds
        self._publisher = publisher
        self._manifest = load_replay_dataset_manifest(manifest_path)
        channel = self._manifest.channels_by_camera_slug.get(camera_slug)
        if channel is None:
            raise ReplayDatasetManifestError(
                f"Replay dataset '{self._manifest.dataset_slug}' has no channel for camera '{camera_slug}'"
            )
        self._channel = channel
        self._wall_clock_start = coordinator.acquire_wall_clock_start(self._manifest.dataset_slug)
        self._coordinator = coordinator
        self._batch_sequence = 1
        self._cursor = 0
        self._records = []
        for line_number, line in enumerate(channel.result_path.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            try:
                self._records.append(json.loads(line))
            except json.JSONDecodeError as error:
                raise ReplayDatasetManifestError(
                    f"Malformed JSONL in {channel.result_path} line {line_number}: {error}"
                ) from error
        self._snapshot = ResultRuntimeSnapshot(
            camera_id=camera_id,
            dataset_slug=self._manifest.dataset_slug,
            replay_state="idle",
            publisher_active=False,
            latest_batch_sequence=None,
            latest_frame_timestamp=None,
            last_successful_ingest_at=None,
            latest_duplicate_delivery_count=0,
            alignment_warning_count=0,
            last_publish_error=None,
        )

    def publish_due(self, now: datetime) -> ResultRuntimeSnapshot:
        due_frames: list[ResultFrameIngest] = []
        while self._cursor < len(self._records):
            record = self._records[self._cursor]
            source_timestamp_ms = resolve_result_frame_timestamp_ms(record, self._channel)
            due_at = self._wall_clock_start + timedelta(milliseconds=self._channel.offset_ms + source_timestamp_ms)
            if due_at > now:
                break
            due_frames.append(
                ResultFrameIngest(
                    frame_index=int(record["frame_index"]),
                    frame_timestamp_ms=source_timestamp_ms,
                    detections=list(record.get("detections", [])),
                    tracks=[ResultTrackIngest(**track) for track in record.get("tracks", [])],
                    track_points=[ResultTrackPointIngest(**point) for point in record.get("track_points", [])],
                    events=list(record.get("events", [])),
                )
            )
            self._cursor += 1
            if len(due_frames) >= self._batch_size:
                break

        if not due_frames:
            return self._snapshot

        payload = ResultIngestBatchCreate(
            camera_id=self._camera_id,
            camera_slug=self._camera_slug,
            stream_session_id=self._stream_session_id,
            dataset_slug=self._manifest.dataset_slug,
            dataset_started_at=self._manifest.dataset_start_at,
            result_source_type="realtime",
            channel_offset_ms=self._channel.offset_ms,
            batch_sequence=self._batch_sequence,
            frames=due_frames,
        )
        try:
            ack = self._publisher.publish_batch(payload)
        except (ReplayDatasetManifestError, ResultPublishError) as error:
            self._snapshot = ResultRuntimeSnapshot(
                camera_id=self._camera_id,
                dataset_slug=self._manifest.dataset_slug,
                replay_state="degraded",
                publisher_active=False,
                latest_batch_sequence=self._snapshot.latest_batch_sequence,
                latest_frame_timestamp=self._snapshot.latest_frame_timestamp,
                last_successful_ingest_at=self._snapshot.last_successful_ingest_at,
                latest_duplicate_delivery_count=self._snapshot.latest_duplicate_delivery_count,
                alignment_warning_count=self._snapshot.alignment_warning_count,
                last_publish_error=str(error),
            )
            return self._snapshot

        latest_absolute_timestamp = self._manifest.dataset_start_at + timedelta(
            milliseconds=self._channel.offset_ms + due_frames[-1].frame_timestamp_ms
        )
        self._snapshot = ResultRuntimeSnapshot(
            camera_id=self._camera_id,
            dataset_slug=self._manifest.dataset_slug,
            replay_state="running" if self._cursor < len(self._records) else "completed",
            publisher_active=self._cursor < len(self._records),
            latest_batch_sequence=self._batch_sequence,
            latest_frame_timestamp=latest_absolute_timestamp,
            last_successful_ingest_at=ack.last_received_at,
            latest_duplicate_delivery_count=ack.duplicate_delivery_count,
            alignment_warning_count=ack.alignment_warning_count,
            last_publish_error=None,
        )
        self._batch_sequence += 1
        return self._snapshot
```

```python
# apps/api/devices/runtime.py
from apps.api.results.publisher import build_result_ingest_publisher
from apps.api.results.runtime import ResultRuntimeSnapshot, StructuredResultReplayer, get_replay_dataset_coordinator


@dataclass(frozen=True)
class RuntimeSessionDescriptor:
    ...
    result_manifest_path: str
    result_replay_batch_size: int
    result_replay_tick_seconds: float
    edge_ingest_api_base_url: str
    edge_ingest_token: str
    database_url: str


class _SessionWorker:
    def __init__(self, descriptor: RuntimeSessionDescriptor) -> None:
        ...
        self._result_replayer = None
        if descriptor.normalized_source.source_type == "simulated_edge":
            publisher = build_result_ingest_publisher(
                api_base_url=descriptor.edge_ingest_api_base_url,
                edge_ingest_token=descriptor.edge_ingest_token,
            )
            self._result_replayer = StructuredResultReplayer(
                manifest_path=Path(descriptor.result_manifest_path),
                camera_id=descriptor.camera_id,
                camera_slug=descriptor.camera_slug,
                stream_session_id=descriptor.stream_session_id,
                batch_size=descriptor.result_replay_batch_size,
                replay_tick_seconds=descriptor.result_replay_tick_seconds,
                publisher=publisher,
                coordinator=get_replay_dataset_coordinator(),
            )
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
        result_replay_tick_seconds=get_settings().result_replay_tick_seconds,
        edge_ingest_api_base_url=get_settings().edge_ingest_api_base_url,
        edge_ingest_token=get_settings().edge_ingest_token.get_secret_value(),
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

- PASS with authenticated API publishing, shared-clock replay pacing, malformed-package handling, out-of-order replay degradation, isolated failure behavior, and restart-safe duplicate resend covered

- [ ] **Step 5: Commit**

```bash
git add apps/api/results/publisher.py apps/api/results/runtime.py apps/api/devices/runtime.py apps/api/devices/session_service.py tests/system/test_result_replay_runtime.py
git commit -m "feat: wire phase5 replay publisher runtime"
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

test("realtime page shows last ingest time, duplicate counters, and channel error detail", async () => {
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
            result_version_id: 1,
            result_version_slug: "realtime",
            dataset_slug: "city-demo-16",
            replay_state: "running",
            publisher_active: true,
            latest_stream_session_id: 7,
            latest_batch_sequence: 1,
            last_successful_ingest_at: "2026-03-30T08:30:02Z",
            latest_frame_timestamp: "2026-03-30T08:30:00.080000Z",
            duplicate_delivery_count_total: 3,
            alignment_warning_count_total: 1,
            latest_error: "out of order timestamps: 40 < 80",
          },
        ]);
      }
      if (url.includes("/results/cameras/1/overlay")) {
        return jsonResponse({
          camera_id: 1,
          result_version_id: 1,
          result_version_slug: "realtime",
          dataset_slug: "city-demo-16",
          alignment_warning_count_total: 1,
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
  expect(screen.getByText("Last successful ingest")).toBeInTheDocument();
  expect(screen.getByText("Duplicate deliveries")).toBeInTheDocument();
  expect(screen.getByText("3")).toBeInTheDocument();
  expect(screen.getByText("Alignment warnings")).toBeInTheDocument();
  expect(screen.getByText("Latest channel error")).toBeInTheDocument();
  expect(screen.getByText("out of order timestamps: 40 < 80")).toBeInTheDocument();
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
      return jsonResponse({
        camera_id: 0,
        result_version_id: null,
        result_version_slug: null,
        dataset_slug: null,
        alignment_warning_count_total: 0,
        frames: [],
      });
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

- FAIL because the realtime verification page, result query helpers, counter rendering, and channel-error display do not exist yet

- [ ] **Step 3: Write the minimal implementation**

```ts
// apps/web/src/realtime/types.ts
export type ResultReplayState = "idle" | "running" | "degraded" | "completed";
export type ResultAlignmentStatus = "aligned" | "unaligned";

export type CameraResultStatus = {
  camera_id: number;
  result_version_id: number | null;
  result_version_slug: string | null;
  dataset_slug: string | null;
  replay_state: ResultReplayState;
  publisher_active: boolean;
  latest_stream_session_id: number | null;
  latest_batch_sequence: number | null;
  last_successful_ingest_at: string | null;
  latest_frame_timestamp: string | null;
  duplicate_delivery_count_total: number;
  alignment_warning_count_total: number;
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
  result_version_id: number | null;
  result_version_slug: string | null;
  dataset_slug: string | null;
  alignment_warning_count_total: number;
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
  resultVersionId?: number,
) {
  const params = new URLSearchParams({ start, end });
  if (resultVersionId !== undefined) {
    params.set("result_version_id", String(resultVersionId));
  }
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

export function RealtimePage({ accessToken }: RealtimePageProps) {
  const [cameras, setCameras] = useState<Camera[]>([]);
  const [statuses, setStatuses] = useState<CameraResultStatus[]>([]);
  const [selectedCameraId, setSelectedCameraId] = useState<number | null>(null);
  const [overlay, setOverlay] = useState<ResultOverlayQuery | null>(null);
  const statusByCameraId = useMemo(
    () => new Map(statuses.map((status) => [status.camera_id, status])),
    [statuses],
  );

  useEffect(() => {
    let cancelled = false;

    async function load() {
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
    const selectedStatus = statusByCameraId.get(selectedCameraId);
    const window = buildRecentWindow();

    async function loadOverlay() {
      const nextOverlay = await queryResultOverlay(
        selectedCameraId,
        window.start,
        window.end,
        accessToken,
        selectedStatus?.result_version_id ?? undefined,
      );
      if (!cancelled) {
        setOverlay(nextOverlay);
      }
    }

    void loadOverlay();
    return () => {
      cancelled = true;
    };
  }, [selectedCameraId, accessToken, statusByCameraId]);

  return (
    <section className="page">
      <div className="page__lead">
        <div>
          <p className="page__eyebrow">Phase 5 verification</p>
          <h2 className="page__title">Structured result ingest verification</h2>
        </div>
      </div>

      <p className="page__description">
        This page validates replay state, last successful ingest time, duplicate deliveries,
        alignment warnings, per-channel error detail, and recent overlays before Phase 6 expands the realtime workspace.
      </p>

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
                  <div>Last successful ingest: {status?.last_successful_ingest_at ?? "n/a"}</div>
                  <div>Duplicate deliveries: {status?.duplicate_delivery_count_total ?? 0}</div>
                  <div>Alignment warnings: {status?.alignment_warning_count_total ?? 0}</div>
                  <div>Latest channel error: {status?.latest_error ?? "none"}</div>
                </li>
              );
            })}
          </ul>
        </section>

        <section className="devices-card">
          <h3>Recent overlay window</h3>
          <div>Dataset: {overlay?.dataset_slug ?? "No active dataset"}</div>
          <div>Version: {overlay?.result_version_slug ?? "n/a"}</div>
          <div>Warnings in range: {overlay?.alignment_warning_count_total ?? 0}</div>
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

- PASS with the Phase 5 verification surface, last-ingest rendering, duplicate counters, channel-error detail, and overlay route integration covered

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
from pathlib import Path


def test_env_template_declares_exact_system_defaults() -> None:
    lines = set(Path(".env.system.example").read_text(encoding="utf-8").splitlines())

    assert {
        "CITYMOT_RESULTS_ROOT=runtime/demo/results",
        "CITYMOT_RESULT_MANIFEST_PATH=runtime/demo/results/manifest.json",
        "CITYMOT_RESULT_REPLAY_BATCH_SIZE=12",
        "CITYMOT_RESULT_REPLAY_TICK_SECONDS=0.25",
        "CITYMOT_EDGE_INGEST_API_BASE_URL=http://127.0.0.1:8000/api/v1",
        "CITYMOT_EDGE_INGEST_TOKEN=dev-phase5-edge-token",
    } <= lines


def test_start_system_script_uses_preflight_wait_and_env_driven_flow() -> None:
    script = Path("scripts/dev/start_system.sh").read_text(encoding="utf-8")

    assert 'mkdir -p runtime/demo/results' in script


def test_readme_documents_phase_five_result_replay_workflow() -> None:
    readme = Path("README.md").read_text(encoding="utf-8")

    assert "## Phase 5 Structured Result Replay Workflow" in readme
    assert "CITYMOT_RESULT_MANIFEST_PATH=runtime/demo/results/manifest.json" in readme
    assert "CITYMOT_EDGE_INGEST_TOKEN=dev-phase5-edge-token" in readme
    assert "Open `/realtime` to verify replay dataset status, last successful ingest time, duplicate deliveries, latest channel error, and recent overlay output." in readme
    assert "curl -H \"Authorization: Bearer <access-token>\" \"http://localhost:8000/api/v1/results/statuses?camera_ids=1\"" in readme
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
CITYMOT_EDGE_INGEST_API_BASE_URL=http://127.0.0.1:8000/api/v1
CITYMOT_EDGE_INGEST_TOKEN=dev-phase5-edge-token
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
4. Keep `CITYMOT_EDGE_INGEST_API_BASE_URL=http://127.0.0.1:8000/api/v1` and `CITYMOT_EDGE_INGEST_TOKEN=dev-phase5-edge-token` aligned between the API runtime and the simulated replay publisher.
5. Start the API and web shells, then start the simulated-edge camera sessions from `/devices`.
6. Open `/realtime` to verify replay dataset status, last successful ingest time, duplicate deliveries, warning counters, latest channel error, and recent overlay output.
7. Query the protected result status API directly when needed with `curl -H "Authorization: Bearer <access-token>" "http://localhost:8000/api/v1/results/statuses?camera_ids=1"`.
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
- confirm that dataset slug, replay state, last successful ingest time, duplicate deliveries, warning counters, and recent frames appear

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
- both result query APIs may accept `result_version_id` so later phases can extend the same read contract instead of redefining it
- the `/realtime` page already exists as a Phase 5 verification surface and should be extended, not replaced
- the structured result pipeline is the only supported source for realtime overlay data
