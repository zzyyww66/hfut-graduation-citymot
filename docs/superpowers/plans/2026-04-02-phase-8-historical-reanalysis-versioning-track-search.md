# Phase 8 Historical Re-Analysis, Result Versioning, and Track Search Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the Phase 8 history-analysis workspace on top of Phase 7 by adding platform-managed offline re-analysis jobs, version-aware `/history` reads, structured track search, and a lightweight track-detail handoff.

**Architecture:** Add a dedicated analysis-job persistence and service layer that creates inactive offline result versions, then hand queued jobs to a lease-aware background worker that resolves recordings and ingests results through the existing Phase 5 boundary. Extend the Phase 7 history workspace with version selection, recent-job visibility, coverage-aware result-version/search contracts, and lightweight track-detail deep links without creating a second replay surface.

**Tech Stack:** FastAPI, SQLAlchemy, Alembic, Pydantic, pytest, React, TypeScript, Vitest

---

## Scope Contract

**Source spec:** `docs/superpowers/specs/2026-04-02-phase-8-historical-reanalysis-versioning-track-search-design.md`

**Target slice:** `Phase 8 Historical Re-Analysis, Result Versioning, and Track Search`

**Locked requirements:**

- `/history` becomes the Phase 8 history-analysis workspace, not only the Phase 7 replay console.
- Users can create offline re-analysis jobs from selected camera and time windows inside the platform.
- Analysis jobs are queued, processed, and surfaced through stable API and UI contracts.
- Successful re-analysis jobs produce new `offline_reanalysis` result versions rather than overwriting realtime results.
- `/history` can switch between realtime and offline result versions for the same historical selection.
- Structured track search works inside the current historical context and selected result version.
- A lightweight track detail page exists and can hand off back into the same `/history` replay workspace.
- The resulting contracts remain extendable for Phase 9 event-query flows and Phase 10 thesis/demo case-study flows.
- `/history` supports version-aware historical replay rather than only the implicit realtime result view.
- the delivered phase is not a script launcher, not a hidden admin tool, and not a second competing history product surface

**Locked non-goals:**

- manual script execution outside the platform as the primary re-analysis workflow
- a free-form experiment UI for detector, ReID, tracker, or threshold tuning
- cross-camera global identity association
- appearance-similarity or image-driven track retrieval
- full `track_snapshots` productization or long-term media curation workflows
- Phase 9 event-rule configuration or statistics pages
- Phase 10 algorithm-lab explanation, defense exports, or curated demo flow management
- replacing offline re-analysis with manual shell scripts as the primary product workflow
- silently falling back from an explicitly chosen offline result version to realtime
- implementing track search without result-version awareness

## File Structure

### Backend persistence and orchestration

- Create `apps/api/db/models/analysis.py`
  Responsibility: SQLAlchemy models and enums for `analysis_jobs` and `analysis_job_runs`.
- Modify `apps/api/db/models/__init__.py`
  Responsibility: export Phase 8 analysis models into the shared model registry.
- Create `alembic/versions/20260402_0012_phase8_analysis_jobs.py`
  Responsibility: create analysis-job tables and indexes.
- Modify `apps/api/settings.py`
  Responsibility: add analysis-job staging and lease settings used by the worker.
- Create `apps/api/analysis/__init__.py`
  Responsibility: status/type constants shared across schemas and services.
- Create `apps/api/analysis/schemas.py`
  Responsibility: request and response DTOs for job creation, list, detail, and run summaries.
- Create `apps/api/analysis/runner.py`
  Responsibility: pluggable offline re-analysis runner contract plus the default runner entry point.
- Create `apps/api/analysis/worker.py`
  Responsibility: recover stale leases, claim queued jobs, run the offline worker flow, and activate/deactivate result versions truthfully.
- Create `apps/api/analysis/service.py`
  Responsibility: create/list/get/process analysis jobs, manage leases and progress, and ingest offline results.

### Existing history and result boundaries

- Modify `apps/api/results/schemas.py`
  Responsibility: add result-version read DTOs reused by history and track APIs.
- Modify `apps/api/results/service.py`
  Responsibility: list selectable result versions and provide version-aware helpers reused by history/analysis.
- Modify `apps/api/history/schemas.py`
  Responsibility: extend the workspace payload and add track-search/detail DTOs.
- Modify `apps/api/history/service.py`
  Responsibility: include available result versions, selected result-version metadata, and recent job summaries in `/history/workspace`.
- Create `apps/api/history/tracks.py`
  Responsibility: search/detail queries, stable track-key encode/decode helpers, and representative-frame selection.
- Modify `apps/api/routes/history.py`
  Responsibility: expose analysis-job routes and track-search/detail routes under `/history`.

### Frontend history workspace and detail flow

- Modify `apps/web/src/history/types.ts`
  Responsibility: add result-version, analysis-job, and track-search/detail types.
- Modify `apps/web/src/history/historyApi.ts`
  Responsibility: add API calls for jobs, version-aware workspace loads, track search, and track detail.
- Create `apps/web/src/history/HistoryResultVersionPanel.tsx`
  Responsibility: version selector UI bound to the active `/history` context.
- Create `apps/web/src/history/HistoryAnalysisJobsPanel.tsx`
  Responsibility: job creation + recent job state display inside `/history`.
- Create `apps/web/src/history/HistoryTrackSearchPanel.tsx`
  Responsibility: structured search form and result list inside `/history`.
- Modify `apps/web/src/pages/HistoryPage.tsx`
  Responsibility: wire version/job/search state into the existing Phase 7 workspace.
- Create `apps/web/src/pages/HistoryTrackDetailPage.tsx`
  Responsibility: lightweight track-detail view with deep links back into `/history`.
- Modify `apps/web/src/routes.tsx`
  Responsibility: add the protected Phase 8 track-detail route under the history domain.
- Modify `apps/web/src/styles.css`
  Responsibility: add focused styles for the new Phase 8 panels and detail page.
- Modify `apps/web/src/layout/AppShell.tsx`
  Responsibility: update history section copy now that Phase 8 is real.

### Tests

- Create `tests/system/test_analysis_models.py`
  Responsibility: metadata + migration assertions for Phase 8 analysis-job persistence.
- Create `tests/system/test_analysis_api.py`
  Responsibility: create/list/detail/process analysis-job API coverage.
- Create `tests/system/test_history_tracks_api.py`
  Responsibility: version-aware track search and lightweight detail API coverage.
- Modify `tests/system/test_history_api.py`
  Responsibility: assert the Phase 8 workspace payload exposes version and recent-job data.
- Modify `tests/system/test_results_service.py`
  Responsibility: cover result-version listing helpers used by history and analysis.
- Modify `apps/web/src/pages/HistoryPage.test.tsx`
  Responsibility: assert version selector, job panel, and track search behavior.
- Create `apps/web/src/pages/HistoryTrackDetailPage.test.tsx`
  Responsibility: assert detail loading and `/history` handoff links.
- Modify `apps/web/src/App.test.tsx`
  Responsibility: cover the new protected history detail route and updated copy.

## Task 1: Add Phase 8 Persistence and Settings Foundations

**Files:**
- Create: `apps/api/db/models/analysis.py`
- Create: `alembic/versions/20260402_0012_phase8_analysis_jobs.py`
- Create: `tests/system/test_analysis_models.py`
- Modify: `apps/api/db/models/__init__.py`
- Modify: `apps/api/settings.py`

- [ ] **Step 1: Write the failing persistence tests**

```python
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from apps.api.db.base import Base
from apps.api.db.models import AnalysisJob, AnalysisJobRun
from apps.api.settings import get_settings


def test_phase_eight_analysis_tables_are_registered() -> None:
    assert AnalysisJob
    assert AnalysisJobRun
    assert {"analysis_jobs", "analysis_job_runs"} <= set(Base.metadata.tables)
    assert "target_result_version_id" in AnalysisJob.__table__.c
    assert "requested_camera_ids" in AnalysisJob.__table__.c


def test_phase_eight_migration_creates_analysis_tables(monkeypatch, tmp_path) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase8_analysis.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    get_settings.cache_clear()

    command.upgrade(Config("alembic.ini"), "head")

    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        assert "analysis_jobs" in inspector.get_table_names()
        assert "analysis_job_runs" in inspector.get_table_names()
        job_columns = {column["name"] for column in inspector.get_columns("analysis_jobs")}
        assert {
            "requested_by_user_id",
            "requested_camera_ids",
            "target_result_version_id",
            "progress_percent",
        } <= job_columns
    finally:
        engine.dispose()
        get_settings.cache_clear()
```

- [ ] **Step 2: Run the new persistence tests and confirm they fail**

Run: `uv run pytest tests/system/test_analysis_models.py -v`

Expected: FAIL with an import error such as `cannot import name 'AnalysisJob'` or with missing-table assertions.

- [ ] **Step 3: Add the models, settings, and Alembic migration**

```python
# apps/api/db/models/analysis.py
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.analysis import ANALYSIS_JOB_RUN_STATUSES, ANALYSIS_JOB_STATUSES, ANALYSIS_JOB_TYPES
from apps.api.db.base import Base

analysis_job_type_enum = Enum(
    *ANALYSIS_JOB_TYPES,
    name="analysis_job_type",
    native_enum=False,
    create_constraint=True,
    validate_strings=True,
)
analysis_job_status_enum = Enum(
    *ANALYSIS_JOB_STATUSES,
    name="analysis_job_status",
    native_enum=False,
    create_constraint=True,
    validate_strings=True,
)
analysis_job_run_status_enum = Enum(
    *ANALYSIS_JOB_RUN_STATUSES,
    name="analysis_job_run_status",
    native_enum=False,
    create_constraint=True,
    validate_strings=True,
)


class AnalysisJob(Base):
    __tablename__ = "analysis_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    requested_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    job_type: Mapped[str] = mapped_column(analysis_job_type_enum, nullable=False, index=True)
    status: Mapped[str] = mapped_column(analysis_job_status_enum, nullable=False, index=True)
    primary_camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False, index=True)
    requested_camera_ids: Mapped[list[int]] = mapped_column(JSON, nullable=False)
    requested_anchor_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    base_result_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("analysis_result_versions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    target_result_version_id: Mapped[int] = mapped_column(
        ForeignKey("analysis_result_versions.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    requested_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    progress_percent: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class AnalysisJobRun(Base):
    __tablename__ = "analysis_job_runs"
    __table_args__ = (
        UniqueConstraint("analysis_job_id", "attempt_number", name="uq_analysis_job_runs_job_attempt"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    analysis_job_id: Mapped[int] = mapped_column(ForeignKey("analysis_jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    worker_id: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(analysis_job_run_status_enum, nullable=False, index=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
```

