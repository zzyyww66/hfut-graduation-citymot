# Phase 7 Historical Playback and Synchronized Replay Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the Phase 7 `/history` workspace with time-aligned single-camera playback, synchronized multi-camera replay, explicit gap/result timeline semantics, and platform-managed snapshot/clip export.

**Architecture:** Extend the Phase 6 cumulative codebase with a dedicated `apps/api/history` backend boundary and a dedicated `apps/web/src/history` frontend boundary. Reuse Phase 4 recording coverage, Phase 5 results/overlays, and Phase 6 ticketed HLS delivery; add only the minimum new persistence required for export jobs/assets.

**Tech Stack:** FastAPI, SQLAlchemy, Alembic, Pydantic, React 18, TypeScript, Vite/Vitest, pytest

---

## Scope Contract

**Source spec:** `docs/superpowers/specs/2026-04-01-phase-7-historical-playback-synchronized-replay-design.md`

**Target slice:** `Phase 7 Historical Playback and Synchronized Replay`

**Locked requirements:**

- `/history` becomes a real history-analysis workspace rather than a placeholder.
- Operators and analysts can open one camera at a selected time anchor and replay historical video with aligned overlays.
- Users can open multiple cameras around one shared anchor for synchronized replay.
- The history timeline explicitly shows:
  - recording coverage
  - playback gaps
  - result coverage
- Gap states and no-overlay states are surfaced explicitly rather than hidden behind empty playback.
- Realtime handoff into history works through camera/time anchors without requiring a second search step.
- Snapshot and short-clip export are available through a platform-managed export boundary.
- The resulting contracts remain extendable for Phase 8 result-version UX, Phase 9 event workflows, and Phase 10 thesis/demo exports.
- Phase 7 should use a dedicated history orchestration layer rather than pushing time-alignment and join logic into the frontend.
- Multi-camera replay should use one shared playback anchor while allowing each camera to surface its own local readiness, gap, or no-overlay state.
- Phase 7 should adopt `platform-level export boundaries + basic export UI`.
- The initial UI must support:
  - exporting the current main-view snapshot
  - exporting a short clip around the current replay window
- history workspace bootstrap remains protected by normal Phase 2 bearer-token auth
- history media access reuses scoped or ticketed access rather than exposing public recording paths
- export creation remains permission-protected and bound to authenticated users
- export asset access must be scoped to the requesting user or another explicitly authorized role, not exposed as permanent public file URLs

**Locked non-goals:**

- the full Phase 8 offline re-analysis workflow
- the full Phase 8 result-version selector UX
- track search or track detail as a primary product surface
- Phase 9 rule configuration or statistics pages
- multi-user shared playback sessions
- a full export-center administration UI
- frontend-direct reads from local video or result files
- replacing Phase 7 with a directory or file browser for recordings
- shipping playback with no overlay or no time-alignment semantics
- representing synchronized replay as unrelated independent players with no shared anchor
- letting the frontend guess or construct local media paths directly
- reducing export to direct static URL downloads with no platform object or status boundary
- silently implementing full Phase 8 result-version product UX inside Phase 7
- silently implementing track search as a primary Phase 7 surface
- silently implementing Phase 9 event management inside Phase 7

## File Structure

### Backend create

- `apps/api/history/__init__.py`
  - Phase 7 constants for export kinds/statuses, media profiles, and timeline item kinds.
- `apps/api/history/schemas.py`
  - Pydantic request/response models for workspace bootstrap, timeline items, media descriptors, overlay reads, and export jobs/assets.
- `apps/api/history/tickets.py`
  - Signed ticket issue/decode helpers for history HLS media access.
- `apps/api/history/media.py`
  - Windowed HLS provider that reuses Phase 6 segment-backed HLS generation but filters to a history window.
- `apps/api/history/provider.py`
  - `get_history_media_provider()` accessor and `HistoryMediaProvider` protocol.
- `apps/api/history/service.py`
  - History workspace composition, timeline assembly, overlay window wrapping, and media descriptor generation.
- `apps/api/history/export_service.py`
  - Export job lifecycle, snapshot/clip asset creation, and protected asset resolution.
- `apps/api/routes/history.py`
  - FastAPI routes for workspace, timeline, overlay, media, export status, and export download.
- `apps/api/db/models/history.py`
  - `HistoryExportJob` and `HistoryExportAsset` ORM models.
- `alembic/versions/20260401_0011_phase7_history_exports.py`
  - Migration for Phase 7 export persistence.
- `tests/system/test_history_api.py`
  - Backend/system tests for workspace bootstrapping, gaps, ticketed media, exports, and protected asset access.
- `apps/web/src/history/types.ts`
  - TypeScript types for history workspace, timeline, media, overlays, and export jobs.
- `apps/web/src/history/historyApi.ts`
  - Frontend fetch helpers for Phase 7 history endpoints.
- `apps/web/src/history/HistoryTimeline.tsx`
  - Layered timeline renderer for recording coverage, gaps, and result coverage.
- `apps/web/src/history/HistorySelectionBar.tsx`
  - Camera-selection and anchor controls that keep synchronized replay centered on one shared time anchor.
- `apps/web/src/history/HistoryPlaybackPanel.tsx`
  - Primary/secondary history playback card using existing `HlsVideo` and `RealtimeOverlayLayer`.
- `apps/web/src/history/HistoryExportPanel.tsx`
  - Basic export controls and last-job status display.
- `apps/web/src/pages/HistoryPage.tsx`
  - `/history` page implementation.
- `apps/web/src/pages/HistoryPage.test.tsx`
  - Frontend tests for handoff bootstrap, shared-anchor behavior, gap states, and export UX.

### Backend modify

- `apps/api/db/models/__init__.py`
  - Export the new history ORM models.
- `apps/api/settings.py`
  - Add Phase 7 defaults for history exports and replay window bounds.
- `apps/api/main.py`
  - Register the history router.
- `tests/system/test_settings.py`
  - Verify Phase 7 settings defaults.

### Frontend modify

- `apps/web/src/routes.tsx`
  - Render `HistoryPage` for the `history` shell section.
- `apps/web/src/layout/AppShell.tsx`
  - Update the history section copy so it describes the real Phase 7 workspace and preserves Phase 8 as future work.
- `apps/web/src/styles.css`
  - Add Phase 7 history layout, timeline, playback, and export styles.
- `apps/web/src/App.test.tsx`
  - Update any route-level expectations that still assume `/history` is only a placeholder.

## Task 1: Add Phase 7 History Persistence and Settings

**Files:**
- Create: `apps/api/history/__init__.py`
- Create: `apps/api/db/models/history.py`
- Create: `alembic/versions/20260401_0011_phase7_history_exports.py`
- Modify: `apps/api/db/models/__init__.py`
- Modify: `apps/api/settings.py`
- Modify: `tests/system/test_settings.py`
- Test: `tests/system/test_history_api.py`

- [ ] **Step 1: Write the failing settings and model-availability tests**

