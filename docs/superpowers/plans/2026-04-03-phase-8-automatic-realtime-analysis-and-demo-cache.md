# Automatic Realtime Analysis and Demo Cache Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `/devices` session start automatically bootstrap analysis so new streams can enter the BoxMOT detection/tracking flow, while fixed `demo-01` through `demo-14` cameras can immediately reuse prepared cache and show overlay without recomputation.

**Architecture:** Persist per-session analysis state and active result-version identity on `stream_sessions`, then add a backend bootstrap layer that runs on session start. The bootstrap must follow the spec's full decision order: fixed demo-cache reuse, reusable active realtime result reuse, automatic `auto_startup` job creation, then explicit degraded fallback if bootstrap itself fails. `/devices`, `/realtime`, and `/history` consume explicit session and result-version state so the UI never has to infer analysis readiness from missing boxes alone.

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
- The demonstration optimization is limited to the fixed 14 demo cameras.
- The platform must not create duplicate automatic analysis jobs for the same camera and active session while one is already queued or processing.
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
  Responsibility: add demo-cache runtime flags and validate that configured demo-cache camera ids stay within `demo-01` through `demo-14`.
- Create: `apps/api/analysis/bootstrap.py`
  Responsibility: decide fixed demo-cache hit vs reusable active realtime result hit vs `auto_startup` job creation, with explicit degraded fallback when bootstrap fails.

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
  Responsibility: resolve the active result version from the current stream session for realtime overlay and result-status queries, and preserve explicit no-active-version vs no-coverage distinctions.
- Modify: `apps/api/realtime/schemas.py`
  Responsibility: expose analysis-state fields, explicit overlay status, and active result-version identity on channel summaries.
- Modify: `apps/api/realtime/service.py`
  Responsibility: include analysis-state fields and explicit overlay status in dashboard snapshots and channel refresh events.
- Modify: `apps/api/history/schemas.py`
  Responsibility: expose the active monitoring result version and mark whether a selected version is the active monitoring version or a manual alternate.
- Modify: `apps/api/history/service.py`
  Responsibility: default `/history` to the current session's active monitoring result version when appropriate while preserving manual version switching.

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
- Modify: `apps/web/src/history/types.ts`
  Responsibility: add active-monitoring result-version flags for the version-aware history workspace.
- Modify: `apps/web/src/history/HistoryResultVersionPanel.tsx`
  Responsibility: show whether a result version is the active monitoring version or a manual alternate.
- Modify: `apps/web/src/pages/HistoryPage.tsx`
  Responsibility: respect the backend-selected active monitoring version while preserving manual switching.

### Tests and docs

- Modify: `tests/system/test_analysis_models.py`
  Responsibility: cover new enums, nullable requester, stream-session analysis columns, and settings defaults.
- Modify: `tests/system/test_stream_sessions.py`
  Responsibility: cover demo-cache hit and automatic startup job creation.
- Modify: `tests/system/test_results_service.py`
  Responsibility: verify realtime overlay and status queries follow the session’s active result version and preserve explicit overlay-status distinctions.
- Modify: `tests/system/test_history_api.py`
  Responsibility: verify `/history` defaults to the active monitoring result version and still exposes manual alternate versions.
- Modify: `tests/system/test_runtime_files.py`
  Responsibility: verify README documents the new startup bootstrap and demo-cache settings.
- Modify: `apps/web/src/pages/DevicesPage.test.tsx`
  Responsibility: verify `/devices` shows analyzing and ready states.
- Modify: `apps/web/src/pages/RealtimePage.test.tsx`
  Responsibility: verify `/realtime` shows the startup-analysis banner, truthful degraded states, and explicit no-result / no-coverage messaging.
- Modify: `apps/web/src/pages/HistoryPage.test.tsx`
  Responsibility: verify `/history` labels the active monitoring result version separately from manual alternates.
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
from pydantic import ValidationError
from sqlalchemy import create_engine, inspect

from apps.api.analysis import ANALYSIS_JOB_TYPES
from apps.api.db.base import Base
from apps.api.db.models import AnalysisJob, StreamSession
from apps.api.settings import Settings, get_settings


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


def test_auto_realtime_analysis_settings_reject_non_fixed_demo_camera_ids(monkeypatch) -> None:
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_CAMERA_IDS", '["lab-cam-01"]')
    get_settings.cache_clear()

    with pytest.raises(ValidationError, match="demo-01 through demo-14"):
        Settings(_env_file=None)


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
FIXED_DEMO_CAMERA_IDS = tuple(f"demo-{index:02d}" for index in range(1, 15))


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

    @field_validator("demo_cache_camera_ids")
    @classmethod
    def validate_demo_cache_camera_ids(cls, value: list[str]) -> list[str]:
        invalid = [camera_id for camera_id in value if camera_id not in FIXED_DEMO_CAMERA_IDS]
        if invalid:
            raise ValueError("CITYMOT_DEMO_CACHE_CAMERA_IDS only supports demo-01 through demo-14")
        return value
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

