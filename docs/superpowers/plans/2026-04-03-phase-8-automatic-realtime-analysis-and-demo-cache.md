# Automatic Realtime Analysis and Demo Cache Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `/devices` session start automatically bootstrap analysis so new streams can enter the BoxMOT detection/tracking flow, while fixed `demo-01` through `demo-14` cameras can immediately reuse prepared cache and show overlay without recomputation.

**Architecture:** Persist per-session analysis state and active result-version identity on `stream_sessions`, then add a backend bootstrap layer that runs on session start. The bootstrap first tries fixed demo-cache reuse, otherwise queues an `auto_startup` analysis job that reuses the existing Phase 8 worker and Phase 5 result-ingest pipeline. `/devices` and `/realtime` then consume explicit analysis-state fields rather than inferring state from missing boxes.

**Tech Stack:** FastAPI, SQLAlchemy, Alembic, Pydantic, pytest, React, TypeScript, Vitest

---

## Scope Contract

**Source spec:** `docs/superpowers/specs/2026-04-03-phase-8-automatic-realtime-analysis-and-demo-cache-design.md`

**Target slice:** `Phase 8 Automatic Realtime Analysis and Demo Cache`

**Locked requirements:**

- Starting a camera session from `/devices` automatically triggers analysis bootstrap.
- If a fixed demo camera has reusable cached results, the active session begins with overlay available immediately.
- If no reusable results exist, the session enters an explicit `analyzing` state and a background analysis job starts automatically.
- Once the job produces results, `/realtime` begins rendering boxes without requiring a manual refresh or manual history workflow.
- The system remains truthful when analysis fails: video may continue, but overlay state must show degraded or failed analysis rather than pretending boxes are available.
- `/history` keeps its result-version model, including manually triggered offline re-analysis, but can also expose the automatically selected current result version.
- The platform must present a real capability: new video or RTSP sources should automatically start analysis rather than requiring manual history-only re-analysis.
- The trigger point for automatic analysis is `/devices` session start, not first `/realtime` page entry.
- Demo reuse should match by fixed camera identity such as `demo-01` through `demo-14`, not by file hash, path similarity, or video content matching.
- The frontend must not run BoxMOT directly. BoxMOT remains a backend worker responsibility.
- The player continues to consume media, overlay read models, and job/status state; it must not read raw result files directly.

**Locked non-goals:**

- zero-latency first-frame overlay guarantees
- content-based cache matching
- a second competing admin workflow for demo mode
- frontend-direct reads from `runtime/demo/results`
- free-form detector, ReID, or tracker configuration from the UI
- replacing the existing Phase 8 history analysis workflow

## File Structure

### Backend persistence and bootstrap

- Modify: `apps/api/analysis/__init__.py`
  Responsibility: add `auto_startup` job type constant.
- Modify: `apps/api/db/models/analysis.py`
  Responsibility: allow nullable `requested_by_user_id` for system-started jobs and accept the new job type.
- Modify: `apps/api/db/models/devices.py`
  Responsibility: persist per-session analysis state, active result version, active analysis job, and failure metadata.
- Create: `alembic/versions/20260403_0013_phase8_auto_realtime_analysis.py`
  Responsibility: migrate `analysis_jobs` and `stream_sessions` to support automatic startup analysis.
- Modify: `apps/api/settings.py`
  Responsibility: add demo-cache runtime flags.
- Create: `apps/api/analysis/bootstrap.py`
  Responsibility: decide demo-cache hit vs auto-startup job creation when a session begins.

### Backend orchestration and read models

- Modify: `apps/api/analysis/service.py`
  Responsibility: create system-owned `auto_startup` jobs and target realtime result versions.
- Modify: `apps/api/analysis/worker.py`
  Responsibility: update the owning stream session when an `auto_startup` job succeeds or fails.
- Modify: `apps/api/devices/session_service.py`
  Responsibility: invoke analysis bootstrap after session start and avoid duplicate startup jobs.
- Modify: `apps/api/devices/schemas.py`
  Responsibility: expose per-session analysis-state fields to `/devices`.
- Modify: `apps/api/results/service.py`
  Responsibility: resolve the active result version from the current stream session for realtime overlay and result-status queries.
- Modify: `apps/api/realtime/schemas.py`
  Responsibility: expose analysis-state fields and active result-version identity on channel summaries.
- Modify: `apps/api/realtime/service.py`
  Responsibility: include analysis-state fields in dashboard snapshots and channel refresh events.

### Frontend

- Modify: `apps/web/src/devices/types.ts`
  Responsibility: add analysis-state fields to `StreamSession`.
- Modify: `apps/web/src/pages/DevicesPage.tsx`
  Responsibility: render “analysis ready / analyzing / degraded” state from stream sessions.
- Modify: `apps/web/src/realtime/types.ts`
  Responsibility: add analysis-state fields to `RealtimeChannelSummary`.
- Modify: `apps/web/src/pages/RealtimePage.tsx`
  Responsibility: render a startup-analysis banner when video is live but overlay is not ready.
- Modify: `apps/web/src/layout/AppShell.tsx`
  Responsibility: refresh copy if needed so the history/realtime description still matches the new behavior.

### Tests and docs

- Modify: `tests/system/test_analysis_models.py`
  Responsibility: cover new enums, nullable requester, stream-session analysis columns, and settings defaults.