```python
# apps/api/settings.py
analysis_jobs_root: Path = Field(default_factory=lambda: Path("runtime/history/analysis-jobs"))
analysis_job_processing_stale_seconds: int = Field(default=120, gt=0)
analysis_job_lease_seconds: int = Field(default=30, gt=0)
analysis_job_max_attempts: int = Field(default=3, gt=0)
analysis_job_max_recent: int = Field(default=5, gt=0)
analysis_track_detail_frame_limit: int = Field(default=3, gt=0)
```

```python
# apps/api/db/models/__init__.py
from apps.api.db.models.analysis import AnalysisJob, AnalysisJobRun
from apps.api.db.models.auth import AuditLog, Permission, Role, User, role_permissions, user_roles
from apps.api.db.models.devices import Camera, CameraGroup, EdgeNode, StreamSession, camera_group_members
from apps.api.db.models.history import HistoryExportAsset, HistoryExportJob
from apps.api.db.models.realtime import PlatformRuntimeEvent, PlatformRuntimeEventState, RealtimeOperatorPreference
from apps.api.db.models.recordings import RecordingSegment
from apps.api.db.models.results import (
    AnalysisResultVersion,
    FrameResult,
    ResultIngestBatch,
    TrackObservation,
    TrackPoint,
)
from apps.api.db.models.system_info import SystemInfo

__all__ = [
    "AnalysisJob",
    "AnalysisJobRun",
    "AnalysisResultVersion",
    "AuditLog",
    "Camera",
    "CameraGroup",
    "EdgeNode",
    "FrameResult",
    "HistoryExportAsset",
    "HistoryExportJob",
    "Permission",
    "PlatformRuntimeEvent",
    "PlatformRuntimeEventState",
    "RealtimeOperatorPreference",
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
# alembic/versions/20260402_0012_phase8_analysis_jobs.py
def upgrade() -> None:
    op.create_table(
        "analysis_jobs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("requested_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("job_type", sa.Enum("offline_reanalysis", name="analysis_job_type", native_enum=False), nullable=False),
        sa.Column("status", sa.Enum("queued", "processing", "succeeded", "failed", "cancelled", name="analysis_job_status", native_enum=False), nullable=False),
        sa.Column("primary_camera_id", sa.Integer(), sa.ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False),
        sa.Column("requested_camera_ids", sa.JSON(), nullable=False),
        sa.Column("requested_anchor_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("base_result_version_id", sa.Integer(), sa.ForeignKey("analysis_result_versions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("target_result_version_id", sa.Integer(), sa.ForeignKey("analysis_result_versions.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("requested_note", sa.String(length=255), nullable=True),
        sa.Column("progress_percent", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_analysis_jobs_requested_by_user_id", "analysis_jobs", ["requested_by_user_id"])
    op.create_index("ix_analysis_jobs_status", "analysis_jobs", ["status"])
    op.create_index("ix_analysis_jobs_target_result_version_id", "analysis_jobs", ["target_result_version_id"])

    op.create_table(
        "analysis_job_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("analysis_job_id", sa.Integer(), sa.ForeignKey("analysis_jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("worker_id", sa.String(length=128), nullable=False),
        sa.Column("status", sa.Enum("processing", "succeeded", "failed", "cancelled", name="analysis_job_run_status", native_enum=False), nullable=False),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("analysis_job_id", "attempt_number", name="uq_analysis_job_runs_job_attempt"),
    )
```

- [ ] **Step 4: Re-run the persistence tests**

Run: `uv run pytest tests/system/test_analysis_models.py -v`

Expected: PASS with both tests green and the new migration reaching `head`.

- [ ] **Step 5: Commit the persistence slice**

```bash
git add apps/api/db/models/analysis.py \
        apps/api/db/models/__init__.py \
        apps/api/settings.py \
        alembic/versions/20260402_0012_phase8_analysis_jobs.py \
        tests/system/test_analysis_models.py
git commit -m "feat: add phase8 analysis job persistence"
```

## Task 2: Add Job Creation, List, and Detail APIs

**Files:**
- Create: `apps/api/analysis/__init__.py`
- Create: `apps/api/analysis/schemas.py`
- Create: `apps/api/analysis/service.py`
- Create: `tests/system/test_analysis_api.py`
- Modify: `apps/api/routes/history.py`

- [ ] **Step 1: Write the failing job-API tests**

```python
from datetime import timedelta

from tests.system.test_history_api import HISTORY_ANCHOR_AT, _format_api_datetime, seed_history_window
from tests.system.test_realtime_api import build_operator_client


def test_history_analysis_job_routes_create_list_and_read_jobs(monkeypatch, tmp_path) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    base_result_version_id = seed_history_window(
        client,
        tmp_path,
        camera_id=camera_id,
        stream_session_id=stream_session_id,
    )

    create_response = client.post(
        "/api/v1/history/analysis-jobs",
        headers=headers,
        json={
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "window_start": _format_api_datetime(HISTORY_ANCHOR_AT - timedelta(seconds=6)),
            "window_end": _format_api_datetime(HISTORY_ANCHOR_AT + timedelta(seconds=6)),
            "base_result_version_id": base_result_version_id,
            "requested_note": "phase8 smoke test",
        },
    )

    assert create_response.status_code == 202
    created_job = create_response.json()
    assert created_job["status"] == "queued"
    assert created_job["job_type"] == "offline_reanalysis"
    assert created_job["target_result_version"]["source_type"] == "offline_reanalysis"

    list_response = client.get("/api/v1/history/analysis-jobs", headers=headers)
    assert list_response.status_code == 200
    assert list_response.json()[0]["id"] == created_job["id"]

    detail_response = client.get(f"/api/v1/history/analysis-jobs/{created_job['id']}", headers=headers)
    assert detail_response.status_code == 200
    assert detail_response.json()["id"] == created_job["id"]
```

- [ ] **Step 2: Run the job-API tests and confirm they fail**

Run: `uv run pytest tests/system/test_analysis_api.py::test_history_analysis_job_routes_create_list_and_read_jobs -v`

Expected: FAIL with `404 Not Found` for `/api/v1/history/analysis-jobs` or with missing-schema import errors.

- [ ] **Step 3: Implement the create/list/detail contract**

```python
# apps/api/analysis/__init__.py
ANALYSIS_JOB_TYPES = ("offline_reanalysis",)
ANALYSIS_JOB_STATUSES = ("queued", "processing", "succeeded", "failed", "cancelled")
ANALYSIS_JOB_RUN_STATUSES = ("processing", "succeeded", "failed", "cancelled")

__all__ = [
    "ANALYSIS_JOB_RUN_STATUSES",
    "ANALYSIS_JOB_STATUSES",
    "ANALYSIS_JOB_TYPES",
]
```

```python
# apps/api/analysis/schemas.py
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from apps.api.history.schemas import validate_history_window


class AnalysisResultVersionSummaryRead(BaseModel):
    id: int
    slug: str
    source_type: str
    display_name: str


class AnalysisJobCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    primary_camera_id: int
    camera_ids: list[int] = Field(min_length=1)
    anchor_at: datetime
    window_start: datetime
    window_end: datetime
    base_result_version_id: int | None = None
    requested_note: str | None = Field(default=None, max_length=255)

    @model_validator(mode="after")
    def validate_window(self) -> "AnalysisJobCreate":
        self.window_start, self.window_end = validate_history_window(self.window_start, self.window_end)
        if self.primary_camera_id not in self.camera_ids:
            raise ValueError("primary_camera_id must be included in camera_ids")
        if not self.window_start <= self.anchor_at < self.window_end:
            raise ValueError("anchor_at must fall within [window_start, window_end)")
        return self


class AnalysisJobRunRead(BaseModel):
    id: int
    attempt_number: int
    worker_id: str
    status: Literal["processing", "succeeded", "failed", "cancelled"]
    heartbeat_at: datetime | None
    failure_reason: str | None
    started_at: datetime | None
    finished_at: datetime | None


class AnalysisJobRead(BaseModel):
    id: int
    job_type: Literal["offline_reanalysis"]
    status: Literal["queued", "processing", "succeeded", "failed", "cancelled"]
    primary_camera_id: int
    camera_ids: list[int]
    anchor_at: datetime
    window_start: datetime
    window_end: datetime
    progress_percent: int
    failure_reason: str | None
    requested_note: str | None
    base_result_version_id: int | None
    target_result_version: AnalysisResultVersionSummaryRead
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    runs: list[AnalysisJobRunRead]
```

```python
# apps/api/analysis/service.py
from datetime import UTC, datetime

from sqlalchemy import asc, desc, select
from sqlalchemy.orm import Session

from apps.api.analysis.schemas import AnalysisJobCreate, AnalysisJobRead, AnalysisJobRunRead, AnalysisResultVersionSummaryRead
from apps.api.db.models import AnalysisJob, AnalysisJobRun, AnalysisResultVersion, Camera


def create_analysis_job(db: Session, *, user_id: int, payload: AnalysisJobCreate) -> AnalysisJobRead:
    camera_ids = list(dict.fromkeys(payload.camera_ids))
    existing_camera_ids = set(db.scalars(select(Camera.id).where(Camera.id.in_(camera_ids))).all())
    missing_camera_ids = [camera_id for camera_id in camera_ids if camera_id not in existing_camera_ids]
    if missing_camera_ids:
        raise ValueError(f"Camera {missing_camera_ids[0]} does not exist")

    version_slug = f"offline-reanalysis-{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}"
    target_version = AnalysisResultVersion(
        slug=version_slug,
        source_type="offline_reanalysis",
        display_name=version_slug.replace("-", " ").title(),
        is_active=False,
    )
    db.add(target_version)
    db.flush()
    job = AnalysisJob(
        requested_by_user_id=user_id,
        job_type="offline_reanalysis",
        status="queued",
        primary_camera_id=payload.primary_camera_id,
        requested_camera_ids=camera_ids,
        requested_anchor_at=payload.anchor_at,
        window_start=payload.window_start,
        window_end=payload.window_end,
        base_result_version_id=payload.base_result_version_id,
        target_result_version_id=target_version.id,
        requested_note=payload.requested_note,
        progress_percent=0,
        failure_reason=None,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return _job_to_read(db, job)


def list_analysis_jobs(db: Session, *, user_id: int, limit: int = 20) -> list[AnalysisJobRead]:
    jobs = db.scalars(
        select(AnalysisJob)
        .where(AnalysisJob.requested_by_user_id == user_id)
        .order_by(desc(AnalysisJob.created_at), desc(AnalysisJob.id))
        .limit(limit)
    ).all()
    return [_job_to_read(db, job) for job in jobs]


def get_analysis_job(db: Session, *, job_id: int, user_id: int) -> AnalysisJobRead:
    job = db.get(AnalysisJob, job_id)
    if job is None or job.requested_by_user_id != user_id:
        raise ValueError("Analysis job not found")
    return _job_to_read(db, job)


def _job_to_read(db: Session, job: AnalysisJob) -> AnalysisJobRead:
    version = db.get(AnalysisResultVersion, job.target_result_version_id)
    runs = db.scalars(
        select(AnalysisJobRun)
        .where(AnalysisJobRun.analysis_job_id == job.id)
        .order_by(asc(AnalysisJobRun.attempt_number), asc(AnalysisJobRun.id))
    ).all()
    return AnalysisJobRead(
        id=job.id,
        job_type=job.job_type,
        status=job.status,
        primary_camera_id=job.primary_camera_id,
        camera_ids=list(job.requested_camera_ids),
        anchor_at=job.requested_anchor_at,
        window_start=job.window_start,
        window_end=job.window_end,
        progress_percent=job.progress_percent,
        failure_reason=job.failure_reason,
        requested_note=job.requested_note,
        base_result_version_id=job.base_result_version_id,
        target_result_version=AnalysisResultVersionSummaryRead(
            id=version.id,
            slug=version.slug,
            source_type=version.source_type,
            display_name=version.display_name,
        ),
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        runs=[
            AnalysisJobRunRead(
                id=run.id,
                attempt_number=run.attempt_number,
                worker_id=run.worker_id,
                status=run.status,
                heartbeat_at=run.heartbeat_at,
                failure_reason=run.failure_reason,
                started_at=run.started_at,
                finished_at=run.finished_at,
            )
            for run in runs
        ],
    )
```