## Task 2: Add `/devices` Startup Bootstrap Decision Order and Failure Fallback

**Files:**
- Create: `apps/api/analysis/bootstrap.py`
- Modify: `apps/api/analysis/service.py`
- Modify: `apps/api/devices/session_service.py`
- Modify: `tests/system/test_stream_sessions.py`

- [ ] **Step 1: Write the failing bootstrap and idempotency tests**

```python
def test_start_stream_session_binds_fixed_demo_cache_without_creating_auto_job(
    configured_db: str,
    monkeypatch,
) -> None:
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_ENABLED", "true")
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_CAMERA_IDS", '["demo-01"]')
    get_settings.cache_clear()

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="edge-1", name="Edge 1", node_type="single_machine")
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


def test_bootstrap_stream_session_analysis_reuses_current_active_monitoring_result_before_creating_auto_job(
    configured_db: str,
) -> None:
    with SessionLocal() as session:
        edge_node = EdgeNode(slug="edge-1", name="Edge 1", node_type="single_machine")
        camera = Camera(
            slug="lab-cam-01",
            name="Lab Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri="runtime/demo/streams/my14cams/2.mp4",
        )
        reusable_version = AnalysisResultVersion(
            slug="realtime-lab-cam-01-session-4",
            source_type="realtime",
            display_name="Realtime Lab Cam 01 Session 4",
            is_active=True,
        )
        session.add_all([edge_node, camera, reusable_version])
        session.flush()

        ingest_batch = ResultIngestBatch(
            analysis_result_version_id=reusable_version.id,
            camera_id=camera.id,
            stream_session_id=1,
            dataset_slug="session-demo-01",
            batch_sequence=1,
            payload_checksum="checksum",
            dataset_started_at=datetime.now(UTC),
            frame_count=1,
            status="accepted",
        )
        session.add(ingest_batch)
        session.flush()
        session.add(
            FrameResult(
                analysis_result_version_id=reusable_version.id,
                ingest_batch_id=ingest_batch.id,
                camera_id=camera.id,
                stream_session_id=1,
                dataset_slug="session-demo-01",
                source_frame_index=1,
                source_timestamp_ms=0,
                absolute_timestamp=datetime.now(UTC),
                alignment_status="aligned",
                raw_detections=[],
                raw_events=[],
            )
        )
        current_stream_session = StreamSession(
            camera=camera,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"resolved_uri": "runtime/demo/streams/my14cams/2.mp4"},
            analysis_state="ready_with_overlay",
            analysis_origin="auto_startup",
            active_result_version_id=reusable_version.id,
            active_analysis_job_id=None,
        )
        next_stream_session = StreamSession(
            camera=camera,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"resolved_uri": "runtime/demo/streams/my14cams/2.mp4"},
            analysis_state="stopped",
            analysis_origin=None,
            active_result_version_id=None,
            active_analysis_job_id=None,
        )
        session.add_all([current_stream_session, next_stream_session])
        session.commit()

        bootstrap_stream_session_analysis(
            session,
            camera=camera,
            stream_session=next_stream_session,
        )
        session.refresh(next_stream_session)

        assert next_stream_session.analysis_state == "ready_with_overlay"
        assert next_stream_session.analysis_origin == "reused_realtime"
        assert next_stream_session.active_result_version_id == reusable_version.id
        assert next_stream_session.active_analysis_job_id is None
        assert session.scalar(select(func.count(AnalysisJob.id))) == 0


def test_start_stream_session_queues_auto_startup_job_when_no_reusable_result_exists(
    configured_db: str,
    monkeypatch,
) -> None:
    monkeypatch.setenv("CITYMOT_DEMO_CACHE_ENABLED", "false")
    get_settings.cache_clear()

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="edge-1", name="Edge 1", node_type="single_machine")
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


def test_bootstrap_stream_session_analysis_reuses_existing_queued_or_processing_job_for_same_active_session(
    configured_db: str,
) -> None:
    with SessionLocal() as session:
        edge_node = EdgeNode(slug="edge-1", name="Edge 1", node_type="single_machine")
        camera = Camera(
            slug="lab-cam-03",
            name="Lab Camera 03",
            edge_node=edge_node,
            source_type="file",
            source_uri="runtime/demo/streams/my14cams/4.mp4",
        )
        stream_session = StreamSession(
            camera=camera,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"resolved_uri": "runtime/demo/streams/my14cams/4.mp4"},
            analysis_state="stopped",
            analysis_origin=None,
            active_result_version_id=None,
            active_analysis_job_id=None,
        )
        session.add_all([edge_node, camera, stream_session])
        session.commit()

        bootstrap_stream_session_analysis(
            session,
            camera=camera,
            stream_session=stream_session,
        )
        session.refresh(stream_session)
        first_job_id = stream_session.active_analysis_job_id

        bootstrap_stream_session_analysis(
            session,
            camera=camera,
            stream_session=stream_session,
        )
        session.refresh(stream_session)

        assert stream_session.active_analysis_job_id == first_job_id

        existing_job = session.get(AnalysisJob, first_job_id)
        assert existing_job is not None
        existing_job.status = "processing"
        session.add(existing_job)
        session.commit()

        bootstrap_stream_session_analysis(
            session,
            camera=camera,
            stream_session=stream_session,
        )
        session.refresh(stream_session)

        assert stream_session.active_analysis_job_id == first_job_id
        assert session.scalar(select(func.count(AnalysisJob.id)).where(AnalysisJob.primary_camera_id == camera.id)) == 1


def test_start_stream_session_marks_video_only_degraded_when_bootstrap_job_creation_fails(
    configured_db: str,
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "apps.api.analysis.bootstrap.create_auto_startup_analysis_job",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("bootstrap failed")),
    )

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="edge-1", name="Edge 1", node_type="single_machine")
        camera = Camera(
            slug="lab-cam-02",
            name="Lab Camera 02",
            edge_node=edge_node,
            source_type="file",
            source_uri="runtime/demo/streams/my14cams/3.mp4",
        )
        session.add_all([edge_node, camera])
        session.commit()

        stream_session = start_stream_session(session, camera.id)
        session.refresh(stream_session)

        assert stream_session.status == "running"
        assert stream_session.analysis_state == "video_only_degraded"
        assert stream_session.analysis_origin == "bootstrap_failed"
        assert stream_session.active_result_version_id is None
        assert stream_session.active_analysis_job_id is None
        assert stream_session.analysis_failure_stage == "bootstrap"
        assert "bootstrap failed" in (stream_session.analysis_failure_reason or "")
```