- Modify: `tests/system/test_stream_sessions.py`
  Responsibility: cover demo-cache hit and automatic startup job creation.
- Modify: `tests/system/test_results_service.py`
  Responsibility: verify realtime overlay and status queries follow the session’s active result version.
- Modify: `tests/system/test_runtime_files.py`
  Responsibility: verify README documents the new startup bootstrap and demo-cache settings.
- Modify: `apps/web/src/pages/DevicesPage.test.tsx`
  Responsibility: verify `/devices` shows analyzing and ready states.
- Modify: `apps/web/src/pages/RealtimePage.test.tsx`
  Responsibility: verify `/realtime` shows the startup-analysis banner and then overlay-ready messaging.
- Modify: `README.md`
  Responsibility: document the new startup bootstrap and demo-cache environment flags.

## Task 1: Add Persistence, Settings, and API Contract Foundations

**Files:**
- Modify: `apps/api/analysis/__init__.py`
- Modify: `apps/api/db/models/analysis.py`
- Modify: `apps/api/db/models/devices.py`
- Modify: `apps/api/devices/schemas.py`
- Modify: `apps/api/realtime/schemas.py`
- Modify: `apps/api/settings.py`
- Modify: `tests/system/test_analysis_models.py`
- Create: `alembic/versions/20260403_0013_phase8_auto_realtime_analysis.py`

- [ ] **Step 1: Write the failing persistence and settings tests**

```python
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from apps.api.analysis import ANALYSIS_JOB_TYPES
from apps.api.db.base import Base
from apps.api.db.models import AnalysisJob, StreamSession
from apps.api.settings import get_settings


def test_auto_startup_analysis_contract_is_registered() -> None:
    assert ANALYSIS_JOB_TYPES == ("offline_reanalysis", "auto_startup")
    assert "requested_by_user_id" in AnalysisJob.__table__.c
    assert AnalysisJob.__table__.c.requested_by_user_id.nullable is True
    assert "analysis_state" in StreamSession.__table__.c
    assert "analysis_origin" in StreamSession.__table__.c
    assert "active_result_version_id" in StreamSession.__table__.c
    assert "active_analysis_job_id" in StreamSession.__table__.c
    assert "analysis_failure_stage" in StreamSession.__table__.c
    assert "analysis_failure_reason" in StreamSession.__table__.c
    assert {"analysis_jobs", "stream_sessions"} <= set(Base.metadata.tables)


def test_auto_realtime_analysis_settings_default_to_disabled(monkeypatch) -> None:
    monkeypatch.delenv("CITYMOT_DEMO_CACHE_ENABLED", raising=False)
    monkeypatch.delenv("CITYMOT_DEMO_CACHE_CAMERA_IDS", raising=False)
    get_settings.cache_clear()

    settings = get_settings()

    assert settings.demo_cache_enabled is False
    assert settings.demo_cache_camera_ids == []


def test_phase_eight_auto_realtime_migration_adds_stream_session_analysis_columns(
    monkeypatch,
    tmp_path,
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'phase8_auto_realtime.db'}"
    monkeypatch.setenv("CITYMOT_DATABASE_URL", database_url)
    get_settings.cache_clear()

    command.upgrade(Config("alembic.ini"), "head")

    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        stream_columns = {column["name"] for column in inspector.get_columns("stream_sessions")}
        assert {
            "analysis_state",
            "analysis_origin",
            "active_result_version_id",
            "active_analysis_job_id",
            "analysis_failure_stage",
            "analysis_failure_reason",
        } <= stream_columns
        analysis_columns = {
            column["name"]: column for column in inspector.get_columns("analysis_jobs")
        }
        assert analysis_columns["requested_by_user_id"]["nullable"] is True
    finally:
        engine.dispose()
        get_settings.cache_clear()
```

- [ ] **Step 2: Run the persistence tests and verify they fail**

Run:

```bash
uv run pytest tests/system/test_analysis_models.py -k "auto_startup_analysis_contract or auto_realtime_analysis_settings or auto_realtime_migration" -v
```

Expected: FAIL with missing enum values, missing `stream_sessions` analysis columns, and missing settings attributes.

- [ ] **Step 3: Implement the migration, models, and schema fields**

```python
# apps/api/analysis/__init__.py
ANALYSIS_JOB_TYPES = ("offline_reanalysis", "auto_startup")
ANALYSIS_JOB_STATUSES = ("queued", "processing", "succeeded", "failed")
ANALYSIS_JOB_RUN_STATUSES = ("processing", "succeeded", "failed")
```

```python
# apps/api/db/models/analysis.py
class AnalysisJob(Base):
    __tablename__ = "analysis_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    requested_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    job_type: Mapped[str] = mapped_column(analysis_job_type_enum, nullable=False, index=True)
```

```python
# apps/api/db/models/devices.py
class StreamSession(Base):
    __tablename__ = "stream_sessions"
    __table_args__ = (UniqueConstraint("camera_id", "id", name="uq_stream_sessions_camera_id_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    health_state: Mapped[str] = mapped_column(String(32), nullable=False)
    reconnect_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    reconnect_backoff_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    normalized_source: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    analysis_state: Mapped[str] = mapped_column(String(32), nullable=False, default="stopped", server_default="stopped")
    analysis_origin: Mapped[str | None] = mapped_column(String(32), nullable=True)
    active_result_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("analysis_result_versions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    active_analysis_job_id: Mapped[int | None] = mapped_column(
        ForeignKey("analysis_jobs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    analysis_failure_stage: Mapped[str | None] = mapped_column(String(64), nullable=True)
    analysis_failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
```