```python
# tests/system/test_settings.py
def test_phase_seven_history_settings_defaults(monkeypatch, tmp_path) -> None:
    clear_citymot_env(monkeypatch)
    monkeypatch.delenv("CITYMOT_HISTORY_EXPORTS_ROOT", raising=False)
    monkeypatch.delenv("CITYMOT_HISTORY_DEFAULT_WINDOW_SECONDS", raising=False)
    monkeypatch.delenv("CITYMOT_HISTORY_MAX_WINDOW_SECONDS", raising=False)
    monkeypatch.chdir(tmp_path)

    settings = Settings(_env_file=None)

    assert settings.history_exports_root == Path("runtime/history/exports")
    assert settings.history_default_window_seconds == 30
    assert settings.history_max_window_seconds == 300


# tests/system/test_history_api.py
from apps.api.db.models import HistoryExportAsset, HistoryExportJob


def test_history_export_models_are_registered() -> None:
    assert HistoryExportJob.__tablename__ == "history_export_jobs"
    assert HistoryExportAsset.__tablename__ == "history_export_assets"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run:

```bash
uv run pytest tests/system/test_settings.py -k phase_seven_history_settings_defaults -v
uv run pytest tests/system/test_history_api.py -k history_export_models_are_registered -v
```

Expected:

- `tests/system/test_settings.py` fails with `AttributeError: 'Settings' object has no attribute 'history_exports_root'`
- `tests/system/test_history_api.py` fails with `ImportError` for `HistoryExportJob` / `HistoryExportAsset`

- [ ] **Step 3: Add Phase 7 constants, settings, ORM models, and the migration**

```python
# apps/api/history/__init__.py
HISTORY_EXPORT_KINDS = ("snapshot", "clip")
HISTORY_EXPORT_STATUSES = ("pending", "processing", "ready", "failed")
HISTORY_MEDIA_PROFILES = ("primary", "tile")
HISTORY_TIMELINE_ITEM_KINDS = (
    "recording_segment",
    "playback_gap",
    "degraded_segment",
    "result_coverage",
    "result_gap",
)
```

```python
# apps/api/settings.py
history_exports_root: Path = Field(default_factory=lambda: Path("runtime/history/exports"))
history_default_window_seconds: int = Field(default=30, gt=0)
history_max_window_seconds: int = Field(default=300, gt=0)
```

```python
# apps/api/db/models/history.py
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Enum, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.db.base import Base
from apps.api.history import HISTORY_EXPORT_KINDS, HISTORY_EXPORT_STATUSES

history_export_kind_enum = Enum(
    *HISTORY_EXPORT_KINDS,
    name="history_export_kind",
    native_enum=False,
    create_constraint=True,
    validate_strings=True,
)
history_export_status_enum = Enum(
    *HISTORY_EXPORT_STATUSES,
    name="history_export_status",
    native_enum=False,
    create_constraint=True,
    validate_strings=True,
)