- [ ] **Step 2: Run the stream-session bootstrap tests and verify they fail**

Run:

```bash
uv run pytest tests/system/test_stream_sessions.py -k "fixed_demo_cache_without_creating_auto_job or reuses_current_active_monitoring_result_before_creating_auto_job or queues_auto_startup_job_when_no_reusable_result_exists or reuses_existing_queued_or_processing_job_for_same_active_session or marks_video_only_degraded_when_bootstrap_job_creation_fails" -v
```

Expected: FAIL because no analysis bootstrap runs during `start_stream_session`, there is no safe reusable active-monitoring result path, duplicate queued jobs are not coalesced, and bootstrap failures are not projected onto the stream session.

- [ ] **Step 3: Implement the full bootstrap decision order and active-session idempotency**

```python
# apps/api/analysis/service.py
def find_reusable_active_monitoring_result_version(
    db: Session,
    *,
    camera_id: int,
) -> AnalysisResultVersion | None:
    return db.scalar(
        select(AnalysisResultVersion)
        .where(
            AnalysisResultVersion.source_type == "realtime",
            AnalysisResultVersion.is_active.is_(True),
            exists(
                select(FrameResult.id).where(
                    FrameResult.camera_id == camera_id,
                    FrameResult.analysis_result_version_id == AnalysisResultVersion.id,
                )
            ),
            exists(
                select(StreamSession.id).where(
                    StreamSession.camera_id == camera_id,
                    StreamSession.active_result_version_id == AnalysisResultVersion.id,
                    StreamSession.analysis_state == "ready_with_overlay",
                    StreamSession.stopped_at.is_(None),
                )
            ),
        )
        .order_by(AnalysisResultVersion.created_at.desc(), AnalysisResultVersion.id.desc())
    )


def create_auto_startup_analysis_job(
    db: Session,
    *,
    camera_id: int,
    camera_slug: str,
    stream_session_id: int,
) -> AnalysisJobRead:
    existing_job = db.scalar(
        select(AnalysisJob)
        .where(
            AnalysisJob.primary_camera_id == camera_id,
            AnalysisJob.job_type == "auto_startup",
            AnalysisJob.requested_note == f"auto_startup:{stream_session_id}",
            AnalysisJob.status.in_(("queued", "processing")),
        )
        .order_by(AnalysisJob.id.desc())
    )
    if existing_job is not None:
        return _job_to_read(db, existing_job)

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
# apps/api/analysis/bootstrap.py
def bootstrap_stream_session_analysis(
    db: Session,
    *,
    camera: Camera,
    stream_session: StreamSession,
) -> StreamSession:
    try:
        fixed_cache = _resolve_fixed_demo_cache_result_version(db, camera=camera)
        if fixed_cache is not None:
            return _bind_ready_result(
                db,
                stream_session=stream_session,
                result_version=fixed_cache,
                origin="demo_fixed_camera",
            )

        reusable_result = find_reusable_active_monitoring_result_version(db, camera_id=camera.id)
        if reusable_result is not None:
            return _bind_ready_result(
                db,
                stream_session=stream_session,
                result_version=reusable_result,
                origin="reused_realtime",
            )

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
    except Exception as exc:
        stream_session.analysis_state = "video_only_degraded"
        stream_session.analysis_origin = "bootstrap_failed"
        stream_session.active_analysis_job_id = None
        stream_session.active_result_version_id = None
        stream_session.analysis_failure_stage = "bootstrap"
        stream_session.analysis_failure_reason = str(exc)

    db.add(stream_session)
    db.commit()
    db.refresh(stream_session)
    return stream_session
```