```python
# apps/api/devices/schemas.py
class StreamSessionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    camera_id: int
    status: SessionStatus
    health_state: str
    reconnect_attempts: int
    reconnect_backoff_seconds: int
    normalized_source: dict[str, object]
    analysis_state: Literal["ready_with_overlay", "starting_analysis", "video_only_degraded", "stopped"]
    analysis_origin: str | None = None
    active_result_version_id: int | None = None
    active_analysis_job_id: int | None = None
    analysis_failure_stage: str | None = None
    analysis_failure_reason: str | None = None
    last_error: str | None = None
    started_at: datetime
    last_heartbeat_at: datetime | None = None
    stopped_at: datetime | None = None
```

```python
# apps/api/realtime/schemas.py
class RealtimeChannelSummaryRead(BaseModel):
    camera_id: int
    camera_slug: str
    display_name: str
    active_stream_session_id: int | None = None
    stream_status: str
    recording_health: str
    result_freshness: str
    analysis_state: Literal["ready_with_overlay", "starting_analysis", "video_only_degraded", "stopped"]
    analysis_origin: str | None = None
    active_result_version_id: int | None = None
    active_analysis_job_id: int | None = None
    analysis_failure_stage: str | None = None
    analysis_failure_reason: str | None = None
    alert_count: int
    latest_detection_count: int = 0
    latest_track_count: int = 0
    focus_recommended: bool = False
    latest_error: str | None = None
    history_handoff_url: str
    focused: bool
```

```python
# apps/api/settings.py
class Settings(BaseSettings):
    api_prefix: str = "/api/v1"
    database_url: str = "postgresql+psycopg://citymot:citymot@localhost:5432/citymot"
    redis_url: str = "redis://localhost:6379/0"
    recordings_root: Path = Field(default_factory=lambda: Path("runtime/recordings"))
    simulated_edge_root: Path = Field(default_factory=lambda: Path("runtime/demo/streams"))
    results_root: Path = Field(default_factory=lambda: Path("runtime/demo/results"))
    result_manifest_path: Path = Field(default_factory=lambda: Path("runtime/demo/results/manifest.json"))
    demo_cache_enabled: bool = False
    demo_cache_camera_ids: list[str] = Field(default_factory=list)
```

```python
# alembic/versions/20260403_0013_phase8_auto_realtime_analysis.py
from alembic import op
import sqlalchemy as sa


revision = "20260403_0013"
down_revision = "20260402_0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("analysis_jobs") as batch_op:
        batch_op.alter_column("requested_by_user_id", existing_type=sa.Integer(), nullable=True)

    with op.batch_alter_table("stream_sessions") as batch_op:
        batch_op.add_column(sa.Column("analysis_state", sa.String(length=32), nullable=False, server_default="stopped"))
        batch_op.add_column(sa.Column("analysis_origin", sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column("active_result_version_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("active_analysis_job_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("analysis_failure_stage", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("analysis_failure_reason", sa.Text(), nullable=True))
        batch_op.create_foreign_key(
            "fk_stream_sessions_active_result_version",
            "analysis_result_versions",
            ["active_result_version_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_foreign_key(
            "fk_stream_sessions_active_analysis_job",
            "analysis_jobs",
            ["active_analysis_job_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index("ix_stream_sessions_active_result_version_id", ["active_result_version_id"])
        batch_op.create_index("ix_stream_sessions_active_analysis_job_id", ["active_analysis_job_id"])


def downgrade() -> None:
    with op.batch_alter_table("stream_sessions") as batch_op:
        batch_op.drop_index("ix_stream_sessions_active_analysis_job_id")
        batch_op.drop_index("ix_stream_sessions_active_result_version_id")
        batch_op.drop_constraint("fk_stream_sessions_active_analysis_job", type_="foreignkey")
        batch_op.drop_constraint("fk_stream_sessions_active_result_version", type_="foreignkey")
        batch_op.drop_column("analysis_failure_reason")
        batch_op.drop_column("analysis_failure_stage")
        batch_op.drop_column("active_analysis_job_id")
        batch_op.drop_column("active_result_version_id")
        batch_op.drop_column("analysis_origin")
        batch_op.drop_column("analysis_state")

    with op.batch_alter_table("analysis_jobs") as batch_op:
        batch_op.alter_column("requested_by_user_id", existing_type=sa.Integer(), nullable=False)
```

- [ ] **Step 4: Run the persistence tests and verify they pass**

Run:

```bash
uv run pytest tests/system/test_analysis_models.py -k "auto_startup_analysis_contract or auto_realtime_analysis_settings or auto_realtime_migration" -v
```

Expected: PASS

- [ ] **Step 5: Commit the foundation**

```bash
git add apps/api/analysis/__init__.py apps/api/db/models/analysis.py apps/api/db/models/devices.py apps/api/devices/schemas.py apps/api/realtime/schemas.py apps/api/settings.py tests/system/test_analysis_models.py alembic/versions/20260403_0013_phase8_auto_realtime_analysis.py
git commit -m "feat: add auto realtime analysis persistence"
```