```python
# apps/api/routes/history.py
from apps.api.analysis.schemas import AnalysisJobCreate, AnalysisJobRead
from apps.api.analysis.service import create_analysis_job, get_analysis_job, list_analysis_jobs


@router.post("/analysis-jobs", response_model=AnalysisJobRead, status_code=status.HTTP_202_ACCEPTED)
def post_analysis_job(
    payload: AnalysisJobCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("history:view")),
) -> AnalysisJobRead:
    try:
        return create_analysis_job(db, user_id=user.id, payload=payload)
    except ValueError as error:
        raise _not_found(error) from error


@router.get("/analysis-jobs", response_model=list[AnalysisJobRead])
def get_analysis_jobs(
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("history:view")),
) -> list[AnalysisJobRead]:
    return list_analysis_jobs(db, user_id=user.id)


@router.get("/analysis-jobs/{job_id}", response_model=AnalysisJobRead)
def get_analysis_job_route(
    job_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("history:view")),
) -> AnalysisJobRead:
    try:
        return get_analysis_job(db, job_id=job_id, user_id=user.id)
    except ValueError as error:
        raise _not_found(error) from error
```

- [ ] **Step 4: Re-run the job-API test**

Run: `uv run pytest tests/system/test_analysis_api.py::test_history_analysis_job_routes_create_list_and_read_jobs -v`

Expected: PASS with a queued job returned from create/list/detail.

- [ ] **Step 5: Commit the job-API slice**

```bash
git add apps/api/analysis/__init__.py \
        apps/api/analysis/schemas.py \
        apps/api/analysis/service.py \
        apps/api/routes/history.py \
        tests/system/test_analysis_api.py
git commit -m "feat: add phase8 analysis job api"
```

## Task 3: Run Jobs in Background, Recover Stale Leases, and Extend the History Workspace With Result Versions

**Files:**
- Create: `apps/api/analysis/runner.py`
- Create: `apps/api/analysis/worker.py`
- Modify: `apps/api/analysis/service.py`
- Modify: `apps/api/results/schemas.py`
- Modify: `apps/api/results/service.py`
- Modify: `apps/api/history/schemas.py`
- Modify: `apps/api/history/service.py`
- Modify: `apps/api/routes/history.py`
- Modify: `tests/system/test_analysis_api.py`
- Modify: `tests/system/test_history_api.py`
- Modify: `tests/system/test_results_service.py`

- [ ] **Step 1: Write the failing worker, stale-recovery, and workspace-extension tests**

```python
from datetime import UTC, datetime, timedelta

from apps.api.analysis import runner as analysis_runner
from apps.api.analysis.worker import recover_stale_analysis_jobs
from apps.api.db.models import AnalysisJob, AnalysisJobRun, AnalysisResultVersion


def test_history_analysis_job_background_worker_succeeds_and_activates_result_version(
    monkeypatch,
    tmp_path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    base_result_version_id = seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    def fake_run_offline_reanalysis_job(*, camera_id: int, stream_session_id: int | None, target_result_version_id: int, **_kwargs):
        return [
            analysis_runner.ReanalysisBatch(
                camera_id=camera_id,
                camera_slug=f"camera-{camera_id}",
                stream_session_id=stream_session_id or 1,
                dataset_slug="offline-phase8",
                dataset_started_at=HISTORY_BASE,
                batch_sequence=1,
                frames=[
                    analysis_runner.ReanalysisFrameRecord(
                        frame_index=1,
                        frame_timestamp_ms=12_000,
                        detections=[],
                        tracks=[{"track_id": 88, "bbox": [1.0, 2.0, 30.0, 40.0], "score": 0.91, "class_id": 0}],
                        track_points=[{"track_id": 88, "anchor_x": 15.0, "anchor_y": 20.0}],
                        events=[],
                    )
                ],
            )
        ]

    monkeypatch.setattr(analysis_runner, "run_offline_reanalysis_job", fake_run_offline_reanalysis_job)

    create_response = client.post(
        "/api/v1/history/analysis-jobs",
        headers=headers,
        json={
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "window_start": _format_api_datetime(HISTORY_ANCHOR_AT - timedelta(seconds=6)),
            "window_end": _format_api_datetime(HISTORY_ANCHOR_AT + timedelta(seconds=6)),
            "base_result_version_id": base_result_version_id,
        },
    )
    created_job = create_response.json()
    assert created_job["status"] == "queued"

    detail_response = client.get(f"/api/v1/history/analysis-jobs/{created_job['id']}", headers=headers)
    assert detail_response.status_code == 200
    assert detail_response.json()["status"] == "succeeded"
    assert detail_response.json()["progress_percent"] == 100

    workspace_response = client.get(
        "/api/v1/history/workspace",
        headers=headers,
        params={
            "camera_ids": camera_id,
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "result_version_id": created_job["target_result_version"]["id"],
        },
    )
    assert workspace_response.status_code == 200
    assert workspace_response.json()["selected_result_version"]["id"] == created_job["target_result_version"]["id"]
    assert workspace_response.json()["selected_result_version"]["coverage_status"] == "covered"
    assert workspace_response.json()["recent_analysis_jobs"][0]["status"] == "succeeded"


def test_failed_analysis_job_keeps_target_version_unselectable(monkeypatch, tmp_path) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    base_result_version_id = seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    def fake_run_offline_reanalysis_job(**_kwargs):
        raise RuntimeError("offline worker failed")

    monkeypatch.setattr(analysis_runner, "run_offline_reanalysis_job", fake_run_offline_reanalysis_job)

    create_response = client.post(
        "/api/v1/history/analysis-jobs",
        headers=headers,
        json={
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "window_start": _format_api_datetime(HISTORY_ANCHOR_AT - timedelta(seconds=6)),
            "window_end": _format_api_datetime(HISTORY_ANCHOR_AT + timedelta(seconds=6)),
            "base_result_version_id": base_result_version_id,
        },
    )
    created_job = create_response.json()

    detail_response = client.get(f"/api/v1/history/analysis-jobs/{created_job['id']}", headers=headers)
    assert detail_response.status_code == 200
    assert detail_response.json()["status"] == "failed"
    assert detail_response.json()["failure_reason"] == "offline worker failed"

    workspace_response = client.get(
        "/api/v1/history/workspace",
        headers=headers,
        params={
            "camera_ids": camera_id,
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "result_version_id": created_job["target_result_version"]["id"],
        },
    )
    body = workspace_response.json()
    assert body["selected_result_version"]["id"] == created_job["target_result_version"]["id"]
    assert body["selected_result_version"]["is_selectable"] is False
    assert body["selected_result_version"]["coverage_status"] == "no_coverage"
    assert "failed" in " ".join(body["detail_summary"]["notes"]).lower()


def test_recover_stale_analysis_jobs_requeues_processing_runs(configured_db: str) -> None:
    del configured_db
    camera_id, stream_session_id = seed_runtime_objects()

    with SessionLocal() as session:
        target_version = AnalysisResultVersion(
            slug="offline-stale-v1",
            source_type="offline_reanalysis",
            display_name="Offline Stale V1",
            is_active=False,
        )
        session.add(target_version)
        session.flush()

        job = AnalysisJob(
            requested_by_user_id=1,
            job_type="offline_reanalysis",
            status="processing",
            primary_camera_id=camera_id,
            requested_camera_ids=[camera_id],
            requested_anchor_at=HISTORY_ANCHOR_AT,
            window_start=HISTORY_ANCHOR_AT - timedelta(seconds=5),
            window_end=HISTORY_ANCHOR_AT + timedelta(seconds=5),
            base_result_version_id=None,
            target_result_version_id=target_version.id,
            progress_percent=40,
        )
        session.add(job)
        session.flush()
        session.add(
            AnalysisJobRun(
                analysis_job_id=job.id,
                attempt_number=1,
                worker_id="worker-a",
                status="processing",
                heartbeat_at=datetime.now(UTC) - timedelta(seconds=300),
            )
        )
        session.commit()

        requeued = recover_stale_analysis_jobs(session, now=datetime.now(UTC))
        refreshed_job = session.get(AnalysisJob, job.id)

    assert requeued == 1
    assert refreshed_job is not None
    assert refreshed_job.status == "queued"
    assert refreshed_job.progress_percent == 40


def test_list_analysis_result_versions_returns_active_versions_with_coverage_status(configured_db: str) -> None:
    del configured_db
    camera_id, stream_session_id = seed_runtime_objects()

    with SessionLocal() as session:
        realtime = ingest_result_batch(session, build_payload(camera_id, stream_session_id))
        offline = ingest_result_batch(
            session,
            build_payload(
                camera_id,
                stream_session_id,
                result_source_type="offline_reanalysis",
                result_version_slug="offline-phase8-v1",
            ),
        )
        versions = list_analysis_result_versions(
            session,
            camera_id=camera_id,
            window_start=HISTORY_BASE,
            window_end=HISTORY_BASE + timedelta(seconds=30),
        )

    assert [version.id for version in versions] == [offline.result_version_id, realtime.result_version_id]
    assert versions[0].coverage_status == "covered"
    assert versions[1].slug == "realtime"
```