```python
# apps/api/devices/session_service.py
def start_stream_session(db: Session, camera_id: int) -> StreamSession:
    runtime_manager.start_session(
        RuntimeSessionDescriptor(
            camera_id=camera.id,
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
    stream_session = bootstrap_stream_session_analysis(
        db,
        camera=camera,
        stream_session=stream_session,
    )
    try:
        publish_realtime_dashboard_refreshes(camera.id)
    except Exception:
        LOGGER.exception("Failed to publish realtime dashboard refresh for started camera %s", camera.id)
    return stream_session
```

- [ ] **Step 4: Run the bootstrap tests and verify they pass**

Run:

```bash
uv run pytest tests/system/test_stream_sessions.py -k "fixed_demo_cache_without_creating_auto_job or reuses_current_active_monitoring_result_before_creating_auto_job or queues_auto_startup_job_when_no_reusable_result_exists or reuses_existing_queued_or_processing_job_for_same_active_session or marks_video_only_degraded_when_bootstrap_job_creation_fails" -v
```

Expected: PASS

- [ ] **Step 5: Commit the bootstrap layer**

```bash
git add apps/api/analysis/bootstrap.py apps/api/analysis/service.py apps/api/devices/session_service.py tests/system/test_stream_sessions.py
git commit -m "feat: bootstrap analysis on session start"
```

## Task 3: Make Worker Completion Activate Session Results and Publish Truthful Realtime State

**Files:**
- Modify: `apps/api/analysis/worker.py`
- Modify: `apps/api/results/service.py`
- Modify: `apps/api/realtime/schemas.py`
- Modify: `apps/api/realtime/service.py`
- Modify: `tests/system/test_results_service.py`
- Modify: `tests/system/test_realtime_api.py`

- [ ] **Step 1: Write the failing backend read-model tests**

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
        session.add(realtime_version)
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


def test_auto_startup_worker_success_updates_session_and_publishes_refresh(configured_db: str, monkeypatch) -> None:
    published_camera_ids: list[int] = []
    monkeypatch.setattr(
        "apps.api.analysis.worker.publish_realtime_dashboard_refreshes",
        lambda camera_id: published_camera_ids.append(camera_id),
    )
    with SessionLocal() as session:
        camera = Camera(slug="demo-01", name="Demo 01", source_type="file", source_uri="video.mp4")
        target_version = AnalysisResultVersion(
            slug="realtime-demo-01-session-9",
            source_type="realtime",
            display_name="Realtime Demo 01 Session 9",
            is_active=True,
        )
        session.add_all([camera, target_version])
        session.flush()

        job = AnalysisJob(
            requested_by_user_id=None,
            job_type="auto_startup",
            status="queued",
            primary_camera_id=camera.id,
            requested_camera_ids=[camera.id],
            requested_anchor_at=datetime.now(UTC),
            window_start=datetime.now(UTC),
            window_end=datetime.now(UTC) + timedelta(seconds=1),
            base_result_version_id=None,
            target_result_version_id=target_version.id,
        )
        session.add(job)
        session.flush()

        stream_session = StreamSession(
            camera_id=camera.id,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=1,
            normalized_source={"resolved_uri": "video.mp4"},
            analysis_state="starting_analysis",
            analysis_origin="auto_startup",
            active_result_version_id=target_version.id,
            active_analysis_job_id=job.id,
        )
        session.add(stream_session)
        session.commit()

        _set_stream_session_success(session, job_id=job.id)
        session.refresh(stream_session)

    assert stream_session.analysis_state == "ready_with_overlay"
    assert stream_session.analysis_failure_stage is None
    assert stream_session.analysis_failure_reason is None
    assert published_camera_ids == [stream_session.camera_id]


def test_realtime_channel_summary_preserves_overlay_status_distinctions(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, _stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)

    response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert response.status_code == 200
    payload = response.json()
    channel = next(item for item in payload["channels"] if item["camera_id"] == camera_id)
    assert channel["overlay_status"] == "no_result_coverage"
    assert channel["overlay_status_reason"] == "The active monitoring result version has no overlay coverage yet."