## Task 2: Add `/devices` Startup Bootstrap and Automatic Job Creation

**Files:**
- Create: `apps/api/analysis/bootstrap.py`
- Modify: `apps/api/analysis/service.py`
- Modify: `apps/api/devices/session_service.py`
- Modify: `tests/system/test_stream_sessions.py`

- [ ] **Step 1: Write the failing bootstrap tests**

```python
def test_start_stream_session_binds_fixed_demo_cache_without_creating_auto_job(
    configured_db: str,
    monkeypatch,
) -> None:
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_ENABLED", "true")
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_CAMERA_IDS", '["demo-01"]')
    get_settings.cache_clear()

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="edge-1", name="Edge 1", node_type="simulated_edge")
        camera = Camera(
            slug="demo-01",
            name="Demo 01",
            edge_node=edge_node,
            source_type="file",
            source_uri="runtime/demo/streams/my14cams/1.mp4",
        )
        cache_version = AnalysisResultVersion(
            slug="demo-01-demo-cache",
            source_type="realtime",
            display_name="Demo 01 Demo Cache",
            is_active=True,
        )
        session.add_all([edge_node, camera, cache_version])
        session.commit()

        stream_session = start_stream_session(session, camera.id)
        session.refresh(stream_session)

        assert stream_session.analysis_state == "ready_with_overlay"
        assert stream_session.analysis_origin == "demo_fixed_camera"
        assert stream_session.active_result_version_id == cache_version.id
        assert stream_session.active_analysis_job_id is None
        assert session.scalar(select(func.count(AnalysisJob.id))) == 0


def test_start_stream_session_queues_auto_startup_job_when_demo_cache_missing(
    configured_db: str,
    monkeypatch,
) -> None:
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_ENABLED", "true")
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_CAMERA_IDS", '["demo-01"]')
    get_settings.cache_clear()

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="edge-1", name="Edge 1", node_type="simulated_edge")
        camera = Camera(
            slug="demo-01",
            name="Demo 01",
            edge_node=edge_node,
            source_type="file",
            source_uri="runtime/demo/streams/my14cams/1.mp4",
        )
        session.add_all([edge_node, camera])
        session.commit()

        stream_session = start_stream_session(session, camera.id)
        session.refresh(stream_session)
        auto_job = session.scalar(select(AnalysisJob).where(AnalysisJob.id == stream_session.active_analysis_job_id))

        assert stream_session.analysis_state == "starting_analysis"
        assert stream_session.analysis_origin == "auto_startup"
        assert stream_session.active_analysis_job_id is not None
        assert stream_session.active_result_version_id is not None
        assert auto_job is not None
        assert auto_job.job_type == "auto_startup"
        assert auto_job.requested_by_user_id is None
        assert auto_job.status == "queued"
```

- [ ] **Step 2: Run the stream-session bootstrap tests and verify they fail**

Run:

```bash
uv run pytest tests/system/test_stream_sessions.py -k "fixed_demo_cache_without_creating_auto_job or queues_auto_startup_job_when_demo_cache_missing" -v
```

Expected: FAIL because no analysis bootstrap runs during `start_stream_session`.

- [ ] **Step 3: Implement demo-cache resolution and automatic startup job creation**

```python
# apps/api/analysis/bootstrap.py
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.db.models import AnalysisResultVersion, Camera, StreamSession
from apps.api.settings import get_settings
from apps.api.analysis.service import create_auto_startup_analysis_job


def _demo_cache_slug(camera_slug: str) -> str:
    return f"{camera_slug}-demo-cache"


def _resolve_fixed_demo_cache_result_version(
    db: Session,
    *,
    camera: Camera,
) -> AnalysisResultVersion | None:
    settings = get_settings()
    if not settings.demo_cache_enabled:
        return None
    if camera.slug not in settings.demo_cache_camera_ids:
        return None
    return db.scalar(
        select(AnalysisResultVersion).where(
            AnalysisResultVersion.slug == _demo_cache_slug(camera.slug),
            AnalysisResultVersion.source_type == "realtime",
        )
    )


def bootstrap_stream_session_analysis(
    db: Session,
    *,
    camera: Camera,
    stream_session: StreamSession,
) -> StreamSession:
    fixed_cache = _resolve_fixed_demo_cache_result_version(db, camera=camera)
    if fixed_cache is not None:
        stream_session.analysis_state = "ready_with_overlay"
        stream_session.analysis_origin = "demo_fixed_camera"
        stream_session.active_result_version_id = fixed_cache.id
        stream_session.active_analysis_job_id = None
        stream_session.analysis_failure_stage = None
        stream_session.analysis_failure_reason = None
        db.add(stream_session)
        db.commit()
        db.refresh(stream_session)
        return stream_session

    auto_job = create_auto_startup_analysis_job(
        db,
        camera_id=camera.id,
        camera_slug=camera.slug,
        stream_session_id=stream_session.id,
    )
    stream_session.analysis_state = "starting_analysis"
    stream_session.analysis_origin = "auto_startup"
    stream_session.active_analysis_job_id = auto_job.id
    stream_session.active_result_version_id = auto_job.target_result_version.id
    stream_session.analysis_failure_stage = None
    stream_session.analysis_failure_reason = None
    db.add(stream_session)
    db.commit()
    db.refresh(stream_session)
    return stream_session
```