- [ ] **Step 2: Run the new worker and workspace tests and confirm they fail**

Run: `uv run pytest tests/system/test_analysis_api.py::test_history_analysis_job_background_worker_succeeds_and_activates_result_version tests/system/test_analysis_api.py::test_failed_analysis_job_keeps_target_version_unselectable tests/system/test_analysis_api.py::test_recover_stale_analysis_jobs_requeues_processing_runs tests/system/test_results_service.py::test_list_analysis_result_versions_returns_active_versions_with_coverage_status tests/system/test_history_api.py::test_history_workspace_returns_primary_secondary_timelines_and_anchor_marker -v`

Expected: FAIL because the create route does not schedule a background worker, stale processing jobs are never re-queued, `available_result_versions` is missing from the workspace payload, and result-version truthfulness is not implemented yet.

- [ ] **Step 3: Implement the background worker, stale recovery, and workspace/result-version extensions**

```python
# apps/api/analysis/worker.py
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.analysis import runner as analysis_runner
from apps.api.db.models import AnalysisJob, AnalysisJobRun, AnalysisResultVersion, Camera
from apps.api.db.session import SessionLocal
from apps.api.results.schemas import ResultFrameIngest, ResultIngestBatchCreate, ResultTrackIngest, ResultTrackPointIngest
from apps.api.results.service import ingest_result_batch
from apps.api.settings import get_settings


def recover_stale_analysis_jobs(db: Session, *, now: datetime | None = None) -> int:
    heartbeat_cutoff = (now or datetime.now(UTC)) - timedelta(seconds=get_settings().analysis_job_processing_stale_seconds)
    stale_runs = db.scalars(
        select(AnalysisJobRun)
        .join(AnalysisJob, AnalysisJobRun.analysis_job_id == AnalysisJob.id)
        .where(
            AnalysisJob.status == "processing",
            AnalysisJobRun.status == "processing",
            AnalysisJobRun.heartbeat_at.is_not(None),
            AnalysisJobRun.heartbeat_at < heartbeat_cutoff,
        )
    ).all()
    for run in stale_runs:
        job = db.get(AnalysisJob, run.analysis_job_id)
        if job is None:
            continue
        job.status = "queued"
        job.failure_reason = "Recovered stale worker lease"
        run.status = "failed"
        run.failure_reason = "Worker heartbeat expired"
        run.finished_at = now or datetime.now(UTC)
    db.commit()
    return len(stale_runs)


def run_analysis_job_in_background(job_id: int) -> None:
    with SessionLocal() as db:
        recover_stale_analysis_jobs(db)

        job = db.get(AnalysisJob, job_id)
        if job is None or job.status != "queued":
            return

        now = datetime.now(UTC)
        run = AnalysisJobRun(
            analysis_job_id=job.id,
            attempt_number=1 + len(db.scalars(select(AnalysisJobRun).where(AnalysisJobRun.analysis_job_id == job.id)).all()),
            worker_id="phase8-background-worker",
            status="processing",
            heartbeat_at=now,
            started_at=now,
        )
        job.status = "processing"
        job.started_at = job.started_at or now
        job.updated_at = now
        db.add(run)
        db.commit()

        target_version = db.get(AnalysisResultVersion, job.target_result_version_id)
        try:
            total_cameras = len(job.requested_camera_ids)
            for index, camera_id in enumerate(job.requested_camera_ids, start=1):
                camera = db.get(Camera, camera_id)
                if camera is None:
                    raise RuntimeError(f"Camera {camera_id} does not exist")

                batches = analysis_runner.run_offline_reanalysis_job(
                    db=db,
                    camera_id=camera.id,
                    camera_slug=camera.slug,
                    stream_session_id=None,
                    window_start=job.window_start,
                    window_end=job.window_end,
                    target_result_version_id=job.target_result_version_id,
                )
                for batch in batches:
                    ingest_result_batch(
                        db,
                        ResultIngestBatchCreate(
                            camera_id=batch.camera_id,
                            camera_slug=batch.camera_slug,
                            stream_session_id=batch.stream_session_id,
                            dataset_slug=batch.dataset_slug,
                            dataset_started_at=batch.dataset_started_at,
                            result_source_type="offline_reanalysis",
                            result_version_slug=target_version.slug,
                            batch_sequence=batch.batch_sequence,
                            frames=[
                                ResultFrameIngest(
                                    frame_index=frame.frame_index,
                                    frame_timestamp_ms=frame.frame_timestamp_ms,
                                    detections=frame.detections,
                                    tracks=[ResultTrackIngest(**track) for track in frame.tracks],
                                    track_points=[ResultTrackPointIngest(**point) for point in frame.track_points],
                                    events=frame.events,
                                )
                                for frame in batch.frames
                            ],
                        ),
                    )
                job.progress_percent = int(index / total_cameras * 100)
                job.updated_at = datetime.now(UTC)
                run.heartbeat_at = job.updated_at
                db.commit()

            target_version.is_active = True
            job.status = "succeeded"
            job.progress_percent = 100
            job.finished_at = datetime.now(UTC)
            run.status = "succeeded"
            run.heartbeat_at = job.finished_at
            run.finished_at = job.finished_at
        except Exception as error:
            if target_version is not None:
                target_version.is_active = False
            job.status = "failed"
            job.failure_reason = str(error)
            job.finished_at = datetime.now(UTC)
            run.status = "failed"
            run.failure_reason = str(error)
            run.heartbeat_at = job.finished_at
            run.finished_at = job.finished_at
        finally:
            job.updated_at = datetime.now(UTC)
            db.commit()
```

```python
# apps/api/results/schemas.py
from typing import Literal


class AnalysisResultVersionRead(BaseModel):
    id: int
    slug: str
    source_type: str
    display_name: str
    is_active: bool
    coverage_status: Literal["covered", "no_coverage"]
    created_at: datetime
```

```python
# apps/api/results/service.py
def list_analysis_result_versions(
    db: Session,
    *,
    camera_id: int,
    window_start: datetime,
    window_end: datetime,
    include_selected_version_id: int | None = None,
) -> list[AnalysisResultVersionRead]:
    rows = db.execute(
        select(
            AnalysisResultVersion,
            func.count(FrameResult.id).label("frame_count"),
        )
        .outerjoin(
            FrameResult,
            (FrameResult.analysis_result_version_id == AnalysisResultVersion.id)
            & (FrameResult.camera_id == camera_id)
            & (FrameResult.absolute_timestamp >= window_start)
            & (FrameResult.absolute_timestamp < window_end),
        )
        .where(
            (AnalysisResultVersion.is_active.is_(True))
            | (AnalysisResultVersion.id == include_selected_version_id)
        )
        .group_by(AnalysisResultVersion.id)
        .order_by(
            desc(case((AnalysisResultVersion.source_type == "offline_reanalysis", 1), else_=0)),
            desc(AnalysisResultVersion.created_at),
            desc(AnalysisResultVersion.id),
        )
    ).all()
    return [
        AnalysisResultVersionRead(
            id=version.id,
            slug=version.slug,
            source_type=version.source_type,
            display_name=version.display_name,
            is_active=version.is_active,
            coverage_status="covered" if frame_count else "no_coverage",
            created_at=version.created_at,
        )
        for version, frame_count in rows
    ]
```

```python
# apps/api/history/schemas.py
class HistoryResultVersionOptionRead(BaseModel):
    id: int
    slug: str
    source_type: str
    display_name: str
    coverage_status: Literal["covered", "no_coverage"]
    is_selectable: bool
    selected: bool


class HistoryAnalysisJobSummaryRead(BaseModel):
    id: int
    status: str
    progress_percent: int
    primary_camera_id: int
    target_result_version_id: int
    target_result_version_slug: str
    created_at: datetime
    updated_at: datetime


class HistoryWorkspaceSnapshotRead(BaseModel):
    selection: HistorySelectionRead
    available_cameras: list[HistoryCameraOptionRead]
    available_result_versions: list[HistoryResultVersionOptionRead]
    selected_result_version: HistoryResultVersionOptionRead | None
    recent_analysis_jobs: list[HistoryAnalysisJobSummaryRead]
    primary_channel: HistoryWorkspaceChannelRead
    secondary_channels: list[HistoryWorkspaceChannelRead]
    detail_summary: HistoryWorkspaceDetailSummaryRead
    timelines: list[HistoryTimelineRead]
    overlays: list[ResultOverlayRead]
    media: list[HistoryMediaDescriptorRead]
    export_capabilities: dict[str, bool]
    analysis_job_capabilities: dict[str, bool]
    track_search_capabilities: dict[str, bool]
    server_time: datetime
```

```python
# apps/api/history/service.py
from apps.api.analysis.service import list_analysis_jobs
from apps.api.results.service import list_analysis_result_versions


selected_version_id = result_version_id if result_version_id is not None else (
    None if primary_overlay is None else primary_overlay.result_version_id
)
version_rows = list_analysis_result_versions(
    db,
    camera_id=primary_camera.id,
    window_start=window_start,
    window_end=window_end,
    include_selected_version_id=selected_version_id,
)
available_versions = [
    HistoryResultVersionOptionRead(
        id=version.id,
        slug=version.slug,
        source_type=version.source_type,
        display_name=version.display_name,
        coverage_status=version.coverage_status,
        is_selectable=version.is_active and version.coverage_status == "covered",
        selected=version.id == selected_version_id,
    )
    for version in version_rows
]
selected_version = next((version for version in available_versions if version.selected), None)
if result_version_id is not None and selected_version is None:
    raise ValueError(f"Requested history result version {result_version_id} does not exist")

detail_notes = list(detail_notes)
if selected_version is not None and selected_version.coverage_status == "no_coverage":
    detail_notes.append(f"Selected result version '{selected_version.slug}' has no coverage for this window.")
if selected_version is not None and not selected_version.is_selectable:
    detail_notes.append(f"Selected result version '{selected_version.slug}' is not complete yet.")
```