```

- [ ] **Step 2: Run the backend read-model tests and verify they fail**

Run:

```bash
uv run pytest tests/system/test_results_service.py -k "active_stream_session_result_version or worker_success_updates_session_and_publishes_refresh" -v
uv run pytest tests/system/test_realtime_api.py -k "overlay_status_distinctions" -v
```

Expected: FAIL because realtime overlay queries do not currently read `stream_sessions.active_result_version_id`, worker completion does not publish dashboard refreshes, and realtime channel summaries do not expose explicit overlay-status distinctions.

- [ ] **Step 3: Implement active-version resolution, refresh publication, and explicit overlay status**

```python
# apps/api/results/service.py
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
    return query_camera_result_overlay(
        db,
        camera_id=camera_id,
        start=start,
        end=end,
        result_version_id=_active_realtime_result_version_id(db, camera_id=camera_id),
    )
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
    overlay_status: Literal[
        "ready",
        "analysis_running",
        "analysis_failed",
        "no_active_result_version",
        "no_result_coverage",
    ]
    overlay_status_reason: str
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
# apps/api/realtime/service.py
def _derive_overlay_status(
    *,
    active_session: StreamSession | None,
    result_status: CameraResultStatusRead | None,
) -> tuple[str, str]:
    if active_session is None or active_session.status == "stopped":
        return "no_active_result_version", "No active monitoring result is bound to this camera."
    if active_session.analysis_state == "starting_analysis":
        return "analysis_running", "Analysis is running and overlay will appear when results are ready."
    if active_session.analysis_state == "video_only_degraded":
        return "analysis_failed", active_session.analysis_failure_reason or "Analysis failed while video remained live."
    if active_session.active_result_version_id is None:
        return "no_active_result_version", "The current stream session has no active monitoring result version."
    if result_status is None or result_status.latest_frame_timestamp is None:
        return "no_result_coverage", "The active monitoring result version has no overlay coverage yet."
    return "ready", "Overlay is ready for the current monitoring session."
```

```python
# apps/api/analysis/worker.py
def _set_stream_session_success(db: Session, *, job_id: int) -> None:
    stream_session = db.scalar(select(StreamSession).where(StreamSession.active_analysis_job_id == job_id))
    if stream_session is None:
        return
    stream_session.analysis_state = "ready_with_overlay"
    stream_session.analysis_origin = "auto_startup"
    stream_session.analysis_failure_stage = None
    stream_session.analysis_failure_reason = None
    db.add(stream_session)
    db.flush()
    publish_realtime_dashboard_refreshes(stream_session.camera_id)


def _set_stream_session_failure(db: Session, *, job_id: int, failure_stage: str, failure_reason: str) -> None:
    stream_session = db.scalar(select(StreamSession).where(StreamSession.active_analysis_job_id == job_id))
    if stream_session is None:
        return
    stream_session.analysis_state = "video_only_degraded"
    stream_session.analysis_failure_stage = failure_stage
    stream_session.analysis_failure_reason = failure_reason
    db.add(stream_session)
    db.flush()
    publish_realtime_dashboard_refreshes(stream_session.camera_id)
```

- [ ] **Step 4: Run the backend read-model tests and verify they pass**

Run:

```bash
uv run pytest tests/system/test_results_service.py -k "active_stream_session_result_version or worker_success_updates_session_and_publishes_refresh" -v
uv run pytest tests/system/test_realtime_api.py -k "overlay_status_distinctions" -v
```

Expected: PASS

- [ ] **Step 5: Commit the backend read-model wiring**

```bash
git add apps/api/analysis/worker.py apps/api/results/service.py apps/api/realtime/schemas.py apps/api/realtime/service.py tests/system/test_results_service.py tests/system/test_realtime_api.py
git commit -m "feat: publish truthful realtime analysis state"
```

## Task 4: Keep `/history` Version-Aware While Defaulting to the Active Monitoring Result

**Files:**
- Modify: `apps/api/history/schemas.py`
- Modify: `apps/api/history/service.py`
- Modify: `tests/system/test_history_api.py`

- [ ] **Step 1: Write the failing history-selection tests**

```python
def test_history_workspace_defaults_to_active_monitoring_result_version_when_query_omits_result_version(
    configured_app: TestClient,
    operator_token: str,
) -> None:
    response = configured_app.get(
        "/api/v1/history/workspace",
        params={"camera_id": 101},
        headers=bearer_headers(operator_token),
    )
    payload = response.json()

    assert response.status_code == 200
    assert payload["selected_result_version"]["id"] == payload["detail_summary"]["active_monitoring_result_version_id"]
    assert payload["selected_result_version"]["is_active_monitoring_version"] is True