```python
# apps/api/analysis/service.py
def create_auto_startup_analysis_job(
    db: Session,
    *,
    camera_id: int,
    camera_slug: str,
    stream_session_id: int,
) -> AnalysisJobRead:
    version_slug = f"realtime-{camera_slug}-session-{stream_session_id}"
    target_version = AnalysisResultVersion(
        slug=version_slug,
        source_type="realtime",
        display_name=f"Realtime {camera_slug} session {stream_session_id}",
        is_active=True,
    )
    db.add(target_version)
    db.flush()

    job = AnalysisJob(
        requested_by_user_id=None,
        job_type="auto_startup",
        status="queued",
        primary_camera_id=camera_id,
        requested_camera_ids=[camera_id],
        requested_anchor_at=datetime.now(UTC),
        window_start=datetime.now(UTC),
        window_end=datetime.now(UTC) + timedelta(seconds=1),
        base_result_version_id=None,
        target_result_version_id=target_version.id,
        requested_note=f"auto_startup:{stream_session_id}",
        progress_percent=0,
        failure_reason=None,
        failure_stage=None,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return _job_to_read(db, job)
```

```python
# apps/api/devices/session_service.py
from apps.api.analysis.bootstrap import bootstrap_stream_session_analysis


def start_stream_session(db: Session, camera_id: int) -> StreamSession:
    runtime_manager.start_session(
        RuntimeSessionDescriptor(
            camera_id=stream_session.camera_id,
            camera_slug=camera.slug,
            stream_session_id=stream_session.id,
            stream_session_started_at=stream_session.started_at,
            normalized_source=normalized_source,
            adapter=source_adapter,
            reconnect_backoff_seconds=stream_session.reconnect_backoff_seconds,
            health_poll_interval_seconds=settings.stream_health_poll_interval_seconds,
            recordings_root=str(settings.recordings_root),
            recording_segment_duration_seconds=settings.recording_segment_duration_seconds,
            recording_retention_days=settings.recording_retention_days,
            result_manifest_path=str(settings.result_manifest_path),
            result_replay_batch_size=settings.result_replay_batch_size,
            result_replay_tick_seconds=settings.result_replay_tick_seconds,
            edge_ingest_api_base_url=settings.edge_ingest_api_base_url,
            edge_ingest_token=settings.edge_ingest_token.get_secret_value(),
            database_url=_database_url_for_session(db),
        )
    )
    db.refresh(stream_session)
    return bootstrap_stream_session_analysis(db, camera=camera, stream_session=stream_session)
```

- [ ] **Step 4: Run the bootstrap tests and verify they pass**

Run:

```bash
uv run pytest tests/system/test_stream_sessions.py -k "fixed_demo_cache_without_creating_auto_job or queues_auto_startup_job_when_demo_cache_missing" -v
```

Expected: PASS

- [ ] **Step 5: Commit the bootstrap layer**

```bash
git add apps/api/analysis/bootstrap.py apps/api/analysis/service.py apps/api/devices/session_service.py tests/system/test_stream_sessions.py
git commit -m "feat: bootstrap analysis on session start"
```

## Task 3: Make Worker Completion Activate Session Results and Realtime Reads

**Files:**
- Modify: `apps/api/analysis/worker.py`
- Modify: `apps/api/results/service.py`
- Modify: `apps/api/realtime/service.py`
- Modify: `tests/system/test_results_service.py`

- [ ] **Step 1: Write the failing result-resolution tests**

```python
def test_query_realtime_overlay_uses_active_stream_session_result_version(configured_db: str) -> None:
    with SessionLocal() as session:
        camera = Camera(slug="demo-01", name="Demo 01", source_type="file", source_uri="video.mp4")
        session.add(camera)
        session.flush()

        realtime_version = AnalysisResultVersion(
            slug="realtime-demo-01-session-7",
            source_type="realtime",
            display_name="Realtime Demo 01 Session 7",
            is_active=True,
        )
        offline_version = AnalysisResultVersion(
            slug="offline-phase8-v1",
            source_type="offline_reanalysis",
            display_name="Offline Phase 8 V1",
            is_active=True,
        )
        session.add_all([realtime_version, offline_version])
        session.flush()

        stream_session = StreamSession(
            camera_id=camera.id,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=1,
            normalized_source={"resolved_uri": "video.mp4"},
            analysis_state="ready_with_overlay",
            analysis_origin="auto_startup",
            active_result_version_id=realtime_version.id,
            active_analysis_job_id=None,
        )
        session.add(stream_session)
        session.flush()

        ingest_batch = ResultIngestBatch(
            analysis_result_version_id=realtime_version.id,
            camera_id=camera.id,
            stream_session_id=stream_session.id,
            dataset_slug="session-demo-01",
            batch_sequence=1,
            payload_checksum="checksum",
            dataset_started_at=datetime.now(UTC),
            frame_count=1,
            status="accepted",
        )
        session.add(ingest_batch)
        session.flush()

        frame = FrameResult(
            analysis_result_version_id=realtime_version.id,
            ingest_batch_id=ingest_batch.id,
            camera_id=camera.id,
            stream_session_id=stream_session.id,
            dataset_slug="session-demo-01",
            source_frame_index=1,
            source_timestamp_ms=0,
            absolute_timestamp=datetime.now(UTC),
            alignment_status="aligned",
            raw_detections=[],
            raw_events=[],
        )
        session.add(frame)
        session.flush()
        session.add(
            TrackObservation(
                frame_result_id=frame.id,
                track_id=77,
                class_id=0,
                score=0.93,
                bbox_x1=10.0,
                bbox_y1=20.0,
                bbox_x2=30.0,
                bbox_y2=40.0,
            )
        )
        session.commit()

        overlay = query_realtime_overlay(
            session,
            camera_id=camera.id,
            start=frame.absolute_timestamp - timedelta(seconds=1),
            end=frame.absolute_timestamp + timedelta(seconds=1),
        )

        assert overlay.result_version_id == realtime_version.id
        assert overlay.frames[0].tracks[0].track_id == 77


def test_auto_startup_worker_success_marks_stream_session_overlay_ready(configured_db: str) -> None:
    with SessionLocal() as session:
        job = session.scalar(select(AnalysisJob).where(AnalysisJob.job_type == "auto_startup"))
        stream_session = session.scalar(select(StreamSession).where(StreamSession.active_analysis_job_id == job.id))

        _set_stream_session_success(
            session,
            job_id=job.id,
        )
        session.refresh(stream_session)

        assert stream_session.analysis_state == "ready_with_overlay"
        assert stream_session.analysis_failure_stage is None
        assert stream_session.analysis_failure_reason is None
```