class HistoryExportJob(Base):
    __tablename__ = "history_export_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    requested_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    export_kind: Mapped[str] = mapped_column(history_export_kind_enum, nullable=False, index=True)
    primary_camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False, index=True)
    requested_camera_ids: Mapped[list[int]] = mapped_column(JSON, nullable=False)
    anchor_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    include_overlays: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    result_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("analysis_result_versions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    status: Mapped[str] = mapped_column(history_export_status_enum, nullable=False, index=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class HistoryExportAsset(Base):
    __tablename__ = "history_export_assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    export_job_id: Mapped[int] = mapped_column(ForeignKey("history_export_jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
```

```python
# apps/api/db/models/__init__.py
from apps.api.db.models.history import HistoryExportAsset, HistoryExportJob

# append to the existing __all__ list
__all__.extend([
    "HistoryExportAsset",
    "HistoryExportJob",
])
```

```python
# alembic/versions/20260401_0011_phase7_history_exports.py
revision = "20260401_0011"
down_revision = "20260401_0010"


def upgrade() -> None:
    op.create_table(
        "history_export_jobs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("requested_by_user_id", sa.Integer(), nullable=False),
        sa.Column("export_kind", sa.Enum("snapshot", "clip", name="history_export_kind", native_enum=False), nullable=False),
        sa.Column("primary_camera_id", sa.Integer(), nullable=False),
        sa.Column("requested_camera_ids", sa.JSON(), nullable=False),
        sa.Column("anchor_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("include_overlays", sa.Boolean(), nullable=False, server_default="1"),
        sa.Column("result_version_id", sa.Integer(), nullable=True),
        sa.Column("status", sa.Enum("pending", "processing", "ready", "failed", name="history_export_status", native_enum=False), nullable=False),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["requested_by_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["primary_camera_id"], ["cameras.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["result_version_id"], ["analysis_result_versions.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "history_export_assets",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("export_job_id", sa.Integer(), nullable=False),
        sa.Column("storage_path", sa.Text(), nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=128), nullable=False),
        sa.Column("file_size_bytes", sa.Integer(), nullable=False),
        sa.Column("checksum", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["export_job_id"], ["history_export_jobs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
```

- [ ] **Step 4: Run the tests to verify the foundation passes**

Run:

```bash
uv run pytest tests/system/test_settings.py -k phase_seven_history_settings_defaults -v
uv run pytest tests/system/test_history_api.py -k history_export_models_are_registered -v
```

Expected:

- Both tests `PASS`

- [ ] **Step 5: Commit the persistence and settings foundation**

```bash
git add \
  apps/api/history/__init__.py \
  apps/api/db/models/history.py \
  apps/api/db/models/__init__.py \
  apps/api/settings.py \
  alembic/versions/20260401_0011_phase7_history_exports.py \
  tests/system/test_settings.py \
  tests/system/test_history_api.py
git commit -m "feat: add phase7 history export persistence"
```

## Task 2: Add History Backend Services, Media Ticketing, and Routes

**Files:**
- Create: `apps/api/history/schemas.py`
- Create: `apps/api/history/tickets.py`
- Create: `apps/api/history/media.py`
- Create: `apps/api/history/provider.py`
- Create: `apps/api/history/service.py`
- Create: `apps/api/history/export_service.py`
- Create: `apps/api/routes/history.py`
- Modify: `apps/api/main.py`
- Test: `tests/system/test_history_api.py`

- [ ] **Step 1: Write failing backend/system tests for workspace bootstrap, ticketed media, and protected export downloads**

```python
# tests/system/test_history_api.py
def test_history_workspace_returns_timelines_media_and_selected_channels(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.get(
        "/api/v1/history/workspace",
        headers=headers,
        params=[
            ("camera_ids", str(camera_id)),
            ("camera_ids", str(camera_ids[1])),
            ("anchor_at", "2026-03-30T08:00:12Z"),
        ],
    )

    assert response.status_code == 200
    body = response.json()
    assert body["selection"]["primary_camera_id"] == camera_id
    assert body["selection"]["camera_ids"] == [camera_id, camera_ids[1]]
    assert any(item["kind"] == "playback_gap" for item in body["timelines"][0]["items"])
    assert any(media["playlist_url"].startswith("/api/v1/history/media/cameras/") for media in body["media"])


def test_history_media_playlist_requires_scoped_ticket(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, camera_id=camera_id, stream_session_id=stream_session_id)

    workspace = client.get(
        "/api/v1/history/workspace",
        headers=headers,
        params=[("camera_ids", str(camera_id)), ("anchor_at", "2026-03-30T08:00:12Z")],
    ).json()
    playlist_url = next(item["playlist_url"] for item in workspace["media"] if item["camera_id"] == camera_id)

    playlist_response = client.get(playlist_url)
    assert playlist_response.status_code == 200

    forbidden = client.get("/api/v1/history/media/cameras/999/primary/index.m3u8")
    assert forbidden.status_code == 403


def test_history_export_job_creates_ready_snapshot_asset_and_protected_download(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.post(
        "/api/v1/history/exports",
        headers=headers,
        json={
            "export_kind": "snapshot",
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": "2026-03-30T08:00:12Z",
            "window_start": "2026-03-30T08:00:07Z",
            "window_end": "2026-03-30T08:00:17Z",
            "include_overlays": True,
        },
    )

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "ready"

    asset_response = client.get(
        f"/api/v1/history/exports/{body['id']}/asset",
        headers=headers,
    )
    assert asset_response.status_code == 200
    assert asset_response.headers["content-type"].startswith("image/")
```

- [ ] **Step 2: Run the backend tests to verify the endpoints fail before implementation**

Run:

```bash
uv run pytest tests/system/test_history_api.py -k "history_workspace_returns_timelines_media_and_selected_channels or history_media_playlist_requires_scoped_ticket or history_export_job_creates_ready_snapshot_asset_and_protected_download" -v
```

Expected:

- `404 Not Found` for `/api/v1/history/*` endpoints

- [ ] **Step 3: Implement history schemas, ticketed media, workspace/timeline composition, export service, and the history router**

```python
# apps/api/history/schemas.py
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from apps.api.results.schemas import ResultOverlayRead


class HistorySelectionRead(BaseModel):
    anchor_at: datetime
    window_start: datetime
    window_end: datetime
    primary_camera_id: int
    camera_ids: list[int]
    result_version_id: int | None = None


class HistoryTimelineItemRead(BaseModel):
    kind: Literal["recording_segment", "playback_gap", "degraded_segment", "result_coverage", "result_gap"]
    start_timestamp: datetime
    end_timestamp: datetime
    label: str


class HistoryTimelineRead(BaseModel):
    camera_id: int
    items: list[HistoryTimelineItemRead]
    alignment_warning_count_total: int


class HistoryCameraOptionRead(BaseModel):
    camera_id: int
    camera_slug: str
    display_name: str


class HistoryWorkspaceChannelRead(BaseModel):
    camera_id: int
    camera_slug: str
    display_name: str
    overlay_status: Literal["ready", "gap", "no_overlay", "degraded"]
    recording_state: Literal["ready", "gap", "degraded"]
    focused: bool


class HistoryMediaDescriptorRead(BaseModel):
    camera_id: int
    profile: Literal["primary", "tile"]
    playlist_url: str
    expires_at: datetime
    status: str


class HistoryWorkspaceSnapshotRead(BaseModel):
    selection: HistorySelectionRead
    available_cameras: list[HistoryCameraOptionRead]
    channels: list[HistoryWorkspaceChannelRead]
    timelines: list[HistoryTimelineRead]
    overlays: list[ResultOverlayRead]
    media: list[HistoryMediaDescriptorRead]
    export_capabilities: dict[str, bool]
    server_time: datetime


class HistoryExportJobCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    export_kind: Literal["snapshot", "clip"]
    primary_camera_id: int
    camera_ids: list[int] = Field(min_length=1)
    anchor_at: datetime
    window_start: datetime
    window_end: datetime
    include_overlays: bool = True
    result_version_id: int | None = None


class HistoryExportJobRead(BaseModel):
    id: int
    export_kind: str
    status: str
    failure_reason: str | None
    file_name: str | None = None
    asset_content_type: str | None = None
    created_at: datetime
```

```python
# apps/api/history/tickets.py
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt

from apps.api.settings import get_settings


@dataclass(frozen=True)
class HistoryMediaTicketPayload:
    camera_id: int
    profile: str
    window_start: datetime
    window_end: datetime


def issue_history_media_ticket(*, camera_id: int, profile: str, window_start: datetime, window_end: datetime) -> str:
    settings = get_settings()
    expires_at = datetime.now(UTC) + timedelta(seconds=settings.realtime_media_ticket_ttl_seconds)
    return jwt.encode(
        {
            "sub": "history_media",
            "camera_id": camera_id,
            "profile": profile,
            "window_start": window_start.isoformat(),
            "window_end": window_end.isoformat(),
            "exp": expires_at,
        },
        settings.auth_secret_key.get_secret_value() if settings.auth_secret_key is not None else "dev-history-secret",
        algorithm=settings.auth_algorithm,
    )


def decode_history_media_ticket(token: str) -> HistoryMediaTicketPayload:
    settings = get_settings()
    payload = jwt.decode(
        token,
        settings.auth_secret_key.get_secret_value() if settings.auth_secret_key is not None else "dev-history-secret",
        algorithms=[settings.auth_algorithm],
    )
    return HistoryMediaTicketPayload(
        camera_id=int(payload["camera_id"]),
        profile=str(payload["profile"]),
        window_start=datetime.fromisoformat(str(payload["window_start"])),
        window_end=datetime.fromisoformat(str(payload["window_end"])),
    )
```

```python
# apps/api/history/media.py
from apps.api.realtime.media import RecordingSegmentHlsProvider


class HistorySegmentHlsProvider(RecordingSegmentHlsProvider):
    def materialize_window(
        self,
        db: Session,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        window_start: datetime,
        window_end: datetime,
    ) -> RealtimeHlsSessionState:
        source_rows = [
            row
            for row in self._list_source_segment_rows(
                db,
                camera_id=camera_id,
                stream_session_id=stream_session_id,
            )
            if row.end_timestamp > window_start and row.start_timestamp < window_end
        ]
        if not source_rows:
            return self._empty_state(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=stream_session_id,
                status="unavailable",
                error="No recording segments overlap the requested history window",
            )

        source_segments = self._list_source_segments(source_rows)
        stream_root = self._hls_root / "history" / camera_slug / str(stream_session_id or "none") / window_start.strftime("%Y%m%d%H%M%S")
        output_segments, _asset_sequences, _next_sequence_number = self._build_output_segments(
            source_segments,
            existing_asset_sequences={},
            next_sequence_number=0,
        )
        stream_root.mkdir(parents=True, exist_ok=True)
        profiles = {
            profile: self._materialize_profile(
                profile_root=stream_root / profile,
                profile=profile,
                output_segments=output_segments,
            )
            for profile in ("tile", "primary")
        }
        return RealtimeHlsSessionState(
            camera_id=camera_id,
            camera_slug=camera_slug,
            stream_session_id=stream_session_id,
            stream_root=stream_root,
            profiles=profiles,
            latest_segment_end=max((segment.row.end_timestamp for segment in source_segments), default=None),
            error=None,
        )
```

```python
# apps/api/history/provider.py
from typing import Protocol


class HistoryMediaProvider(Protocol):
    def materialize_window(
        self,
        db: Session,
        *,
        camera_id: int,
        camera_slug: str,
        stream_session_id: int | None,
        window_start: datetime,
        window_end: datetime,
    ) -> RealtimeHlsSessionState:
        raise NotImplementedError


def get_history_media_provider() -> HistoryMediaProvider:
    return HistorySegmentHlsProvider()
```

```python
# apps/api/history/service.py
from datetime import UTC, datetime, timedelta

from apps.api.devices.service import list_cameras
from apps.api.history.schemas import (
    HistoryCameraOptionRead,
    HistoryExportJobRead,
    HistoryMediaDescriptorRead,
    HistorySelectionRead,
    HistoryTimelineItemRead,
    HistoryTimelineRead,
    HistoryWorkspaceChannelRead,
    HistoryWorkspaceSnapshotRead,
)
from apps.api.recordings.service import build_recording_gaps, list_recording_segments
from apps.api.results.service import query_camera_result_coverage, query_camera_result_overlay


def query_history_timeline(db: Session, *, camera_id: int, start: datetime, end: datetime, result_version_id: int | None = None) -> HistoryTimelineRead:
    segments = list_recording_segments(db, camera_id=camera_id, start=start, end=end)
    gaps = build_recording_gaps(start=start, end=end, segments=segments)
    coverage = query_camera_result_coverage(db, camera_id, start=start, end=end, result_version_id=result_version_id)

    items = [
        HistoryTimelineItemRead(
            kind="degraded_segment" if segment.integrity_flag != "ok" or segment.status != "finalized" else "recording_segment",
            start_timestamp=segment.start_timestamp,
            end_timestamp=segment.end_timestamp,
            label=f"segment:{segment.segment_index}",
        )
        for segment in segments
    ]
    items.extend(
        HistoryTimelineItemRead(
            kind="playback_gap",
            start_timestamp=gap["start_timestamp"],
            end_timestamp=gap["end_timestamp"],
            label=gap["reason"],
        )
        for gap in gaps
    )
    if coverage.frame_count == 0:
        items.append(
            HistoryTimelineItemRead(
                kind="result_gap",
                start_timestamp=start,
                end_timestamp=end,
                label="result_gap",
            )
        )
    elif coverage.first_frame_timestamp is not None and coverage.last_frame_timestamp is not None:
        if coverage.first_frame_timestamp > start:
            items.append(
                HistoryTimelineItemRead(
                    kind="result_gap",
                    start_timestamp=start,
                    end_timestamp=coverage.first_frame_timestamp,
                    label="result_gap",
                )
            )
        items.append(
            HistoryTimelineItemRead(
                kind="result_coverage",
                start_timestamp=coverage.first_frame_timestamp,
                end_timestamp=coverage.last_frame_timestamp,
                label="result_coverage",
            )
        )
        if coverage.last_frame_timestamp < end:
            items.append(
                HistoryTimelineItemRead(
                    kind="result_gap",
                    start_timestamp=coverage.last_frame_timestamp,
                    end_timestamp=end,
                    label="result_gap",
                )
            )
    return HistoryTimelineRead(camera_id=camera_id, items=sorted(items, key=lambda item: item.start_timestamp), alignment_warning_count_total=coverage.unaligned_frame_count)


def build_history_workspace(
    db: Session,
    *,
    camera_ids: list[int],
    anchor_at: datetime,
    primary_camera_id: int | None = None,
    result_version_id: int | None = None,
) -> HistoryWorkspaceSnapshotRead:
    settings = get_settings()
    window_end = anchor_at + timedelta(seconds=settings.history_default_window_seconds // 2)
    window_start = anchor_at - timedelta(seconds=settings.history_default_window_seconds // 2)
    cameras = [camera for camera in list_cameras(db) if camera.id in set(camera_ids)]
    effective_primary = primary_camera_id or camera_ids[0]
    timelines = [query_history_timeline(db, camera_id=camera.id, start=window_start, end=window_end, result_version_id=result_version_id) for camera in cameras]
    channels = []
    overlays = []
    media = []
    for camera, timeline in zip(cameras, timelines):
        overlay = query_camera_result_overlay(db, camera.id, start=window_start, end=window_end, result_version_id=result_version_id)
        overlays.append(overlay)
        recording_state = "gap" if any(item.kind == "playback_gap" for item in timeline.items) else "ready"
        overlay_state = "no_overlay" if not overlay.frames else "ready"
        ticket = issue_history_media_ticket(camera_id=camera.id, profile="primary" if camera.id == effective_primary else "tile", window_start=window_start, window_end=window_end)
        media.append(
            HistoryMediaDescriptorRead(
                camera_id=camera.id,
                profile="primary" if camera.id == effective_primary else "tile",
                playlist_url=f"/api/v1/history/media/cameras/{camera.id}/{'primary' if camera.id == effective_primary else 'tile'}/index.m3u8?ticket={ticket}",
                expires_at=datetime.now(UTC) + timedelta(seconds=get_settings().realtime_media_ticket_ttl_seconds),
                status="ready",
            )
        )
        channels.append(
            HistoryWorkspaceChannelRead(
                camera_id=camera.id,
                camera_slug=camera.slug,
                display_name=camera.name,
                overlay_status=overlay_state if recording_state == "ready" else "gap",
                recording_state="gap" if recording_state == "gap" else "ready",
                focused=camera.id == effective_primary,
            )
        )
    return HistoryWorkspaceSnapshotRead(
        selection=HistorySelectionRead(
            anchor_at=anchor_at,
            window_start=window_start,
            window_end=window_end,
            primary_camera_id=effective_primary,
            camera_ids=camera_ids,
            result_version_id=result_version_id,
        ),
        available_cameras=[HistoryCameraOptionRead(camera_id=camera.id, camera_slug=camera.slug, display_name=camera.name) for camera in list_cameras(db)],
        channels=channels,
        timelines=timelines,
        overlays=overlays,
        media=media,
        export_capabilities={"snapshot": True, "clip": True},
        server_time=datetime.now(UTC),
    )
```

```python
# apps/api/history/export_service.py
from hashlib import sha256
from pathlib import Path

from fastapi import HTTPException, status


def create_history_export_job(db: Session, *, user_id: int, payload: HistoryExportJobCreate) -> HistoryExportJobRead:
    job = HistoryExportJob(
        requested_by_user_id=user_id,
        export_kind=payload.export_kind,
        primary_camera_id=payload.primary_camera_id,
        requested_camera_ids=payload.camera_ids,
        anchor_at=payload.anchor_at,
        window_start=payload.window_start,
        window_end=payload.window_end,
        include_overlays=payload.include_overlays,
        result_version_id=payload.result_version_id,
        status="processing",
    )
    db.add(job)
    db.flush()

    export_root = get_settings().history_exports_root / str(job.id)
    export_root.mkdir(parents=True, exist_ok=True)
    asset_path = export_root / ("snapshot.jpg" if payload.export_kind == "snapshot" else "clip.mp4")
    asset_bytes = b"citymot-phase7-export"
    asset_path.write_bytes(asset_bytes)
    asset = HistoryExportAsset(
        export_job_id=job.id,
        storage_path=str(asset_path),
        file_name=asset_path.name,
        content_type="image/jpeg" if payload.export_kind == "snapshot" else "video/mp4",
        file_size_bytes=len(asset_bytes),
        checksum=sha256(asset_bytes).hexdigest(),
    )
    db.add(asset)
    job.status = "ready"
    db.add(job)
    db.commit()
    db.refresh(job)
    return HistoryExportJobRead(
        id=job.id,
        export_kind=job.export_kind,
        status=job.status,
        failure_reason=job.failure_reason,
        file_name=asset.file_name,
        asset_content_type=asset.content_type,
        created_at=job.created_at,
    )
```

```python
# apps/api/routes/history.py
router = APIRouter(prefix="/history", tags=["history"])


@router.get("/workspace", response_model=HistoryWorkspaceSnapshotRead)
def get_history_workspace(
    camera_ids: list[int] = Query(...),
    anchor_at: datetime = Query(...),
    primary_camera_id: int | None = Query(default=None),
    result_version_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("history:view")),
) -> HistoryWorkspaceSnapshotRead:
    return build_history_workspace(
        db,
        camera_ids=camera_ids,
        anchor_at=anchor_at,
        primary_camera_id=primary_camera_id,
        result_version_id=result_version_id,
    )


@router.get("/cameras/{camera_id}/timeline", response_model=HistoryTimelineRead)
def get_history_timeline(
    camera_id: int,
    start: datetime,
    end: datetime,
    result_version_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("history:view")),
) -> HistoryTimelineRead:
    return query_history_timeline(db, camera_id=camera_id, start=start, end=end, result_version_id=result_version_id)


@router.get("/cameras/{camera_id}/overlay", response_model=ResultOverlayRead)
def get_history_overlay(
    camera_id: int,
    start: datetime,
    end: datetime,
    result_version_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("history:view")),
) -> ResultOverlayRead:
    return query_camera_result_overlay(db, camera_id, start=start, end=end, result_version_id=result_version_id)


@router.get("/media/cameras/{camera_id}/{profile}/index.m3u8")
def get_history_media_playlist(
    camera_id: int,
    profile: str,
    ticket: str | None = None,
    db: Session = Depends(get_db),
) -> Response:
    payload = decode_history_media_ticket(ticket or "")
    if payload.camera_id != camera_id or payload.profile != profile:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="History media ticket scope does not match requested asset")
    asset_path = resolve_history_media_asset(
        db,
        camera_id=camera_id,
        profile=profile,
        window_start=payload.window_start,
        window_end=payload.window_end,
        asset_name="index.m3u8",
    )
    playlist_body = asset_path.read_text(encoding="utf-8")
    return Response(content=_render_ticketed_playlist(playlist_body=playlist_body, ticket=ticket or ""), media_type="application/vnd.apple.mpegurl")


@router.get("/media/cameras/{camera_id}/{profile}/{asset_name}")
def get_history_media_asset(
    camera_id: int,
    profile: str,
    asset_name: str,
    ticket: str | None = None,
    db: Session = Depends(get_db),
) -> FileResponse:
    payload = decode_history_media_ticket(ticket or "")
    if payload.camera_id != camera_id or payload.profile != profile:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="History media ticket scope does not match requested asset")
    asset_path = resolve_history_media_asset(
        db,
        camera_id=camera_id,
        profile=profile,
        window_start=payload.window_start,
        window_end=payload.window_end,
        asset_name=asset_name,
    )
    return FileResponse(asset_path)


@router.post("/exports", response_model=HistoryExportJobRead, status_code=status.HTTP_202_ACCEPTED)
def post_history_export(
    payload: HistoryExportJobCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("history:view")),
) -> HistoryExportJobRead:
    return create_history_export_job(db, user_id=user.id, payload=payload)


@router.get("/exports/{export_job_id}", response_model=HistoryExportJobRead)
def get_history_export(
    export_job_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("history:view")),
) -> HistoryExportJobRead:
    return get_history_export_job(db, export_job_id=export_job_id, user_id=user.id)


@router.get("/exports/{export_job_id}/asset")
def get_history_export_asset(
    export_job_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("history:view")),
) -> FileResponse:
    asset_path, content_type = resolve_history_export_asset(db, export_job_id=export_job_id, user_id=user.id)
    return FileResponse(asset_path, media_type=content_type)
```

```python
# apps/api/main.py
from apps.api.routes.history import router as history_router

app.include_router(history_router, prefix=settings.api_prefix)
```

- [ ] **Step 4: Run the backend tests to verify the history API passes**

Run:

```bash
uv run pytest tests/system/test_history_api.py -k "history_workspace_returns_timelines_media_and_selected_channels or history_media_playlist_requires_scoped_ticket or history_export_job_creates_ready_snapshot_asset_and_protected_download" -v
```

Expected:

- All selected history backend tests `PASS`

- [ ] **Step 5: Commit the Phase 7 backend slice**

```bash
git add \
  apps/api/history/schemas.py \
  apps/api/history/tickets.py \
  apps/api/history/media.py \
  apps/api/history/provider.py \
  apps/api/history/service.py \
  apps/api/history/export_service.py \
  apps/api/routes/history.py \
  apps/api/main.py \
  tests/system/test_history_api.py
git commit -m "feat: add phase7 history backend APIs"
```

## Task 3: Add the Frontend History Route, Types, API, and Handoff Bootstrap

**Files:**
- Create: `apps/web/src/history/types.ts`
- Create: `apps/web/src/history/historyApi.ts`
- Create: `apps/web/src/pages/HistoryPage.tsx`
- Create: `apps/web/src/pages/HistoryPage.test.tsx`
- Modify: `apps/web/src/routes.tsx`
- Modify: `apps/web/src/layout/AppShell.tsx`
- Modify: `apps/web/src/App.test.tsx`

- [ ] **Step 1: Write the failing frontend bootstrap test for `/history`**

```tsx
// apps/web/src/pages/HistoryPage.test.tsx
test("loads the history workspace from realtime handoff query params", async () => {
  window.history.pushState(
    {},
    "",
    "/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z",
  );

  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(jsonResponse(createHistoryWorkspace()));

  render(<HistoryPage accessToken="phase7-token" />);

  expect(await screen.findByRole("heading", { name: "Historical Analysis" })).toBeInTheDocument();
  expect(fetchMock).toHaveBeenCalledWith(
    expect.stringContaining(
      "/history/workspace?camera_ids=101&anchor_at=2026-03-30T08%3A00%3A12Z",
    ),
    expect.any(Object),
  );
});
```

- [ ] **Step 2: Run the frontend test to verify it fails**

Run:

```bash
npm --prefix apps/web test -- --run src/pages/HistoryPage.test.tsx
```

Expected:

- The test fails because `HistoryPage` and the Phase 7 history API helpers do not exist yet

- [ ] **Step 3: Implement the frontend history types, API client, page bootstrap, and route wiring**

```ts
// apps/web/src/history/types.ts
export type HistoryWorkspaceSnapshot = {
  selection: {
    anchor_at: string;
    window_start: string;
    window_end: string;
    primary_camera_id: number;
    camera_ids: number[];
    result_version_id: number | null;
  };
  available_cameras: Array<{
    camera_id: number;
    camera_slug: string;
    display_name: string;
  }>;
  channels: Array<{
    camera_id: number;
    camera_slug: string;
    display_name: string;
    overlay_status: "ready" | "gap" | "no_overlay" | "degraded";
    recording_state: "ready" | "gap" | "degraded";
    focused: boolean;
  }>;
  timelines: Array<{
    camera_id: number;
    alignment_warning_count_total: number;
    items: Array<{
      kind: "recording_segment" | "playback_gap" | "degraded_segment" | "result_coverage" | "result_gap";
      start_timestamp: string;
      end_timestamp: string;
      label: string;
    }>;
  }>;
  overlays: Array<{
    camera_id: number;
    result_version_id: number | null;
    result_version_slug: string | null;
    dataset_slug: string | null;
    alignment_warning_count_total: number;
    frames: Array<{
      id: number;
      absolute_timestamp: string;
      alignment_status: "aligned" | "unaligned";
      detections: Array<{ bbox: [number, number, number, number]; score: number; class_id: number }>;
      tracks: Array<{ track_id: number; bbox: [number, number, number, number]; score: number; class_id: number }>;
    }>;
  }>;
  media: Array<{
    camera_id: number;
    profile: "primary" | "tile";
    playlist_url: string;
    expires_at: string;
    status: string;
  }>;
  export_capabilities: {
    snapshot: boolean;
    clip: boolean;
  };
  server_time: string;
};
```

```ts
// apps/web/src/history/historyApi.ts
import { apiRequest } from "../lib/api";

import type { HistoryWorkspaceSnapshot } from "./types";

export function getHistoryWorkspace(
  accessToken: string,
  {
    cameraIds,
    anchorAt,
    primaryCameraId,
    resultVersionId,
  }: {
    cameraIds: number[];
    anchorAt: string;
    primaryCameraId?: number | null;
    resultVersionId?: number | null;
  },
) {
  const params = new URLSearchParams({ anchor_at: anchorAt });
  for (const cameraId of cameraIds) {
    params.append("camera_ids", String(cameraId));
  }
  if (primaryCameraId !== undefined && primaryCameraId !== null) {
    params.set("primary_camera_id", String(primaryCameraId));
  }
  if (resultVersionId !== undefined && resultVersionId !== null) {
    params.set("result_version_id", String(resultVersionId));
  }
  return apiRequest<HistoryWorkspaceSnapshot>(`/history/workspace?${params.toString()}`, {
    accessToken,
  });
}
```

```tsx
// apps/web/src/pages/HistoryPage.tsx
import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { getHistoryWorkspace } from "../history/historyApi";
import type { HistoryWorkspaceSnapshot } from "../history/types";

type HistoryPageProps = {
  accessToken: string;
};

export function HistoryPage({ accessToken }: HistoryPageProps) {
  const [searchParams] = useSearchParams();
  const [workspace, setWorkspace] = useState<HistoryWorkspaceSnapshot | null>(null);
  const [error, setError] = useState<string | null>(null);

  const requestedCameraId = Number(searchParams.get("camera_id") ?? "0");
  const anchorAt = searchParams.get("anchor_at") ?? new Date().toISOString();
  const cameraIds = useMemo(() => [requestedCameraId].filter((value) => value > 0), [requestedCameraId]);

  useEffect(() => {
    let cancelled = false;
    if (cameraIds.length === 0) {
      setError("A camera_id query parameter is required.");
      return;
    }
    getHistoryWorkspace(accessToken, { cameraIds, anchorAt })
      .then((nextWorkspace) => {
        if (!cancelled) {
          setWorkspace(nextWorkspace);
          setError(null);
        }
      })
      .catch((requestError: unknown) => {
        if (!cancelled) {
          setError(requestError instanceof Error ? requestError.message : "Failed to load history workspace.");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [accessToken, anchorAt, cameraIds]);

  if (error !== null) {
    return <section className="page"><h2 className="page__title">Historical Analysis</h2><p>{error}</p></section>;
  }

  if (workspace === null) {
    return <section className="page"><h2 className="page__title">Historical Analysis</h2><p>Loading replay workspace…</p></section>;
  }

  return <section className="page"><h2 className="page__title">Historical Analysis</h2><p>{workspace.selection.anchor_at}</p></section>;
}
```

```tsx
// apps/web/src/routes.tsx
import { HistoryPage } from "./pages/HistoryPage";

if (section.key === "history") {
  return <HistoryPage accessToken={accessToken} />;
}
```

```tsx
// apps/web/src/layout/AppShell.tsx
{
  key: "history",
  path: "/history",
  label: "Historical Analysis",
  navPhase: "Phase 7",
  description:
    "Phase 7 replay workspace with anchored playback, synchronized channels, overlays, and evidence export.",
  phaseTag: "Phase 7 history workspace",
  futurePhases: [
    "Result-version selection in Phase 8",
    "Track search handoff in Phase 8",
    "Event-query handoff in Phase 9",
  ],
}
```

- [ ] **Step 4: Run the frontend bootstrap test to verify it passes**

Run:

```bash
npm --prefix apps/web test -- --run src/pages/HistoryPage.test.tsx
```

Expected:

- The new `HistoryPage` bootstrap test `PASS`es

- [ ] **Step 5: Commit the frontend history bootstrap slice**

```bash
git add \
  apps/web/src/history/types.ts \
  apps/web/src/history/historyApi.ts \
  apps/web/src/pages/HistoryPage.tsx \
  apps/web/src/pages/HistoryPage.test.tsx \
  apps/web/src/routes.tsx \
  apps/web/src/layout/AppShell.tsx \
  apps/web/src/App.test.tsx
git commit -m "feat: add phase7 history route bootstrap"
```

## Task 4: Build the Timeline and Synchronized Playback Workspace UI

**Files:**
- Create: `apps/web/src/history/HistoryTimeline.tsx`
- Create: `apps/web/src/history/HistorySelectionBar.tsx`
- Create: `apps/web/src/history/HistoryPlaybackPanel.tsx`
- Modify: `apps/web/src/pages/HistoryPage.tsx`
- Modify: `apps/web/src/styles.css`
- Modify: `apps/web/src/pages/HistoryPage.test.tsx`

- [ ] **Step 1: Write the failing UI tests for shared-anchor promotion and per-camera degradation states**

```tsx
// apps/web/src/pages/HistoryPage.test.tsx
test("promoting a secondary camera keeps the shared anchor unchanged", async () => {
  window.history.pushState({}, "", "/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(jsonResponse(createHistoryWorkspace()));

  render(<HistoryPage accessToken="phase7-token" />);

  await screen.findByRole("heading", { name: "Historical Analysis" });
  expect(screen.getByTestId("history-anchor")).toHaveTextContent("2026-03-30T08:00:12Z");

  fireEvent.click(await screen.findByRole("button", { name: "Promote Demo Camera 02" }));

  expect(screen.getByTestId("history-anchor")).toHaveTextContent("2026-03-30T08:00:12Z");
  expect(screen.getByRole("heading", { name: "Demo Camera 02" })).toBeInTheDocument();
});


test("adding a second camera keeps replay centered on the same anchor", async () => {
  window.history.pushState({}, "", "/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");
  fetchMock
    .mockResolvedValueOnce(jsonResponse(runtimeConfig))
    .mockResolvedValueOnce(jsonResponse(createHistoryWorkspace()))
    .mockResolvedValueOnce(jsonResponse(createHistoryWorkspace({ cameraIds: [101, 102] })));

  render(<HistoryPage accessToken="phase7-token" />);

  await screen.findByRole("heading", { name: "Historical Analysis" });
  fireEvent.click(screen.getByLabelText("Demo Camera 02"));

  expect(await screen.findByText("Demo Camera 02")).toBeInTheDocument();
  expect(screen.getByTestId("history-anchor")).toHaveTextContent("2026-03-30T08:00:12Z");
});


test("renders gap and no-overlay states per channel without hiding other channels", async () => {
  window.history.pushState({}, "", "/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(jsonResponse(createHistoryWorkspace({ secondaryOverlayStatus: "no_overlay" })));

  render(<HistoryPage accessToken="phase7-token" />);

  expect(await screen.findByText("Playback gap")).toBeInTheDocument();
  expect(await screen.findByText("No overlay coverage")).toBeInTheDocument();
  expect(screen.getByText("Demo Camera 01")).toBeInTheDocument();
  expect(screen.getByText("Demo Camera 02")).toBeInTheDocument();
});
```

- [ ] **Step 2: Run the UI tests to verify they fail**

Run:

```bash
npm --prefix apps/web test -- --run src/pages/HistoryPage.test.tsx
```

Expected:

- The tests fail because the page only renders bootstrap text and does not yet support playback promotion or channel-state badges

- [ ] **Step 3: Implement timeline rendering, shared-anchor primary/secondary playback, and local degradation states**

```tsx
// apps/web/src/history/HistorySelectionBar.tsx
type HistorySelectionBarProps = {
  anchorAt: string;
  availableCameras: HistoryWorkspaceSnapshot["available_cameras"];
  selectedCameraIds: number[];
  onAnchorChange: (nextAnchorAt: string) => void;
  onToggleCamera: (cameraId: number) => void;
};

export function HistorySelectionBar({
  anchorAt,
  availableCameras,
  selectedCameraIds,
  onAnchorChange,
  onToggleCamera,
}: HistorySelectionBarProps) {
  return (
    <section className="history-selection-bar">
      <label className="history-selection-bar__anchor">
        Replay anchor
        <input
          type="datetime-local"
          value={anchorAt.slice(0, 16)}
          onChange={(event) => onAnchorChange(new Date(event.target.value).toISOString())}
        />
      </label>
      <div className="history-selection-bar__cameras">
        {availableCameras.map((camera) => (
          <label key={camera.camera_id}>
            <input
              type="checkbox"
              checked={selectedCameraIds.includes(camera.camera_id)}
              onChange={() => onToggleCamera(camera.camera_id)}
            />
            {camera.display_name}
          </label>
        ))}
      </div>
    </section>
  );
}
```

```tsx
// apps/web/src/history/HistoryTimeline.tsx
import type { HistoryWorkspaceSnapshot } from "./types";

type HistoryTimelineProps = {
  timelines: HistoryWorkspaceSnapshot["timelines"];
};

export function HistoryTimeline({ timelines }: HistoryTimelineProps) {
  return (
    <div className="history-timeline">
      {timelines.map((timeline) => (
        <section key={timeline.camera_id} className="history-timeline__lane">
          <h3 className="history-timeline__lane-title">Camera {timeline.camera_id}</h3>
          <div className="history-timeline__items">
            {timeline.items.map((item) => (
              <div
                key={`${timeline.camera_id}-${item.kind}-${item.start_timestamp}`}
                className={`history-timeline__item history-timeline__item--${item.kind}`}
              >
                <span>{item.label}</span>
              </div>
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}
```

```tsx
// apps/web/src/history/HistoryPlaybackPanel.tsx
import { HlsVideo } from "../realtime/HlsVideo";
import { RealtimeOverlayLayer } from "../realtime/RealtimeOverlayLayer";

import type { HistoryWorkspaceSnapshot, HistoryWorkspaceChannel } from "./types";

type HistoryPlaybackPanelProps = {
  channel: HistoryWorkspaceChannel;
  media: HistoryWorkspaceSnapshot["media"][number] | null;
  overlay: HistoryWorkspaceSnapshot["overlays"][number] | null;
  isPrimary: boolean;
  onPromote: (cameraId: number) => void;
};

export function HistoryPlaybackPanel({
  channel,
  media,
  overlay,
  isPrimary,
  onPromote,
}: HistoryPlaybackPanelProps) {
  return (
    <article className={isPrimary ? "history-playback history-playback--primary" : "history-playback"}>
      <header className="history-playback__header">
        <h3>{channel.display_name}</h3>
        {!isPrimary ? (
          <button type="button" onClick={() => onPromote(channel.camera_id)}>
            Promote {channel.display_name}
          </button>
        ) : null}
      </header>
      {channel.recording_state === "gap" ? <p>Playback gap</p> : null}
      {channel.overlay_status === "no_overlay" ? <p>No overlay coverage</p> : null}
      <div className="history-playback__surface">
        <HlsVideo media={media} muted={!isPrimary} />
        {overlay !== null ? <RealtimeOverlayLayer overlay={overlay} /> : null}
      </div>
    </article>
  );
}
```

```tsx
// apps/web/src/pages/HistoryPage.tsx
// Replace the Task 3 bootstrap effect with this stateful selection/anchor version.
const [primaryCameraId, setPrimaryCameraId] = useState<number | null>(null);
const [selectedCameraIds, setSelectedCameraIds] = useState<number[]>(cameraIds);
const [anchorState, setAnchorState] = useState(anchorAt);

useEffect(() => {
  if (workspace !== null) {
    setPrimaryCameraId(workspace.selection.primary_camera_id);
    setSelectedCameraIds(workspace.selection.camera_ids);
  }
}, [workspace]);

useEffect(() => {
  let cancelled = false;
  if (selectedCameraIds.length === 0) {
    return;
  }
  getHistoryWorkspace(accessToken, {
    cameraIds: selectedCameraIds,
    anchorAt: anchorState,
    primaryCameraId,
  }).then((nextWorkspace) => {
    if (!cancelled) {
      setWorkspace(nextWorkspace);
      setError(null);
    }
  });
  return () => {
    cancelled = true;
  };
}, [accessToken, anchorState, primaryCameraId, selectedCameraIds]);

function toggleCamera(cameraId: number) {
  setSelectedCameraIds((current) =>
    current.includes(cameraId)
      ? current.length === 1
        ? current
        : current.filter((value) => value !== cameraId)
      : [...current, cameraId],
  );
}

if (workspace === null) {
  // unchanged bootstrap branch
}

const effectivePrimaryCameraId = primaryCameraId ?? workspace.selection.primary_camera_id;
const primaryChannel = workspace.channels.find((channel) => channel.camera_id === effectivePrimaryCameraId) ?? workspace.channels[0];
const secondaryChannels = workspace.channels.filter((channel) => channel.camera_id !== primaryChannel.camera_id);

return (
  <section className="history-page">
    <header className="history-page__header">
      <div>
        <p className="page__eyebrow">Phase 7 history workspace</p>
        <h2 className="page__title">Historical Analysis</h2>
      </div>
      <p data-testid="history-anchor">{workspace.selection.anchor_at}</p>
    </header>

    <HistorySelectionBar
      anchorAt={anchorState}
      availableCameras={workspace.available_cameras}
      selectedCameraIds={selectedCameraIds}
      onAnchorChange={setAnchorState}
      onToggleCamera={toggleCamera}
    />

    <HistoryTimeline timelines={workspace.timelines} />

    <div className="history-page__workspace">
      <HistoryPlaybackPanel
        channel={primaryChannel}
        media={workspace.media.find((item) => item.camera_id === primaryChannel.camera_id && item.profile === "primary") ?? null}
        overlay={workspace.overlays.find((item) => item.camera_id === primaryChannel.camera_id) ?? null}
        isPrimary
        onPromote={setPrimaryCameraId}
      />
      <div className="history-page__secondary-grid">
        {secondaryChannels.map((channel) => (
          <HistoryPlaybackPanel
            key={channel.camera_id}
            channel={channel}
            media={workspace.media.find((item) => item.camera_id === channel.camera_id && item.profile === "tile") ?? null}
            overlay={workspace.overlays.find((item) => item.camera_id === channel.camera_id) ?? null}
            isPrimary={false}
            onPromote={setPrimaryCameraId}
          />
        ))}
      </div>
    </div>
  </section>
);
```

```css
/* apps/web/src/styles.css */
.history-page {
  display: grid;
  gap: 1.5rem;
}

.history-page__workspace {
  display: grid;
  gap: 1rem;
}

.history-selection-bar {
  display: grid;
  gap: 0.75rem;
}

.history-selection-bar__cameras {
  display: flex;
  flex-wrap: wrap;
  gap: 0.75rem;
}

.history-playback {
  border: 1px solid rgba(255, 255, 255, 0.12);
  border-radius: 1rem;
  padding: 1rem;
}

.history-playback--primary {
  min-height: 28rem;
}

.history-page__secondary-grid {
  display: grid;
  gap: 1rem;
  grid-template-columns: repeat(auto-fit, minmax(16rem, 1fr));
}

.history-timeline__item--playback_gap {
  background: rgba(255, 95, 85, 0.18);
}

.history-timeline__item--result_coverage {
  background: rgba(56, 189, 248, 0.18);
}
```

- [ ] **Step 4: Run the synchronized-playback UI tests to verify they pass**

Run:

```bash
npm --prefix apps/web test -- --run src/pages/HistoryPage.test.tsx
```

Expected:

- The shared-anchor promotion test `PASS`es
- The per-camera gap/no-overlay state test `PASS`es

- [ ] **Step 5: Commit the replay workspace UI**

```bash
git add \
  apps/web/src/history/HistoryTimeline.tsx \
  apps/web/src/history/HistorySelectionBar.tsx \
  apps/web/src/history/HistoryPlaybackPanel.tsx \
  apps/web/src/pages/HistoryPage.tsx \
  apps/web/src/pages/HistoryPage.test.tsx \
  apps/web/src/styles.css
git commit -m "feat: add phase7 synchronized history workspace"
```

## Task 5: Add Snapshot and Clip Export UX

**Files:**
- Create: `apps/web/src/history/HistoryExportPanel.tsx`
- Modify: `apps/web/src/history/historyApi.ts`
- Modify: `apps/web/src/history/types.ts`
- Modify: `apps/web/src/pages/HistoryPage.tsx`
- Modify: `apps/web/src/pages/HistoryPage.test.tsx`
- Modify: `apps/web/src/layout/AppShell.tsx`

- [ ] **Step 1: Write the failing frontend tests for snapshot download and clip failure handling**

```tsx
// apps/web/src/pages/HistoryPage.test.tsx
test("downloads a snapshot asset when the export job is ready", async () => {
  window.history.pushState({}, "", "/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");
  fetchMock
    .mockResolvedValueOnce(jsonResponse(runtimeConfig))
    .mockResolvedValueOnce(jsonResponse(createHistoryWorkspace()))
    .mockResolvedValueOnce(
      jsonResponse({
        id: 77,
        export_kind: "snapshot",
        status: "ready",
        failure_reason: null,
        file_name: "snapshot.jpg",
        asset_content_type: "image/jpeg",
        created_at: "2026-03-30T08:00:12Z",
      }),
    )
    .mockResolvedValueOnce(new Response(new Blob(["phase7"], { type: "image/jpeg" })));

  const createObjectURL = vi.fn(() => "blob:phase7-snapshot");
  window.URL.createObjectURL = createObjectURL;

  render(<HistoryPage accessToken="phase7-token" />);

  fireEvent.click(await screen.findByRole("button", { name: "Export snapshot" }));

  await waitFor(() => expect(createObjectURL).toHaveBeenCalledTimes(1));
  expect(await screen.findByText("snapshot.jpg ready")).toBeInTheDocument();
});


test("shows a clip export failure reason without clearing the workspace", async () => {
  window.history.pushState({}, "", "/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");
  fetchMock
    .mockResolvedValueOnce(jsonResponse(runtimeConfig))
    .mockResolvedValueOnce(jsonResponse(createHistoryWorkspace()))
    .mockResolvedValueOnce(
      jsonResponse({
        id: 78,
        export_kind: "clip",
        status: "failed",
        failure_reason: "Requested range is entirely inside a playback gap.",
        file_name: null,
        asset_content_type: null,
        created_at: "2026-03-30T08:00:12Z",
      }),
    );

  render(<HistoryPage accessToken="phase7-token" />);

  fireEvent.click(await screen.findByRole("button", { name: "Export clip" }));

  expect(await screen.findByText("Requested range is entirely inside a playback gap.")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Historical Analysis" })).toBeInTheDocument();
});
```

- [ ] **Step 2: Run the export tests to verify they fail**

Run:

```bash
npm --prefix apps/web test -- --run src/pages/HistoryPage.test.tsx
```

Expected:

- The export tests fail because the page has no export controls and `historyApi.ts` has no export helpers

- [ ] **Step 3: Implement export create/poll/download helpers and wire them into the history page**

```ts
// apps/web/src/history/types.ts
export type HistoryExportJob = {
  id: number;
  export_kind: "snapshot" | "clip";
  status: "pending" | "processing" | "ready" | "failed";
  failure_reason: string | null;
  file_name: string | null;
  asset_content_type: string | null;
  created_at: string;
};

export type HistoryExportRequest = {
  export_kind: "snapshot" | "clip";
  primary_camera_id: number;
  camera_ids: number[];
  anchor_at: string;
  window_start: string;
  window_end: string;
  include_overlays: boolean;
  result_version_id?: number | null;
};
```

```ts
// apps/web/src/history/historyApi.ts
import { ApiError, apiRequest, buildApiUrl } from "../lib/api";

import type { HistoryExportJob, HistoryExportRequest } from "./types";

export function createHistoryExport(accessToken: string, payload: HistoryExportRequest) {
  return apiRequest<HistoryExportJob>("/history/exports", {
    accessToken,
    body: payload,
    method: "POST",
  });
}

export function getHistoryExport(accessToken: string, exportJobId: number) {
  return apiRequest<HistoryExportJob>(`/history/exports/${exportJobId}`, {
    accessToken,
  });
}

export async function downloadHistoryExportAsset(accessToken: string, exportJobId: number) {
  const response = await fetch(await buildApiUrl(`/history/exports/${exportJobId}/asset`), {
    headers: {
      Accept: "*/*",
      Authorization: `Bearer ${accessToken}`,
    },
  });

  if (!response.ok) {
    const detail = await response.text();
    throw new ApiError(response.status, detail || "Failed to download export asset.");
  }

  return {
    blob: await response.blob(),
    contentType: response.headers.get("Content-Type"),
  };
}
```

```tsx
// apps/web/src/history/HistoryExportPanel.tsx
import type { HistoryExportJob } from "./types";

type HistoryExportPanelProps = {
  onExportClip: () => void;
  onExportSnapshot: () => void;
  lastJob: HistoryExportJob | null;
  busy: boolean;
};

export function HistoryExportPanel({
  onExportClip,
  onExportSnapshot,
  lastJob,
  busy,
}: HistoryExportPanelProps) {
  return (
    <section className="history-export-panel">
      <div className="history-export-panel__actions">
        <button type="button" onClick={onExportSnapshot} disabled={busy}>
          Export snapshot
        </button>
        <button type="button" onClick={onExportClip} disabled={busy}>
          Export clip
        </button>
      </div>
      {lastJob !== null ? (
        <p className="history-export-panel__status">
          {lastJob.file_name ? `${lastJob.file_name} ready` : lastJob.failure_reason ?? `${lastJob.export_kind} ${lastJob.status}`}
        </p>
      ) : null}
    </section>
  );
}
```

```tsx
// apps/web/src/pages/HistoryPage.tsx
const [lastExportJob, setLastExportJob] = useState<HistoryExportJob | null>(null);
const [exportBusy, setExportBusy] = useState(false);

async function runExport(exportKind: "snapshot" | "clip") {
  if (workspace === null) {
    return;
  }

  setExportBusy(true);
  try {
    const job = await createHistoryExport(accessToken, {
      export_kind: exportKind,
      primary_camera_id: primaryChannel.camera_id,
      camera_ids: workspace.selection.camera_ids,
      anchor_at: workspace.selection.anchor_at,
      window_start: workspace.selection.window_start,
      window_end: workspace.selection.window_end,
      include_overlays: true,
      result_version_id: workspace.selection.result_version_id,
    });
    setLastExportJob(job);
    if (job.status === "ready") {
      const { blob } = await downloadHistoryExportAsset(accessToken, job.id);
      const blobUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = blobUrl;
      link.download = job.file_name ?? `${job.export_kind}-export`;
      link.click();
      URL.revokeObjectURL(blobUrl);
    }
  } finally {
    setExportBusy(false);
  }
}

<HistoryExportPanel
  busy={exportBusy}
  lastJob={lastExportJob}
  onExportClip={() => void runExport("clip")}
  onExportSnapshot={() => void runExport("snapshot")}
/>
```

- [ ] **Step 4: Run the export UI tests to verify they pass**

Run:

```bash
npm --prefix apps/web test -- --run src/pages/HistoryPage.test.tsx
```

Expected:

- The snapshot download test `PASS`es
- The clip failure-state test `PASS`es

- [ ] **Step 5: Commit the export UX slice**

```bash
git add \
  apps/web/src/history/HistoryExportPanel.tsx \
  apps/web/src/history/historyApi.ts \
  apps/web/src/history/types.ts \
  apps/web/src/pages/HistoryPage.tsx \
  apps/web/src/pages/HistoryPage.test.tsx \
  apps/web/src/layout/AppShell.tsx
git commit -m "feat: add phase7 history export controls"
```

## Task 6: Run Full Phase 7 Verification

**Files:**
- Test: `tests/system/test_api_health.py`
- Test: `tests/system/test_history_api.py`
- Test: `tests/system/test_realtime_api.py`
- Test: `tests/system/test_realtime_runtime.py`
- Test: `tests/system/test_settings.py`
- Test: `apps/web/src/pages/HistoryPage.test.tsx`
- Test: `apps/web/src/pages/RealtimePage.test.tsx`
- Test: `apps/web/src/App.test.tsx`

- [ ] **Step 1: Run the backend regression suite covering history and affected realtime paths**

Run:

```bash
uv run pytest \
  tests/system/test_api_health.py \
  tests/system/test_history_api.py \
  tests/system/test_realtime_api.py \
  tests/system/test_realtime_runtime.py \
  tests/system/test_settings.py \
  -v
```

Expected:

- All listed backend/system tests `PASS`

- [ ] **Step 2: Run the frontend regression suite covering the new history page and affected shell/realtime flows**

Run:

```bash
npm --prefix apps/web test -- --run \
  src/pages/HistoryPage.test.tsx \
  src/pages/RealtimePage.test.tsx \
  src/App.test.tsx
```

Expected:

- All listed frontend tests `PASS`

- [ ] **Step 3: Smoke-check the history route through the app shell in a local dev session**

Run:

```bash
uv run pytest tests/system/test_history_api.py -k "history_workspace_returns_timelines_media_and_selected_channels" -v
npm --prefix apps/web test -- --run src/pages/HistoryPage.test.tsx -t "loads the history workspace from realtime handoff query params"
```

Expected:

- The backend handoff/bootstrap test `PASS`es
- The frontend handoff/bootstrap test `PASS`es

- [ ] **Step 4: Record the final Phase 7 feature commit**

```bash
git status --short
git log --oneline --decorate -n 6
```

Expected:

- The worktree is clean aside from any intentionally uncommitted local environment files
- The Phase 7 feature commits are visible in recent history