def test_history_workspace_keeps_manual_alternate_versions_selectable(
    configured_app: TestClient,
    operator_token: str,
) -> None:
    response = configured_app.get(
        "/api/v1/history/workspace",
        params={"camera_id": 101, "result_version_id": 999},
        headers=bearer_headers(operator_token),
    )
    payload = response.json()

    assert response.status_code == 200
    assert payload["selected_result_version"]["id"] == 999
    assert payload["selected_result_version"]["is_active_monitoring_version"] is False
    assert payload["detail_summary"]["active_monitoring_result_version_id"] is not None
```

- [ ] **Step 2: Run the history-selection tests and verify they fail**

Run:

```bash
uv run pytest tests/system/test_history_api.py -k "active_monitoring_result_version" -v
```

Expected: FAIL because `/history` does not yet default to the stream session's active monitoring result version and does not distinguish that version from manual alternates.

- [ ] **Step 3: Implement active-monitoring version selection and flags**

```python
# apps/api/history/schemas.py
class HistoryResultVersionOptionRead(BaseModel):
    id: int
    slug: str
    source_type: str
    display_name: str
    availability_state: Literal["covered", "no_coverage", "incomplete", "degraded"]
    is_selectable: bool
    selected: bool
    is_active_monitoring_version: bool


class HistoryWorkspaceDetailSummaryRead(BaseModel):
    anchor_at: datetime
    window_start: datetime
    window_end: datetime
    primary_camera_id: int
    primary_camera_name: str
    result_version_id: int | None
    result_version_slug: str | None
    active_monitoring_result_version_id: int | None
    active_monitoring_result_version_slug: str | None
    alignment_warning_count_total: int
    notes: list[str]
```

```python
# apps/api/history/service.py
def _active_monitoring_result_version_id(
    db: Session,
    *,
    camera_id: int,
) -> int | None:
    active_session = db.scalar(
        select(StreamSession)
        .where(StreamSession.camera_id == camera_id, StreamSession.stopped_at.is_(None))
        .order_by(StreamSession.started_at.desc(), StreamSession.id.desc())
    )
    if active_session is None:
        return None
    return active_session.active_result_version_id


def build_history_workspace(
    db: Session,
    *,
    user_id: int,
    camera_ids: list[int] | None,
    anchor_at: datetime | None,
    primary_camera_id: int | None = None,
    result_version_id: int | None = None,
) -> HistoryWorkspaceSnapshotRead:
    active_monitoring_result_version_id = _active_monitoring_result_version_id(
        db,
        camera_id=primary_camera.id,
    )
    effective_result_version_id = result_version_id or active_monitoring_result_version_id
    version_options = [
        HistoryResultVersionOptionRead(
            id=version.id,
            slug=version.slug,
            source_type=version.source_type,
            display_name=version.display_name,
            availability_state=version.availability_state,
            is_selectable=version.availability_state != "degraded",
            selected=version.id == effective_result_version_id,
            is_active_monitoring_version=version.id == active_monitoring_result_version_id,
        )
        for version in available_versions
    ]
```

- [ ] **Step 4: Run the history-selection tests and verify they pass**

Run:

```bash
uv run pytest tests/system/test_history_api.py -k "active_monitoring_result_version" -v
```

Expected: PASS

- [ ] **Step 5: Commit the history backend update**

```bash
git add apps/api/history/schemas.py apps/api/history/service.py tests/system/test_history_api.py
git commit -m "feat: default history to active monitoring results"
```

## Task 5: Surface Analysis State in `/devices`, `/realtime`, and `/history`

**Files:**
- Modify: `apps/web/src/devices/types.ts`
- Modify: `apps/web/src/pages/DevicesPage.tsx`
- Modify: `apps/web/src/realtime/types.ts`
- Modify: `apps/web/src/pages/RealtimePage.tsx`
- Modify: `apps/web/src/history/types.ts`
- Modify: `apps/web/src/history/HistoryResultVersionPanel.tsx`
- Modify: `apps/web/src/pages/HistoryPage.tsx`
- Modify: `apps/web/src/pages/DevicesPage.test.tsx`
- Modify: `apps/web/src/pages/RealtimePage.test.tsx`
- Modify: `apps/web/src/pages/HistoryPage.test.tsx`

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


test("shows explicit overlay status on realtime page while analysis is running", async () => {
  const dashboard = createDashboard(101);
  dashboard.channels = dashboard.channels.map((channel) =>
    channel.camera_id === 101
      ? Object.assign({}, channel, {
          analysis_state: "starting_analysis",
          overlay_status: "analysis_running",
          overlay_status_reason: "Analyzing stream, overlay will appear when ready.",
          analysis_origin: "auto_startup",
          active_result_version_id: 12,
          active_analysis_job_id: 44,
          analysis_failure_stage: null,
          analysis_failure_reason: null,
        })
      : channel,
  );
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(jsonResponse(dashboard));
  vi.stubGlobal("fetch", fetchMock);
  render(<RealtimePage accessToken="token" />);
  expect(await screen.findByText("Analyzing stream, overlay will appear when ready.")).toBeInTheDocument();
});


test("shows explicit no coverage messaging on realtime page", async () => {
  const dashboard = createDashboard(101);
  dashboard.channels = dashboard.channels.map((channel) =>
    channel.camera_id === 101
      ? Object.assign({}, channel, {
          analysis_state: "ready_with_overlay",
          overlay_status: "no_result_coverage",
          overlay_status_reason: "The active monitoring result version has no overlay coverage yet.",
          analysis_origin: "reused_realtime",
          active_result_version_id: 12,
          active_analysis_job_id: null,
          analysis_failure_stage: null,
          analysis_failure_reason: null,
        })
      : channel,
  );
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(jsonResponse(dashboard));
  vi.stubGlobal("fetch", fetchMock);
  render(<RealtimePage accessToken="token" />);
  expect(await screen.findByText("The active monitoring result version has no overlay coverage yet.")).toBeInTheDocument();
});


test("shows active monitoring badge in history result version panel", async () => {
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(
    jsonResponse(
      createHistoryWorkspace({
        available_result_versions: [
          {
            id: 9,
            slug: "realtime-demo-01-session-9",
            source_type: "realtime",
            display_name: "Realtime Demo 01 Session 9",
            availability_state: "covered",
            is_selectable: true,
            selected: true,
            is_active_monitoring_version: true,
          },
          {
            id: 12,
            slug: "offline-phase8-v1",
            source_type: "offline_reanalysis",
            display_name: "Offline Phase 8 V1",
            availability_state: "covered",
            is_selectable: true,
            selected: false,
            is_active_monitoring_version: false,
          },
        ],
      }),
    ),
  );
  vi.stubGlobal("fetch", fetchMock);
  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");
  expect(await screen.findByText("Active monitoring")).toBeInTheDocument();
  expect(screen.getByText("Manual alternate")).toBeInTheDocument();
});
```