- [ ] **Step 2: Run the result-resolution tests and verify they fail**

Run:

```bash
uv run pytest tests/system/test_results_service.py -k "active_stream_session_result_version or worker_success_marks_stream_session_overlay_ready" -v
```

Expected: FAIL because realtime overlay queries do not currently read `stream_sessions.active_result_version_id`, and the worker does not update session analysis state.

- [ ] **Step 3: Implement active-version resolution and worker session updates**

```python
# apps/api/results/service.py
def _active_stream_session(db: Session, *, camera_id: int) -> StreamSession | None:
    return db.scalar(
        select(StreamSession)
        .where(StreamSession.camera_id == camera_id, StreamSession.stopped_at.is_(None))
        .order_by(StreamSession.started_at.desc(), StreamSession.id.desc())
    )


def _active_realtime_result_version_id(db: Session, *, camera_id: int) -> int | None:
    session_row = _active_stream_session(db, camera_id=camera_id)
    if session_row is None:
        return None
    return session_row.active_result_version_id


def query_realtime_overlay(
    db: Session,
    *,
    camera_id: int,
    start: datetime,
    end: datetime,
) -> ResultOverlayRead:
    active_version_id = _active_realtime_result_version_id(db, camera_id=camera_id)
    return query_camera_result_overlay(
        db,
        camera_id=camera_id,
        start=start,
        end=end,
        result_version_id=active_version_id,
    )
```

```python
# apps/api/analysis/worker.py
def _set_stream_session_success(
    db: Session,
    *,
    job_id: int,
) -> None:
    stream_session = db.scalar(
        select(StreamSession).where(StreamSession.active_analysis_job_id == job_id)
    )
    if stream_session is None:
        return
    stream_session.analysis_state = "ready_with_overlay"
    stream_session.analysis_failure_stage = None
    stream_session.analysis_failure_reason = None
    db.add(stream_session)


def _set_stream_session_failure(
    db: Session,
    *,
    job_id: int,
    failure_stage: str,
    failure_reason: str,
) -> None:
    stream_session = db.scalar(
        select(StreamSession).where(StreamSession.active_analysis_job_id == job_id)
    )
    if stream_session is None:
        return
    stream_session.analysis_state = "video_only_degraded"
    stream_session.analysis_failure_stage = failure_stage
    stream_session.analysis_failure_reason = failure_reason
    db.add(stream_session)
```

```python
# apps/api/realtime/service.py
RealtimeChannelSummaryRead(
    camera_id=camera.id,
    camera_slug=camera.slug,
    display_name=camera.name,
    active_stream_session_id=active_session.id if active_session is not None else None,
    stream_status=active_session.status if active_session is not None else camera.status,
    recording_health=recording_status.health if recording_status is not None else "missing",
    result_freshness=_result_freshness(result_status, now=now),
    analysis_state=active_session.analysis_state if active_session is not None else "stopped",
    analysis_origin=active_session.analysis_origin if active_session is not None else None,
    active_result_version_id=active_session.active_result_version_id if active_session is not None else None,
    active_analysis_job_id=active_session.active_analysis_job_id if active_session is not None else None,
    analysis_failure_stage=active_session.analysis_failure_stage if active_session is not None else None,
    analysis_failure_reason=active_session.analysis_failure_reason if active_session is not None else None,
    alert_count=alert_count,
    latest_detection_count=int(latest_frame_summary["latest_detection_count"]),
    latest_track_count=int(latest_frame_summary["latest_track_count"]),
    focus_recommended=focus_recommended,
    latest_error=_coalesce_error(active_session.last_error if active_session else None, camera.last_error),
    history_handoff_url=history_handoff_url,
    focused=False,
)
```

- [ ] **Step 4: Run the result-resolution tests and verify they pass**

Run:

```bash
uv run pytest tests/system/test_results_service.py -k "active_stream_session_result_version or worker_success_marks_stream_session_overlay_ready" -v
```

Expected: PASS

- [ ] **Step 5: Commit the backend read-model wiring**

```bash
git add apps/api/analysis/worker.py apps/api/results/service.py apps/api/realtime/service.py tests/system/test_results_service.py
git commit -m "feat: wire auto analysis state into realtime reads"
```

## Task 4: Surface Analysis State in `/devices` and `/realtime`

**Files:**
- Modify: `apps/web/src/devices/types.ts`
- Modify: `apps/web/src/pages/DevicesPage.tsx`
- Modify: `apps/web/src/realtime/types.ts`
- Modify: `apps/web/src/pages/RealtimePage.tsx`
- Modify: `apps/web/src/pages/DevicesPage.test.tsx`
- Modify: `apps/web/src/pages/RealtimePage.test.tsx`

- [ ] **Step 1: Write the failing frontend tests**

```tsx
test("shows startup analysis state on the devices page", async () => {
  server.use(
    http.get("http://localhost:8000/api/v1/devices/stream-sessions", () =>
      jsonResponse([
        {
          id: 5,
          camera_id: 1,
          status: "running",
          health_state: "healthy",
          reconnect_attempts: 0,
          reconnect_backoff_seconds: 2,
          normalized_source: { resolved_uri: "runtime/demo/streams/my14cams/1.mp4" },
          analysis_state: "starting_analysis",
          analysis_origin: "auto_startup",
          active_result_version_id: 12,
          active_analysis_job_id: 44,
          analysis_failure_stage: null,
          analysis_failure_reason: null,
          last_error: null,
          started_at: "2026-04-03T08:00:00Z",
          last_heartbeat_at: "2026-04-03T08:00:02Z",
          stopped_at: null,
        },
      ]),
    ),
  );

  render(<DevicesPage accessToken="token" canManageDevices />);

  expect(await screen.findByText("Analysis in progress")).toBeInTheDocument();
  expect(screen.getByText("auto startup")).toBeInTheDocument();
});


test("shows analyzing banner while overlay is not ready on realtime page", async () => {
  mockGetRealtimeDashboard.mockResolvedValue({
    channels: [
      {
        camera_id: 1,
        camera_slug: "demo-01",
        display_name: "Demo 01",
        active_stream_session_id: 5,
        stream_status: "running",
        recording_health: "healthy",
        result_freshness: "missing",
        analysis_state: "starting_analysis",
        analysis_origin: "auto_startup",
        active_result_version_id: 12,
        active_analysis_job_id: 44,
        analysis_failure_stage: null,
        analysis_failure_reason: null,
        alert_count: 0,
        latest_detection_count: 0,
        latest_track_count: 0,
        focus_recommended: false,
        latest_error: null,
        history_handoff_url: "/history?camera_id=1",
        focused: true,
      },
    ],
    focus: createFocusState(),
    events: [],
    media: [createPrimaryMediaDescriptor()],
    server_time: "2026-04-03T08:00:00Z",
    ws_ticket: "ticket",
  });

  render(<RealtimePage accessToken="token" />);

  expect(await screen.findByText("Analyzing stream, overlay will appear when ready.")).toBeInTheDocument();
});
```

- [ ] **Step 2: Run the frontend tests and verify they fail**

Run:

```bash
npm --prefix apps/web test -- --run src/pages/DevicesPage.test.tsx src/pages/RealtimePage.test.tsx
```

Expected: FAIL because the frontend types and components do not know about `analysis_state`.

- [ ] **Step 3: Implement the UI state rendering**

```ts
// apps/web/src/devices/types.ts
export type SessionAnalysisState =
  | "ready_with_overlay"
  | "starting_analysis"
  | "video_only_degraded"
  | "stopped";

export type StreamSession = {
  id: number;
  camera_id: number;
  status: SessionStatus;
  health_state: string;
  reconnect_attempts: number;
  reconnect_backoff_seconds: number;
  normalized_source: Record<string, unknown>;
  analysis_state: SessionAnalysisState;
  analysis_origin: string | null;
  active_result_version_id: number | null;
  active_analysis_job_id: number | null;
  analysis_failure_stage: string | null;
  analysis_failure_reason: string | null;
  last_error: string | null;
  started_at: string;
  last_heartbeat_at: string | null;
  stopped_at: string | null;
};
```

```tsx
// apps/web/src/pages/DevicesPage.tsx
function formatAnalysisStateLabel(session: StreamSession | undefined) {
  switch (session?.analysis_state) {
    case "ready_with_overlay":
      return "Analysis ready";
    case "starting_analysis":
      return "Analysis in progress";
    case "video_only_degraded":
      return "Video only";
    default:
      return "Analysis stopped";
  }
}

function formatAnalysisStateDetail(session: StreamSession | undefined) {
  if (session?.analysis_state === "starting_analysis") {
    return "Platform is extracting frames and preparing BoxMOT overlay.";
  }
  if (session?.analysis_state === "video_only_degraded") {
    return session.analysis_failure_reason ?? "Analysis failed while video remained available.";
  }
  if (session?.analysis_state === "ready_with_overlay") {
    return session.analysis_origin === "demo_fixed_camera"
      ? "Using prepared demo cache."
      : "Overlay is active for the current session.";
  }
  return "No analysis is active for this session.";
}
```