```python
# apps/api/routes/history.py
from fastapi import BackgroundTasks

from apps.api.analysis.service import get_analysis_job
from apps.api.analysis.worker import run_analysis_job_in_background


@router.post("/analysis-jobs", response_model=AnalysisJobRead, status_code=status.HTTP_202_ACCEPTED)
def post_analysis_job(
    payload: AnalysisJobCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("history:view")),
) -> AnalysisJobRead:
    try:
        created = create_analysis_job(db, user_id=user.id, payload=payload)
        background_tasks.add_task(run_analysis_job_in_background, created.id)
        return created
    except ValueError as error:
        raise _not_found(error) from error


@router.get("/analysis-jobs/{job_id}", response_model=AnalysisJobRead)
def get_analysis_job_route(
    job_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("history:view")),
) -> AnalysisJobRead:
    try:
        return get_analysis_job(db, job_id=job_id, user_id=user.id)
    except ValueError as error:
        raise _not_found(error) from error
```

- [ ] **Step 4: Re-run the worker and workspace tests**

Run: `uv run pytest tests/system/test_analysis_api.py::test_history_analysis_job_background_worker_succeeds_and_activates_result_version tests/system/test_analysis_api.py::test_failed_analysis_job_keeps_target_version_unselectable tests/system/test_analysis_api.py::test_recover_stale_analysis_jobs_requeues_processing_runs tests/system/test_results_service.py::test_list_analysis_result_versions_returns_active_versions_with_coverage_status tests/system/test_history_api.py::test_history_workspace_returns_primary_secondary_timelines_and_anchor_marker -v`

Expected: PASS with the create route returning `queued`, the background worker settling the job to `succeeded` or `failed`, stale runs being re-queued, and the history workspace exposing version-aware truthfulness without silently falling back to realtime.

- [ ] **Step 5: Commit the worker and workspace slice**

```bash
git add apps/api/analysis/runner.py \
        apps/api/analysis/worker.py \
        apps/api/analysis/service.py \
        apps/api/results/schemas.py \
        apps/api/results/service.py \
        apps/api/history/schemas.py \
        apps/api/history/service.py \
        apps/api/routes/history.py \
        tests/system/test_analysis_api.py \
        tests/system/test_history_api.py \
        tests/system/test_results_service.py
git commit -m "feat: add phase8 offline analysis processing"
```

## Task 4: Add Track Search and Lightweight Track Detail APIs

**Files:**
- Create: `apps/api/history/tracks.py`
- Create: `tests/system/test_history_tracks_api.py`
- Modify: `apps/api/history/schemas.py`
- Modify: `apps/api/routes/history.py`

- [ ] **Step 1: Write the failing track-search and detail API tests**

```python
from apps.api.db.session import SessionLocal
from apps.api.results.service import ensure_analysis_result_version, ingest_result_batch
from apps.api.results.schemas import ResultFrameIngest, ResultIngestBatchCreate, ResultTrackPointIngest, ResultTrackIngest


def test_history_track_search_filters_by_result_version_and_min_duration(monkeypatch, tmp_path) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    with SessionLocal() as session:
        ingest_result_batch(
            session,
            ResultIngestBatchCreate(
                camera_id=camera_id,
                camera_slug=f"camera-{camera_id}",
                stream_session_id=stream_session_id,
                dataset_slug="offline-phase8",
                dataset_started_at=HISTORY_BASE,
                result_source_type="offline_reanalysis",
                result_version_slug="offline-phase8-search",
                batch_sequence=1,
                frames=[
                    ResultFrameIngest(
                        frame_index=1,
                        frame_timestamp_ms=11_000,
                        detections=[],
                        tracks=[ResultTrackIngest(track_id=17, bbox=[10, 10, 30, 40], score=0.9, class_id=0)],
                        track_points=[ResultTrackPointIngest(track_id=17, anchor_x=20, anchor_y=25)],
                        events=[],
                    ),
                    ResultFrameIngest(
                        frame_index=2,
                        frame_timestamp_ms=15_000,
                        detections=[],
                        tracks=[ResultTrackIngest(track_id=17, bbox=[12, 12, 32, 42], score=0.88, class_id=0)],
                        track_points=[ResultTrackPointIngest(track_id=17, anchor_x=22, anchor_y=27)],
                        events=[],
                    ),
                ],
            ),
        )

    versions = client.get("/api/v1/history/workspace", headers=headers, params={"camera_ids": camera_id}).json()["available_result_versions"]
    offline_version_id = next(version["id"] for version in versions if version["slug"] == "offline-phase8-search")

    response = client.get(
        "/api/v1/history/tracks/search",
        headers=headers,
        params={
            "camera_ids": camera_id,
            "window_start": _format_api_datetime(HISTORY_BASE),
            "window_end": _format_api_datetime(HISTORY_BASE + timedelta(seconds=30)),
            "result_version_id": offline_version_id,
            "min_duration_seconds": 1,
            "limit": 20,
            "offset": 0,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["coverage_state"] == "covered"
    assert body["items"][0]["track_id"] == 17
    assert body["items"][0]["result_version_id"] == offline_version_id
    assert body["items"][0]["duration_seconds"] >= 4


def test_history_track_detail_returns_representative_frames_and_history_handoff(monkeypatch, tmp_path) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    result_version_id = seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    search_response = client.get(
        "/api/v1/history/tracks/search",
        headers=headers,
        params={
            "camera_ids": camera_id,
            "window_start": _format_api_datetime(HISTORY_BASE),
            "window_end": _format_api_datetime(HISTORY_BASE + timedelta(seconds=30)),
            "result_version_id": result_version_id,
        },
    )
    track_key = search_response.json()["items"][0]["track_key"]

    detail_response = client.get(f"/api/v1/history/tracks/{track_key}", headers=headers)
    assert detail_response.status_code == 200
    assert len(detail_response.json()["representative_frames"]) == 3
    assert detail_response.json()["history_handoff"]["camera_id"] == camera_id
    assert detail_response.json()["history_handoff"]["result_version_id"] == result_version_id


def test_history_track_search_distinguishes_no_coverage_from_no_matches(monkeypatch, tmp_path) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    with SessionLocal() as session:
        offline = ensure_analysis_result_version(
            session,
            source_type="offline_reanalysis",
            result_version_slug="offline-phase8-empty",
        )
        offline.is_active = True
        session.commit()

    response = client.get(
        "/api/v1/history/tracks/search",
        headers=headers,
        params={
            "camera_ids": camera_id,
            "window_start": _format_api_datetime(HISTORY_BASE),
            "window_end": _format_api_datetime(HISTORY_BASE + timedelta(seconds=30)),
            "result_version_id": offline.id,
            "limit": 20,
            "offset": 0,
        },
    )

    assert response.status_code == 200
    assert response.json()["coverage_state"] == "no_coverage"
    assert response.json()["items"] == []
```

- [ ] **Step 2: Run the track-search tests and confirm they fail**

Run: `uv run pytest tests/system/test_history_tracks_api.py -v`

Expected: FAIL with `404 Not Found` for `/api/v1/history/tracks/search` and `/api/v1/history/tracks/{track_key}`.

- [ ] **Step 3: Implement track search, stable keys, and lightweight detail**

```python
# apps/api/history/tracks.py
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import asc, desc, func, select
from sqlalchemy.orm import Session

from apps.api.db.models import AnalysisResultVersion, FrameResult, TrackObservation
from apps.api.history.schemas import (
    HistoryTrackDetailRead,
    HistoryTrackHandoffRead,
    HistoryTrackRepresentativeFrameRead,
    HistoryTrackSearchItemRead,
    HistoryTrackSearchRead,
)


@dataclass(frozen=True)
class TrackIdentity:
    result_version_id: int
    camera_id: int
    stream_session_id: int
    track_id: int


def encode_track_key(identity: TrackIdentity) -> str:
    return f"{identity.result_version_id}:{identity.camera_id}:{identity.stream_session_id}:{identity.track_id}"


def decode_track_key(track_key: str) -> TrackIdentity:
    try:
        version_id, camera_id, stream_session_id, track_id = [int(token) for token in track_key.split(":")]
    except (TypeError, ValueError):
        raise ValueError("Track key is invalid")
    return TrackIdentity(
        result_version_id=version_id,
        camera_id=camera_id,
        stream_session_id=stream_session_id,
        track_id=track_id,
    )


def search_history_tracks(
    db: Session,
    *,
    camera_ids: list[int],
    window_start: datetime,
    window_end: datetime,
    result_version_id: int,
    min_duration_seconds: float,
    summary_state: str | None,
    limit: int,
    offset: int,
) -> HistoryTrackSearchRead:
    coverage_exists = (
        db.scalar(
            select(func.count(FrameResult.id))
            .where(
                FrameResult.camera_id.in_(camera_ids),
                FrameResult.absolute_timestamp >= window_start,
                FrameResult.absolute_timestamp <= window_end,
                FrameResult.analysis_result_version_id == result_version_id,
            )
        )
        or 0
    )
    if coverage_exists == 0:
        return HistoryTrackSearchRead(items=[], total=0, coverage_state="no_coverage")

    rows = db.execute(
        select(
            FrameResult.analysis_result_version_id,
            FrameResult.camera_id,
            FrameResult.stream_session_id,
            TrackObservation.track_id,
            func.min(FrameResult.absolute_timestamp),
            func.max(FrameResult.absolute_timestamp),
            func.count(TrackObservation.id),
            func.max(TrackObservation.score),
        )
        .join(TrackObservation, TrackObservation.frame_result_id == FrameResult.id)
        .where(
            FrameResult.camera_id.in_(camera_ids),
            FrameResult.absolute_timestamp >= window_start,
            FrameResult.absolute_timestamp <= window_end,
            True if result_version_id is None else FrameResult.analysis_result_version_id == result_version_id,
        )
        .group_by(
            FrameResult.analysis_result_version_id,
            FrameResult.camera_id,
            FrameResult.stream_session_id,
            TrackObservation.track_id,
        )
        .order_by(desc(func.max(FrameResult.absolute_timestamp)))
    ).all()

    items: list[HistoryTrackSearchItemRead] = []
    for version_id, camera_id, stream_session_id, track_id, start_at, end_at, observation_count, max_score in rows:
        duration_seconds = max((_normalize_utc(end_at) - _normalize_utc(start_at)).total_seconds(), 0.0)
        if duration_seconds < min_duration_seconds:
            continue
        version = db.get(AnalysisResultVersion, version_id)
        identity = TrackIdentity(
            result_version_id=version_id,
            camera_id=camera_id,
            stream_session_id=stream_session_id,
            track_id=track_id,
        )
        items.append(
            HistoryTrackSearchItemRead(
                track_key=encode_track_key(identity),
                camera_id=camera_id,
                stream_session_id=stream_session_id,
                track_id=track_id,
                result_version_id=version_id,
                result_version_slug=None if version is None else version.slug,
                start_timestamp=_normalize_utc(start_at),
                end_timestamp=_normalize_utc(end_at),
                duration_seconds=duration_seconds,
                observation_count=int(observation_count or 0),
                state_summary="tracked",
                max_score=float(max_score or 0.0),
            )
        )
    if summary_state is not None:
        items = [item for item in items if item.state_summary == summary_state]
    paged_items = items[offset : offset + limit]
    return HistoryTrackSearchRead(items=paged_items, total=len(items), coverage_state="covered")
```