- [ ] **Step 2: Run the frontend tests and verify they fail**

Run:

```bash
npm --prefix apps/web test -- --run src/pages/DevicesPage.test.tsx src/pages/RealtimePage.test.tsx src/pages/HistoryPage.test.tsx
```

Expected: FAIL because the frontend types and components do not yet know about `overlay_status`, `overlay_status_reason`, or the active-monitoring history version flags.

- [ ] **Step 3: Implement the UI state rendering**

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
  overlay_status:
    | "ready"
    | "analysis_running"
    | "analysis_failed"
    | "no_active_result_version"
    | "no_result_coverage";
  overlay_status_reason: string;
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
const activeOverlayStatus = activeChannel?.overlay_status ?? "no_active_result_version";
const activeOverlayStatusReason =
  activeChannel?.overlay_status_reason ?? "No active monitoring result is bound to this camera.";

{activeOverlayStatus !== "ready" ? (
  <p className="primary-stage__status" role={activeOverlayStatus === "analysis_failed" ? "alert" : "status"}>
    {activeOverlayStatusReason}
  </p>
) : null}
```

```ts
// apps/web/src/history/types.ts
export type HistoryResultVersionOption = {
  id: number;
  slug: string;
  source_type: "realtime" | "offline_reanalysis";
  display_name: string;
  availability_state: HistoryResultVersionAvailabilityState;
  is_selectable: boolean;
  selected: boolean;
  is_active_monitoring_version: boolean;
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
    active_monitoring_result_version_id: number | null;
    active_monitoring_result_version_slug: string | null;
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
    detail: boolean;
    search: boolean;
  };
  server_time: string;
};
```

```tsx
// apps/web/src/history/HistoryResultVersionPanel.tsx
function formatOptionRoleLabel(option: HistoryResultVersionOption) {
  return option.is_active_monitoring_version ? "Active monitoring" : "Manual alternate";
}

<div className="history-phase8-panel__list-meta">
  <span className="history-phase8-panel__badge">
    {option.source_type}
  </span>
  <span className="history-phase8-panel__badge">
    {formatOptionRoleLabel(option)}
  </span>
  <span className="history-phase8-panel__badge history-phase8-panel__badge--state">
    {option.availability_state}
  </span>