```ts
// apps/web/src/realtime/types.ts
export type RealtimeChannelSummary = {
  camera_id: number;
  camera_slug: string;
  display_name: string;
  active_stream_session_id: number | null;
  stream_status: string;
  recording_health: string;
  result_freshness: string;
  analysis_state: "ready_with_overlay" | "starting_analysis" | "video_only_degraded" | "stopped";
  analysis_origin: string | null;
  active_result_version_id: number | null;
  active_analysis_job_id: number | null;
  analysis_failure_stage: string | null;
  analysis_failure_reason: string | null;
  alert_count: number;
  latest_detection_count: number;
  latest_track_count: number;
  focus_recommended: boolean;
  latest_error: string | null;
  history_handoff_url: string;
  focused: boolean;
};
```

```tsx
// apps/web/src/pages/RealtimePage.tsx
const activeAnalysisState = activeChannel?.analysis_state ?? "stopped";
const activeAnalysisFailureReason = activeChannel?.analysis_failure_reason ?? null;

{activeAnalysisState === "starting_analysis" ? (
  <p className="primary-stage__status" role="status">
    Analyzing stream, overlay will appear when ready.
  </p>
) : null}

{activeAnalysisState === "video_only_degraded" ? (
  <p className="primary-stage__status" role="alert">
    Overlay unavailable: {activeAnalysisFailureReason ?? "analysis failed while video stayed online."}
  </p>
) : null}
```

- [ ] **Step 4: Run the frontend tests and verify they pass**

Run:

```bash
npm --prefix apps/web test -- --run src/pages/DevicesPage.test.tsx src/pages/RealtimePage.test.tsx
```

Expected: PASS

- [ ] **Step 5: Commit the UI**

```bash
git add apps/web/src/devices/types.ts apps/web/src/pages/DevicesPage.tsx apps/web/src/realtime/types.ts apps/web/src/pages/RealtimePage.tsx apps/web/src/pages/DevicesPage.test.tsx apps/web/src/pages/RealtimePage.test.tsx
git commit -m "feat: surface realtime analysis state in devices and dashboard"
```

## Task 5: Update Docs and Run End-to-End Verification

**Files:**
- Modify: `README.md`
- Modify: `tests/system/test_runtime_files.py`

- [ ] **Step 1: Write the failing docs expectation test**

```python
from pathlib import Path


def test_readme_mentions_demo_cache_bootstrap() -> None:
    readme = Path("README.md").read_text(encoding="utf-8")
    assert "CITYMOT_DEMO_CACHE_ENABLED" in readme
    assert "CITYMOT_DEMO_CACHE_CAMERA_IDS" in readme
    assert "Starting a camera session from /devices automatically bootstraps analysis" in readme
```

- [ ] **Step 2: Run the docs test and verify it fails**

Run:

```bash
uv run pytest tests/system/test_runtime_files.py -k "demo_cache_bootstrap" -v
```

Expected: FAIL because README does not yet describe the new behavior.

- [ ] **Step 3: Update README workflow documentation**

```md
## Automatic Realtime Analysis Bootstrap

Starting a camera session from `/devices` automatically bootstraps analysis.

- If `CITYMOT_DEMO_CACHE_ENABLED=true` and the camera slug is listed in `CITYMOT_DEMO_CACHE_CAMERA_IDS`, the session first tries the fixed demo cache slug `<camera-slug>-demo-cache`.
- If the fixed demo cache does not exist, the platform creates an automatic BoxMOT startup job and `/realtime` shows an analyzing state until overlay results arrive.
- Automatic startup analysis keeps the frozen baseline:
  - detector: `yolov8m_pretrain_crowdhuman`
  - reid: `osnet_x0_25_msmt17`
  - tracker: `bytetrack`
```

- [ ] **Step 4: Run focused verification**

Run:

```bash
uv run pytest tests/system/test_analysis_models.py -k "auto_startup_analysis_contract or auto_realtime_analysis_settings or auto_realtime_migration" -v
uv run pytest tests/system/test_stream_sessions.py -k "fixed_demo_cache_without_creating_auto_job or queues_auto_startup_job_when_demo_cache_missing" -v
uv run pytest tests/system/test_results_service.py -k "active_stream_session_result_version or worker_success_marks_stream_session_overlay_ready" -v
npm --prefix apps/web test -- --run src/pages/DevicesPage.test.tsx src/pages/RealtimePage.test.tsx
```

Expected:

- all targeted pytest commands PASS
- frontend Vitest run PASS

- [ ] **Step 5: Commit docs and final verification**

```bash
git add README.md
git commit -m "docs: describe automatic realtime analysis bootstrap"
```

## Self-Review

- **Spec coverage:** The plan covers automatic `/devices` bootstrap, fixed `demo-01` through `demo-14` reuse, truthful analyzing/degraded frontend states, worker completion updates, and continued `/history` result-version compatibility by keeping result versions active on stream sessions.
- **Placeholder scan:** Removed vague phrases from the design and replaced them with explicit fields, filenames, commands, and slug conventions.
- **Type consistency:** The plan consistently uses `analysis_state`, `analysis_origin`, `active_result_version_id`, `active_analysis_job_id`, `analysis_failure_stage`, and `analysis_failure_reason` across models, APIs, and frontend types.