```python
# apps/api/history/schemas.py
class HistoryTrackSearchItemRead(BaseModel):
    track_key: str
    camera_id: int
    stream_session_id: int
    track_id: int
    result_version_id: int
    result_version_slug: str | None
    start_timestamp: datetime
    end_timestamp: datetime
    duration_seconds: float
    observation_count: int
    state_summary: str
    max_score: float


class HistoryTrackSearchRead(BaseModel):
    items: list[HistoryTrackSearchItemRead]
    total: int
    coverage_state: Literal["covered", "no_coverage"]


class HistoryTrackRepresentativeFrameRead(BaseModel):
    absolute_timestamp: datetime
    bbox: list[float]
    score: float
    alignment_status: str


class HistoryTrackHandoffRead(BaseModel):
    camera_id: int
    anchor_at: datetime
    result_version_id: int
    track_key: str


class HistoryTrackDetailRead(BaseModel):
    track_key: str
    camera_id: int
    stream_session_id: int
    track_id: int
    result_version_id: int
    result_version_slug: str | None
    start_timestamp: datetime
    end_timestamp: datetime
    duration_seconds: float
    observation_count: int
    state_summary: str
    representative_frames: list[HistoryTrackRepresentativeFrameRead]
    history_handoff: HistoryTrackHandoffRead
```

```python
# apps/api/routes/history.py
from apps.api.history.tracks import get_history_track_detail, search_history_tracks


@router.get("/tracks/search", response_model=HistoryTrackSearchRead)
def get_history_track_search(
    camera_ids: list[int] = Query(...),
    window_start: datetime = Query(...),
    window_end: datetime = Query(...),
    result_version_id: int = Query(...),
    min_duration_seconds: float = Query(default=0.0, ge=0.0),
    summary_state: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("history:view")),
) -> HistoryTrackSearchRead:
    return search_history_tracks(
        db,
        camera_ids=camera_ids,
        window_start=window_start,
        window_end=window_end,
        result_version_id=result_version_id,
        min_duration_seconds=min_duration_seconds,
        summary_state=summary_state,
        limit=limit,
        offset=offset,
    )


@router.get("/tracks/{track_key}", response_model=HistoryTrackDetailRead)
def get_history_track_detail_route(
    track_key: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("history:view")),
) -> HistoryTrackDetailRead:
    try:
        return get_history_track_detail(db, track_key=track_key)
    except ValueError as error:
        raise _not_found(error) from error
```

- [ ] **Step 4: Re-run the track-search tests**

Run: `uv run pytest tests/system/test_history_tracks_api.py -v`

Expected: PASS with version-aware search results and a detail response containing representative frames plus a `/history` handoff payload.

- [ ] **Step 5: Commit the track-query slice**

```bash
git add apps/api/history/tracks.py \
        apps/api/history/schemas.py \
        apps/api/routes/history.py \
        tests/system/test_history_tracks_api.py
git commit -m "feat: add phase8 history track search"
```

## Task 5: Extend the `/history` Frontend With Version, Job, and Search Panels

**Files:**
- Create: `apps/web/src/history/HistoryResultVersionPanel.tsx`
- Create: `apps/web/src/history/HistoryAnalysisJobsPanel.tsx`
- Create: `apps/web/src/history/HistoryTrackSearchPanel.tsx`
- Modify: `apps/web/src/history/types.ts`
- Modify: `apps/web/src/history/historyApi.ts`
- Modify: `apps/web/src/pages/HistoryPage.tsx`
- Modify: `apps/web/src/pages/HistoryPage.test.tsx`
- Modify: `apps/web/src/styles.css`

- [ ] **Step 1: Write the failing Phase 8 history-page tests**

```tsx
test("renders available result versions and refetches the workspace when a new version is selected", async () => {
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(
    jsonResponse(
      createHistoryWorkspace({
        available_result_versions: [
          { id: 1, slug: "realtime", source_type: "realtime", display_name: "Realtime", coverage_status: "covered", is_selectable: true, selected: true },
          { id: 2, slug: "offline-phase8-v1", source_type: "offline_reanalysis", display_name: "Offline Phase8 V1", coverage_status: "covered", is_selectable: true, selected: false },
        ],
        selected_result_version: { id: 1, slug: "realtime", source_type: "realtime", display_name: "Realtime", coverage_status: "covered", is_selectable: true, selected: true },
        recent_analysis_jobs: [],
        analysis_job_capabilities: { create: true, poll: true },
        track_search_capabilities: { search: true, detail: true },
      }),
    ),
  );
  fetchMock.mockResolvedValueOnce(
    jsonResponse(
      createHistoryWorkspace({
        selection: { ...createHistoryWorkspace().selection, result_version_id: 2 },
        detail_summary: { ...createHistoryWorkspace().detail_summary, result_version_id: 2, result_version_slug: "offline-phase8-v1" },
        available_result_versions: [
          { id: 1, slug: "realtime", source_type: "realtime", display_name: "Realtime", coverage_status: "covered", is_selectable: true, selected: false },
          { id: 2, slug: "offline-phase8-v1", source_type: "offline_reanalysis", display_name: "Offline Phase8 V1", coverage_status: "covered", is_selectable: true, selected: true },
        ],
        selected_result_version: { id: 2, slug: "offline-phase8-v1", source_type: "offline_reanalysis", display_name: "Offline Phase8 V1", coverage_status: "covered", is_selectable: true, selected: true },
        recent_analysis_jobs: [],
        analysis_job_capabilities: { create: true, poll: true },
        track_search_capabilities: { search: true, detail: true },
      }),
    ),
  );
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  fireEvent.change(await screen.findByLabelText("Result version"), {
    target: { value: "2" },
  });

  await waitFor(() => {
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining("result_version_id=2"),
      expect.any(Object),
    );
  });
});


test("creates an analysis job and renders recent job state in the history sidebar", async () => {
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(
    jsonResponse(
      createHistoryWorkspace({
        available_result_versions: [
          { id: 1, slug: "realtime", source_type: "realtime", display_name: "Realtime", coverage_status: "covered", is_selectable: true, selected: true },
        ],
        selected_result_version: { id: 1, slug: "realtime", source_type: "realtime", display_name: "Realtime", coverage_status: "covered", is_selectable: true, selected: true },
        recent_analysis_jobs: [],
        analysis_job_capabilities: { create: true, poll: true },
        track_search_capabilities: { search: true, detail: true },
      }),
    ),
  );
  fetchMock.mockResolvedValueOnce(
    jsonResponse({
      id: 41,
      job_type: "offline_reanalysis",
      status: "queued",
      primary_camera_id: 101,
      camera_ids: [101],
      anchor_at: DEFAULT_ANCHOR,
      window_start: WINDOW_START,
      window_end: WINDOW_END,
      progress_percent: 0,
      failure_reason: null,
      requested_note: null,
      base_result_version_id: 1,
      target_result_version: { id: 2, slug: "offline-phase8-v1", source_type: "offline_reanalysis", display_name: "Offline Phase8 V1" },
      created_at: DEFAULT_ANCHOR,
      started_at: null,
      finished_at: null,
      runs: [],
    }),
  );
  fetchMock.mockResolvedValueOnce(
    jsonResponse({
      id: 41,
      job_type: "offline_reanalysis",
      status: "succeeded",
      primary_camera_id: 101,
      camera_ids: [101],
      anchor_at: DEFAULT_ANCHOR,
      window_start: WINDOW_START,
      window_end: WINDOW_END,
      progress_percent: 100,
      failure_reason: null,
      requested_note: null,
      base_result_version_id: 1,
      target_result_version: { id: 2, slug: "offline-phase8-v1", source_type: "offline_reanalysis", display_name: "Offline Phase8 V1" },
      created_at: DEFAULT_ANCHOR,
      started_at: DEFAULT_ANCHOR,
      finished_at: SHIFTED_ANCHOR,
      runs: [],
    }),
  );
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  fireEvent.click(await screen.findByRole("button", { name: "Run offline re-analysis" }));

  expect(await screen.findByText("succeeded")).toBeInTheDocument();
});


test("submits a structured track search and renders result links", async () => {
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(
    jsonResponse(
      createHistoryWorkspace({
        selection: { ...createHistoryWorkspace().selection, result_version_id: 2 },
        detail_summary: { ...createHistoryWorkspace().detail_summary, result_version_id: 2, result_version_slug: "offline-phase8-v1" },
        available_result_versions: [
          { id: 1, slug: "realtime", source_type: "realtime", display_name: "Realtime", coverage_status: "covered", is_selectable: true, selected: false },
          { id: 2, slug: "offline-phase8-v1", source_type: "offline_reanalysis", display_name: "Offline Phase8 V1", coverage_status: "covered", is_selectable: true, selected: true },
        ],
        selected_result_version: { id: 2, slug: "offline-phase8-v1", source_type: "offline_reanalysis", display_name: "Offline Phase8 V1", coverage_status: "covered", is_selectable: true, selected: true },
        recent_analysis_jobs: [],
        analysis_job_capabilities: { create: true, poll: true },
        track_search_capabilities: { search: true, detail: true },
      }),
    ),
  );
  fetchMock.mockResolvedValueOnce(
    jsonResponse({
      coverage_state: "covered",
      items: [
        {
          track_key: "2:101:1:17",
          camera_id: 101,
          stream_session_id: 1,
          track_id: 17,
          result_version_id: 2,
          result_version_slug: "offline-phase8-v1",
          start_timestamp: DEFAULT_ANCHOR,
          end_timestamp: SHIFTED_ANCHOR,
          duration_seconds: 6,
          observation_count: 3,
          state_summary: "tracked",
          max_score: 0.93,
        },
      ],
      total: 1,
    }),
  );
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  fireEvent.click(await screen.findByRole("button", { name: "Search tracks" }));

  expect(await screen.findByRole("link", { name: /Track 17/i })).toBeInTheDocument();
});
```

- [ ] **Step 2: Run the history-page tests and confirm they fail**

Run: `npm test -- --run src/pages/HistoryPage.test.tsx`

Expected: FAIL because the workspace type lacks Phase 8 fields, the page has no version selector, no job-create flow, and no track-search panel.

- [ ] **Step 3: Implement the Phase 8 history workspace UI**