</div>
```

- [ ] **Step 4: Run the frontend tests and verify they pass**

Run:

```bash
npm --prefix apps/web test -- --run src/pages/DevicesPage.test.tsx src/pages/RealtimePage.test.tsx src/pages/HistoryPage.test.tsx
```

Expected: PASS

- [ ] **Step 5: Commit the UI**

```bash
git add apps/web/src/devices/types.ts apps/web/src/pages/DevicesPage.tsx apps/web/src/realtime/types.ts apps/web/src/pages/RealtimePage.tsx apps/web/src/history/types.ts apps/web/src/history/HistoryResultVersionPanel.tsx apps/web/src/pages/HistoryPage.tsx apps/web/src/pages/DevicesPage.test.tsx apps/web/src/pages/RealtimePage.test.tsx apps/web/src/pages/HistoryPage.test.tsx
git commit -m "feat: surface realtime analysis state in ui"
```

## Task 6: Update Docs and Run End-to-End Verification

**Files:**
- Modify: `README.md`
- Modify: `tests/system/test_runtime_files.py`

- [ ] **Step 1: Write the failing docs expectation test**

```python
def test_readme_mentions_auto_realtime_bootstrap_and_history_defaulting() -> None:
    readme = Path("README.md").read_text(encoding="utf-8")
    assert "CITYMOT_DEMO_CACHE_ENABLED" in readme
    assert "CITYMOT_DEMO_CACHE_CAMERA_IDS" in readme
    assert "Starting a camera session from /devices automatically bootstraps analysis" in readme
    assert "reusable active realtime result" in readme
    assert "demo-01 through demo-14" in readme
    assert "history defaults to the active monitoring result version" in readme
```

- [ ] **Step 2: Run the docs test and verify it fails**

Run:

```bash
uv run pytest tests/system/test_runtime_files.py -k "auto_realtime_bootstrap_and_history_defaulting" -v
```

Expected: FAIL because README does not yet describe the full startup decision order or the `/history` default-selection behavior.

- [ ] **Step 3: Update README workflow documentation**

```md
## Automatic Realtime Analysis Bootstrap

Starting a camera session from `/devices` automatically bootstraps analysis.

- If `CITYMOT_DEMO_CACHE_ENABLED=true` and the camera slug is listed in `CITYMOT_DEMO_CACHE_CAMERA_IDS`, the session first tries the fixed demo cache slug `<camera-slug>-demo-cache`.
- `CITYMOT_DEMO_CACHE_CAMERA_IDS` is intentionally limited to the fixed demonstration set `demo-01` through `demo-14`.
- If fixed demo cache is not available, the platform next tries a reusable active realtime result version for the same camera.
- If no reusable result exists, the platform creates an automatic BoxMOT startup job and `/realtime` shows an analyzing state until overlay results arrive.
- If an `auto_startup` job for the same camera and active session is already queued or processing, the platform reuses that job instead of creating a duplicate.
- If bootstrap fails, the video session can remain live while `/devices` and `/realtime` truthfully show degraded analysis state.
- `/history` remains version-aware, but defaults to the active monitoring result version when the operator does not manually choose an alternate version.
```

- [ ] **Step 4: Run focused verification**

Run:

```bash
uv run pytest tests/system/test_analysis_models.py -k "auto_startup_analysis_contract or auto_realtime_analysis_settings or auto_realtime_migration" -v
uv run pytest tests/system/test_stream_sessions.py -k "fixed_demo_cache_without_creating_auto_job or reuses_current_active_monitoring_result_before_creating_auto_job or queues_auto_startup_job_when_no_reusable_result_exists or reuses_existing_queued_or_processing_job_for_same_active_session or marks_video_only_degraded_when_bootstrap_job_creation_fails" -v
uv run pytest tests/system/test_results_service.py -k "active_stream_session_result_version or worker_success_updates_session_and_publishes_refresh" -v
uv run pytest tests/system/test_realtime_api.py -k "overlay_status_distinctions" -v
uv run pytest tests/system/test_history_api.py -k "active_monitoring_result_version" -v
npm --prefix apps/web test -- --run src/pages/DevicesPage.test.tsx src/pages/RealtimePage.test.tsx src/pages/HistoryPage.test.tsx
```

Expected:

- all targeted pytest commands PASS
- frontend Vitest run PASS

- [ ] **Step 5: Commit docs and final verification**

```bash
git add README.md tests/system/test_runtime_files.py
git commit -m "docs: describe automatic realtime analysis bootstrap"
```

## Self-Review

- **Spec coverage:** The revised plan now covers the full startup decision order from the raw spec: fixed demo cache limited to `demo-01` through `demo-14`, reusable active monitoring realtime result reuse, automatic startup job creation with no duplicate queued/processing jobs for the same active session, and explicit degraded fallback. It also adds explicit `/history` tasks so the active monitoring result version becomes the default selection without removing manual offline re-analysis and manual version switching.
- **Placeholder scan:** Removed the prior silent narrowing. The new tasks call out the missing reusable-result path, worker-triggered realtime refresh publication, explicit overlay-status distinctions, and `/history` active-monitoring labeling with exact file targets and commands.
- **Type consistency:** The plan consistently uses `analysis_state`, `analysis_origin`, `active_result_version_id`, `active_analysis_job_id`, `analysis_failure_stage`, `analysis_failure_reason`, `overlay_status`, `overlay_status_reason`, and `is_active_monitoring_version` across backend contracts, read models, and frontend types.