```ts
// apps/web/src/history/types.ts
export type HistoryResultVersionOption = {
  id: number;
  slug: string;
  source_type: "realtime" | "offline_reanalysis";
  display_name: string;
  coverage_status: "covered" | "no_coverage";
  is_selectable: boolean;
  selected: boolean;
};

export type HistoryAnalysisJobSummary = {
  id: number;
  status: "queued" | "processing" | "succeeded" | "failed" | "cancelled";
  progress_percent: number;
  primary_camera_id: number;
  target_result_version_id: number;
  target_result_version_slug: string;
  created_at: string;
  updated_at: string;
};

export type HistoryAnalysisJob = {
  id: number;
  job_type: "offline_reanalysis";
  status: "queued" | "processing" | "succeeded" | "failed" | "cancelled";
  primary_camera_id: number;
  camera_ids: number[];
  anchor_at: string;
  window_start: string;
  window_end: string;
  progress_percent: number;
  failure_reason: string | null;
  requested_note: string | null;
  base_result_version_id: number | null;
  target_result_version: {
    id: number;
    slug: string;
    source_type: "realtime" | "offline_reanalysis";
    display_name: string;
  };
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  runs: Array<{
    id: number;
    attempt_number: number;
    worker_id: string;
    status: "processing" | "succeeded" | "failed" | "cancelled";
    heartbeat_at: string | null;
    failure_reason: string | null;
    started_at: string | null;
    finished_at: string | null;
  }>;
};

export type HistoryAnalysisJobCreateRequest = {
  primary_camera_id: number;
  camera_ids: number[];
  anchor_at: string;
  window_start: string;
  window_end: string;
  base_result_version_id: number | null;
  requested_note?: string | null;
};

export type HistoryTrackSearchItem = {
  track_key: string;
  camera_id: number;
  stream_session_id: number;
  track_id: number;
  result_version_id: number;
  result_version_slug: string | null;
  start_timestamp: string;
  end_timestamp: string;
  duration_seconds: number;
  observation_count: number;
  state_summary: string;
  max_score: number;
};

export type HistoryTrackSearchResponse = {
  items: HistoryTrackSearchItem[];
  total: number;
  coverage_state: "covered" | "no_coverage";
};

export type HistoryTrackSearchRequest = {
  cameraIds: number[];
  windowStart: string;
  windowEnd: string;
  resultVersionId: number;
  minDurationSeconds: number;
  summaryState?: string;
  limit: number;
  offset: number;
};

export type HistoryTrackDetail = {
  track_key: string;
  camera_id: number;
  stream_session_id: number;
  track_id: number;
  result_version_id: number;
  result_version_slug: string | null;
  start_timestamp: string;
  end_timestamp: string;
  duration_seconds: number;
  observation_count: number;
  state_summary: string;
  representative_frames: Array<{
    absolute_timestamp: string;
    bbox: [number, number, number, number];
    score: number;
    alignment_status: "aligned" | "unaligned";
  }>;
  history_handoff: {
    camera_id: number;
    anchor_at: string;
    result_version_id: number;
    track_key: string;
  };
};

export type HistoryWorkspaceSnapshot = {
  selection: HistoryWorkspaceSelection;
  available_cameras: HistoryAvailableCamera[];
  available_result_versions: HistoryResultVersionOption[];
  selected_result_version: HistoryResultVersionOption | null;
  recent_analysis_jobs: HistoryAnalysisJobSummary[];
  primary_channel: HistoryWorkspaceChannel;
  secondary_channels: HistoryWorkspaceChannel[];
  detail_summary: {
    anchor_at: string;
    window_start: string;
    window_end: string;
    primary_camera_id: number;
    primary_camera_name: string;
    result_version_id: number | null;
    result_version_slug: string | null;
    alignment_warning_count_total: number;
    notes: string[];
  };
  timelines: HistoryTimeline[];
  overlays: HistoryOverlay[];
  media: HistoryMediaDescriptor[];
  export_capabilities: HistoryExportCapabilities;
  analysis_job_capabilities: {
    create: boolean;
    poll: boolean;
  };
  track_search_capabilities: {
    search: boolean;
    detail: boolean;
  };
  server_time: string;
};
```

```ts
// apps/web/src/history/historyApi.ts
export function createAnalysisJob(accessToken: string, payload: HistoryAnalysisJobCreateRequest) {
  return apiRequest<HistoryAnalysisJob>("/history/analysis-jobs", {
    accessToken,
    body: payload,
    method: "POST",
  });
}

export function getAnalysisJob(accessToken: string, jobId: number) {
  return apiRequest<HistoryAnalysisJob>(`/history/analysis-jobs/${jobId}`, {
    accessToken,
  });
}

export function searchHistoryTracks(accessToken: string, params: HistoryTrackSearchRequest) {
  const query = new URLSearchParams();
  for (const cameraId of params.cameraIds) {
    query.append("camera_ids", String(cameraId));
  }
  query.set("window_start", params.windowStart);
  query.set("window_end", params.windowEnd);
  query.set("result_version_id", String(params.resultVersionId));
  if (params.minDurationSeconds > 0) {
    query.set("min_duration_seconds", String(params.minDurationSeconds));
  }
  if (params.summaryState) {
    query.set("summary_state", params.summaryState);
  }
  query.set("limit", String(params.limit));
  query.set("offset", String(params.offset));
  return apiRequest<HistoryTrackSearchResponse>(`/history/tracks/search?${query.toString()}`, {
    accessToken,
  });
}
```

```tsx
// apps/web/src/history/HistoryResultVersionPanel.tsx
export function HistoryResultVersionPanel({
  disabled,
  options,
  onChange,
  selectedResultVersionId,
}: HistoryResultVersionPanelProps) {
  return (
    <section className="history-phase8-panel" data-testid="history-result-version-panel">
      <div className="history-phase8-panel__lead">
        <p className="page__eyebrow">Result version</p>
        <h3 className="history-phase8-panel__title">Version-aware replay</h3>
      </div>
      <label className="history-phase8-panel__field">
        <span>Result version</span>
        <select
          aria-label="Result version"
          disabled={disabled}
          value={selectedResultVersionId ?? ""}
          onChange={(event) => onChange(Number.parseInt(event.target.value, 10))}
        >
          {options.map((option) => (
            <option disabled={!option.is_selectable} key={option.id} value={option.id}>
              {option.display_name} {option.coverage_status === "no_coverage" ? "(no coverage)" : ""}
            </option>
          ))}
        </select>
      </label>
    </section>
  );
}
```

```tsx
// apps/web/src/history/HistoryAnalysisJobsPanel.tsx
export function HistoryAnalysisJobsPanel({
  controlsDisabled,
  jobs,
  onRun,
}: HistoryAnalysisJobsPanelProps) {
  return (
    <section className="history-phase8-panel" data-testid="history-analysis-jobs-panel">
      <div className="history-phase8-panel__lead">
        <p className="page__eyebrow">Offline re-analysis</p>
        <h3 className="history-phase8-panel__title">Platform-managed jobs</h3>
      </div>
      <button disabled={controlsDisabled} onClick={onRun} type="button">
        Run offline re-analysis
      </button>
      <ul className="history-phase8-panel__list">
        {jobs.map((job) => (
          <li key={job.id}>
            <span>{job.target_result_version_slug}</span>
            <strong>{job.status}</strong>
            <span>{job.progress_percent}%</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
```

```tsx
// apps/web/src/history/HistoryTrackSearchPanel.tsx
import { Link } from "react-router-dom";

export function HistoryTrackSearchPanel({
  controlsDisabled,
  coverageState,
  results,
  onSearch,
}: HistoryTrackSearchPanelProps) {
  return (
    <section className="history-phase8-panel" data-testid="history-track-search-panel">
      <div className="history-phase8-panel__lead">
        <p className="page__eyebrow">Track search</p>
        <h3 className="history-phase8-panel__title">Structured history search</h3>
      </div>
      <button disabled={controlsDisabled} onClick={onSearch} type="button">
        Search tracks
      </button>
      {coverageState === "no_coverage" ? <p>No result coverage for the selected version and window.</p> : null}
      <ul className="history-phase8-panel__list">
        {results.map((item) => (
          <li key={item.track_key}>
            <Link to={`/history/tracks/${item.track_key}`}>Track {item.track_id}</Link>
            <span>{item.result_version_slug}</span>
            <span>{item.duration_seconds.toFixed(1)}s</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
```

```tsx
// apps/web/src/pages/HistoryPage.tsx
const [trackSearchResults, setTrackSearchResults] = useState<HistoryTrackSearchItem[]>([]);
const [trackSearchCoverageState, setTrackSearchCoverageState] = useState<"covered" | "no_coverage">("covered");
const [jobPollState, setJobPollState] = useState<HistoryAnalysisJobSummary[]>([]);

const handleResultVersionChange = useCallback(
  (resultVersionId: number) => {
    if (workspace === null) {
      return;
    }
    void loadWorkspace({
      anchorAt: workspace.selection.anchor_at,
      cameraIds: workspace.selection.camera_ids,
      primaryCameraId: workspace.selection.primary_camera_id,
      resultVersionId,
    });
  },
  [loadWorkspace, workspace],
);

const handleRunOfflineReanalysis = useCallback(async () => {
  if (workspace === null) {
    return;
  }
  const createdJob = await createAnalysisJob(accessToken, {
    primary_camera_id: workspace.selection.primary_camera_id,
    camera_ids: workspace.selection.camera_ids,
    anchor_at: workspace.selection.anchor_at,
    window_start: workspace.selection.window_start,
    window_end: workspace.selection.window_end,
    base_result_version_id: workspace.selection.result_version_id,
  });
  const settledJob = await getAnalysisJob(accessToken, createdJob.id);
  setJobPollState((current) => [settledJob, ...current].slice(0, 5));
}, [accessToken, workspace]);

const handleTrackSearch = useCallback(async () => {
  if (workspace === null || workspace.selected_result_version === null) {
    return;
  }
  const response = await searchHistoryTracks(accessToken, {
    cameraIds: workspace.selection.camera_ids,
    windowStart: workspace.selection.window_start,
    windowEnd: workspace.selection.window_end,
    resultVersionId: workspace.selected_result_version.id,
    minDurationSeconds: 0,
    limit: 20,
    offset: 0,
  });
  setTrackSearchResults(response.items);
  setTrackSearchCoverageState(response.coverage_state);
}, [accessToken, workspace]);
```

- [ ] **Step 4: Re-run the history-page tests**

Run: `npm test -- --run src/pages/HistoryPage.test.tsx`

Expected: PASS with the Phase 8 version selector, job panel, and track-search results all rendered in `/history`.

- [ ] **Step 5: Commit the workspace-UI slice**

```bash
git add apps/web/src/history/types.ts \
        apps/web/src/history/historyApi.ts \
        apps/web/src/history/HistoryResultVersionPanel.tsx \
        apps/web/src/history/HistoryAnalysisJobsPanel.tsx \
        apps/web/src/history/HistoryTrackSearchPanel.tsx \
        apps/web/src/pages/HistoryPage.tsx \
        apps/web/src/pages/HistoryPage.test.tsx \
        apps/web/src/styles.css
git commit -m "feat: add phase8 history workspace controls"
```

## Task 6: Add the Lightweight Track-Detail Route

**Files:**
- Create: `apps/web/src/pages/HistoryTrackDetailPage.tsx`
- Create: `apps/web/src/pages/HistoryTrackDetailPage.test.tsx`
- Modify: `apps/web/src/history/historyApi.ts`
- Modify: `apps/web/src/routes.tsx`
- Modify: `apps/web/src/App.test.tsx`
- Modify: `apps/web/src/styles.css`

- [ ] **Step 1: Write the failing track-detail page tests**

```tsx
test("loads track detail and renders a handoff link back to /history", async () => {
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(
    jsonResponse({
      track_key: "2:101:1:17",
      camera_id: 101,
      stream_session_id: 1,
      track_id: 17,
      result_version_id: 2,
      result_version_slug: "offline-phase8-v1",
      start_timestamp: DEFAULT_ANCHOR,
      end_timestamp: SHIFTED_ANCHOR,
      duration_seconds: 6,
      observation_count: 3,
      state_summary: "tracked",
      representative_frames: [
        { absolute_timestamp: DEFAULT_ANCHOR, bbox: [10, 10, 30, 40], score: 0.92, alignment_status: "aligned" },
        { absolute_timestamp: "2026-03-30T08:00:14Z", bbox: [12, 12, 32, 42], score: 0.9, alignment_status: "aligned" },
        { absolute_timestamp: SHIFTED_ANCHOR, bbox: [14, 14, 34, 44], score: 0.88, alignment_status: "aligned" },
      ],
      history_handoff: {
        camera_id: 101,
        anchor_at: "2026-03-30T08:00:14Z",
        result_version_id: 2,
        track_key: "2:101:1:17",
      },
    }),
  );
  vi.stubGlobal("fetch", fetchMock);

  render(
    <MemoryRouter initialEntries={["/history/tracks/2:101:1:17"]}>
      <Routes>
        <Route path="/history/tracks/:trackKey" element={<HistoryTrackDetailPage accessToken="phase8-token" />} />
      </Routes>
    </MemoryRouter>,
  );

  expect(await screen.findByRole("heading", { name: "Track 17" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Open in history" })).toHaveAttribute(
    "href",
    expect.stringContaining("/history?camera_id=101"),
  );
});
```

- [ ] **Step 2: Run the track-detail page tests and confirm they fail**

Run: `npm test -- --run src/pages/HistoryTrackDetailPage.test.tsx`

Expected: FAIL because the page component and route do not exist yet.

- [ ] **Step 3: Implement the detail page and protected route**

```ts
// apps/web/src/history/historyApi.ts
export function getHistoryTrackDetail(accessToken: string, trackKey: string) {
  return apiRequest<HistoryTrackDetail>(`/history/tracks/${encodeURIComponent(trackKey)}`, {
    accessToken,
  });
}
```

```tsx
// apps/web/src/pages/HistoryTrackDetailPage.tsx
import { Link, useParams } from "react-router-dom";

export function HistoryTrackDetailPage({ accessToken }: { accessToken: string }) {
  const { trackKey = "" } = useParams();
  const [detail, setDetail] = useState<HistoryTrackDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    void getHistoryTrackDetail(accessToken, trackKey)
      .then(setDetail)
      .catch((requestError) => {
        setError(requestError instanceof Error ? requestError.message : "Failed to load track detail.");
      });
  }, [accessToken, trackKey]);

  if (error !== null) {
    return <section className="page"><p>{error}</p></section>;
  }
  if (detail === null) {
    return <section className="page"><p>Loading track detail...</p></section>;
  }

  const historyHref = `/history?camera_id=${detail.history_handoff.camera_id}&anchor_at=${encodeURIComponent(detail.history_handoff.anchor_at)}&result_version_id=${detail.history_handoff.result_version_id}`;

  return (
    <section className="page history-track-detail">
      <div className="history-track-detail__lead">
        <p className="page__eyebrow">Phase 8 track detail</p>
        <h2 className="page__title">Track {detail.track_id}</h2>
      </div>
      <dl className="history-track-detail__summary">
        <div><dt>Version</dt><dd>{detail.result_version_slug}</dd></div>
        <div><dt>Duration</dt><dd>{detail.duration_seconds.toFixed(1)}s</dd></div>
        <div><dt>Observations</dt><dd>{detail.observation_count}</dd></div>
      </dl>
      <ul className="history-track-detail__frames">
        {detail.representative_frames.map((frame) => (
          <li key={frame.absolute_timestamp}>
            <strong>{frame.absolute_timestamp}</strong>
            <span>{frame.score.toFixed(2)}</span>
            <span>{frame.alignment_status}</span>
          </li>
        ))}
      </ul>
      <Link to={historyHref}>Open in history</Link>
    </section>
  );
}
```

```tsx
// apps/web/src/routes.tsx
import { HistoryTrackDetailPage } from "./pages/HistoryTrackDetailPage";

<Route
  path="/history/tracks/:trackKey"
  element={<HistoryTrackDetailPage accessToken={accessToken} />}
/>
```

- [ ] **Step 4: Re-run the track-detail tests**

Run: `npm test -- --run src/pages/HistoryTrackDetailPage.test.tsx src/App.test.tsx`

Expected: PASS with the detail page rendering and the protected route resolving under the history section.

- [ ] **Step 5: Commit the detail-route slice**

```bash
git add apps/web/src/history/historyApi.ts \
        apps/web/src/pages/HistoryTrackDetailPage.tsx \
        apps/web/src/pages/HistoryTrackDetailPage.test.tsx \
        apps/web/src/routes.tsx \
        apps/web/src/App.test.tsx \
        apps/web/src/styles.css
git commit -m "feat: add phase8 track detail page"
```

## Task 7: Update History Copy and Run Full Phase 8 Verification

**Files:**
- Modify: `apps/web/src/layout/AppShell.tsx`
- Modify: `apps/web/src/pages/HistoryPage.tsx`
- Modify: `apps/web/src/App.test.tsx`

- [ ] **Step 1: Write the failing copy-level assertion**

```tsx
test("shows the Phase 8 history section copy after the workspace upgrade", async () => {
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(
    jsonResponse(
      createHistoryWorkspace({
        available_result_versions: [
          { id: 1, slug: "realtime", source_type: "realtime", display_name: "Realtime", coverage_status: "covered", is_selectable: true, selected: true },
        ],
        selected_result_version: { id: 1, slug: "realtime", source_type: "realtime", display_name: "Realtime", coverage_status: "covered", is_selectable: true, selected: true },
        recent_analysis_jobs: [],
        analysis_job_capabilities: { create: true, poll: true },
        track_search_capabilities: { search: true, detail: true },
      }),
    ),
  );
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  expect(await screen.findByText("Phase 8 history analysis workspace")).toBeInTheDocument();
});
```

- [ ] **Step 2: Run the copy assertion and confirm it fails**

Run: `npm test -- --run src/pages/HistoryPage.test.tsx src/App.test.tsx`

Expected: FAIL because the current history shell copy still announces Phase 7.

- [ ] **Step 3: Update the shell and page copy**

```tsx
// apps/web/src/layout/AppShell.tsx
{
  key: "history",
  path: "/history",
  label: "Historical Analysis",
  navPhase: "Phase 8",
  description:
    "Phase 8 history analysis workspace with offline re-analysis, result-version switching, track search, and replay handoff.",
  phaseTag: "Phase 8 history analysis workspace",
  futurePhases: [
    "Event-query handoff in Phase 9",
    "Statistics handoff in Phase 9",
    "Thesis/demo case deep links in Phase 10",
  ],
}
```

```tsx
// apps/web/src/pages/HistoryPage.tsx
<p className="page__eyebrow">Phase 8 history analysis workspace</p>
```

- [ ] **Step 4: Run the full targeted verification suite**

Run:

```bash
uv run pytest \
  tests/system/test_analysis_models.py \
  tests/system/test_analysis_api.py \
  tests/system/test_history_tracks_api.py \
  tests/system/test_history_api.py \
  tests/system/test_results_service.py \
  tests/system/test_results_api.py -v

cd apps/web
npm test -- --run \
  src/pages/HistoryPage.test.tsx \
  src/pages/HistoryTrackDetailPage.test.tsx \
  src/App.test.tsx
```

Expected:

- `pytest` reports all Phase 8 backend/system tests PASS
- `vitest` reports all targeted history/frontend tests PASS

- [ ] **Step 5: Commit the final Phase 8 slice**

```bash
git add apps/web/src/layout/AppShell.tsx \
        apps/web/src/pages/HistoryPage.tsx \
        apps/web/src/App.test.tsx
git commit -m "feat: deliver phase8 history analysis workspace"
```

## Self-Review

**1. Spec coverage**

- offline re-analysis jobs: Task 1, Task 2, Task 3
- selectable result versions in `/history`: Task 3, Task 5
- inactive/failed-version truthfulness and no-silent-fallback behavior: Task 3, Task 5
- stale-worker recovery and retry-safe job orchestration: Task 1, Task 3
- structured track search with coverage/no-coverage distinction and pagination hooks: Task 4, Task 5
- lightweight track detail and `/history` handoff: Task 4, Task 6
- truthfulness of failure/progress states: Task 2, Task 3, Task 5
- Phase 9/10-compatible boundaries: Task 3 and Task 4 keep result-version, job, and history handoff as reusable contracts

**2. Placeholder scan**

- No `TBD`, `TODO`, or deferred “figure it out later” steps remain in the task list.
- Every implementation step names exact files and includes code or command fragments.

**3. Type consistency**

- Analysis-job status names are fixed as `queued | processing | succeeded | failed | cancelled`.
- Track identity is fixed as `result_version_id + camera_id + stream_session_id + track_id` encoded into `track_key`.
- `/history` workspace additions use the same names everywhere:
  - `available_result_versions`
  - `selected_result_version`
  - `recent_analysis_jobs`
  - `analysis_job_capabilities`
  - `track_search_capabilities`
- result-version truthfulness fields are fixed as `coverage_status` and `is_selectable`.
- track-search truthfulness is fixed as `coverage_state` plus required `resultVersionId`.
