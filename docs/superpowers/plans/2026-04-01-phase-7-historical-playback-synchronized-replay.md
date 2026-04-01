# Phase 7 Historical Playback and Synchronized Replay Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the Phase 7 `/history` workspace with time-aligned single-camera playback, synchronized multi-camera replay, explicit gap/result timeline semantics, and platform-managed snapshot/clip export.

**Architecture:** Extend the Phase 6 cumulative codebase with a dedicated `apps/api/history` backend boundary and a dedicated `apps/web/src/history` frontend boundary. Reuse Phase 4 recording coverage, Phase 5 results/overlays, and Phase 6 ticketed HLS delivery; add only the minimum new persistence required for export jobs/assets. Keep exports behind a real create/status/asset contract, render real snapshot/clip files from recorded frames, and make timeline + channel state derivation anchor-aware instead of window-global.

**Tech Stack:** FastAPI, SQLAlchemy, Alembic, Pydantic, React 18, TypeScript, Vite/Vitest, pytest, OpenCV, ffmpeg

---

## Scope Contract

**Source spec:** `docs/superpowers/specs/2026-04-01-phase-7-historical-playback-synchronized-replay-design.md`

**Target slice:** `Phase 7 Historical Playback and Synchronized Replay`

**Implementation baseline:** Start from `.worktrees/phase-6-realtime-monitoring-dashboard` or an explicitly equivalent cumulative Phase 1-6 branch/worktree that already contains the approved Phase 6 code and documents. This execution worktree is expected to be branched from that cumulative baseline, not from the top-level workspace branch.

**RBAC reuse note:** Reuse the existing cumulative `history:view` permission and `history` shell section already present in the cumulative baseline (`apps/api/bootstrap/seed_rbac.py`, `apps/api/auth/service.py`, existing Phase 6 auth/runtime tests). Phase 7 does not introduce a new permission name; it applies the existing one to the new history routes and export boundary.

**Recording storage prerequisite:** Reuse the Phase 4 recording-segment storage locator already persisted in the cumulative baseline (`recording_segments.local_path`). Phase 7 export rendering may read recorded frames only through that persisted segment contract and the existing recording/media boundaries; it must not invent a second raw-file discovery path.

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
  - Phase 7 constants for export kinds/statuses, media profiles, channel states, overlay states, and timeline item kinds.
- `apps/api/history/schemas.py`
  - Pydantic request/response models for workspace bootstrap, primary/secondary channels, detail summaries, timeline items, media descriptors, overlays, and export jobs/assets.
- `apps/api/history/tickets.py`
  - Signed ticket issue/decode helpers for history HLS media access.
- `apps/api/history/media.py`
  - Windowed HLS provider that reuses Phase 6 segment-backed HLS generation but filters to a history window.
- `apps/api/history/provider.py`
  - `get_history_media_provider()` accessor and `HistoryMediaProvider` protocol.
- `apps/api/history/service.py`
  - History workspace composition, anchor-aware channel-state derivation, timeline assembly, detail-summary creation, overlay reads, and media descriptor generation.
- `apps/api/history/export_rendering.py`
  - Real snapshot and clip materialization from recording frames plus optional overlay drawing.
- `apps/api/history/export_service.py`
  - Export job lifecycle, pending/processing/ready/failed transitions, status polling, and protected asset resolution.
- `apps/api/routes/history.py`
  - FastAPI routes for workspace, timeline, overlay, media, export creation, export status, and export download.
- `apps/api/db/models/history.py`
  - `HistoryExportJob` and `HistoryExportAsset` ORM models.
- `alembic/versions/20260401_0011_phase7_history_exports.py`
  - Migration for Phase 7 export persistence.
- `tests/system/test_history_api.py`
  - Backend/system tests for workspace bootstrapping, anchor-aware states, ticketed media, export success/failure, and protected asset access.

### Frontend create

- `apps/web/src/history/types.ts`
  - TypeScript types for history workspace, channels, detail summary, timelines, media, overlays, and export jobs/assets.
- `apps/web/src/history/historyApi.ts`
  - Frontend fetch helpers for Phase 7 history endpoints and export download.
- `apps/web/src/history/HistoryTimeline.tsx`
  - Layered timeline renderer for recording coverage, playback gaps, result coverage, and the current anchor marker.
- `apps/web/src/history/HistorySelectionBar.tsx`
  - Camera-selection, single-vs-synchronized mode, and anchor controls that keep synchronized replay centered on one shared time anchor.
- `apps/web/src/history/HistoryPlaybackPanel.tsx`
  - Primary/secondary history playback card using existing `HlsVideo` and `RealtimeOverlayLayer`.
- `apps/web/src/history/HistoryDetailSummary.tsx`
  - Selected-window and selected-primary summary region for local states and anchor context.
- `apps/web/src/history/HistoryExportPanel.tsx`
  - Basic export controls and last-job status display for polling-based platform jobs.
- `apps/web/src/pages/HistoryPage.tsx`
  - `/history` page implementation.
- `apps/web/src/pages/HistoryPage.test.tsx`
  - Frontend tests for handoff bootstrap, timeline layers, shared-anchor behavior, local replay states, detail summaries, and export UX.

### Backend modify

- `apps/api/db/models/__init__.py`
  - Export the new history ORM models.
- `apps/api/settings.py`
  - Add Phase 7 defaults for history exports, replay window bounds, and export asset TTL.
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
  - Add Phase 7 history layout, timeline, anchor marker, playback, detail, and export styles.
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
    monkeypatch.delenv("CITYMOT_HISTORY_EXPORT_ASSET_TTL_SECONDS", raising=False)
    monkeypatch.chdir(tmp_path)

    settings = Settings(_env_file=None)

    assert settings.history_exports_root == Path("runtime/history/exports")
    assert settings.history_default_window_seconds == 30
    assert settings.history_max_window_seconds == 300
    assert settings.history_export_asset_ttl_seconds == 3600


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

- `tests/system/test_settings.py` fails with `AttributeError: 'Settings' object has no attribute 'history_export_asset_ttl_seconds'`
- `tests/system/test_history_api.py` fails with `ImportError` for `HistoryExportJob` / `HistoryExportAsset`

- [ ] **Step 3: Add Phase 7 constants, settings, ORM models, and the migration**

```python
# apps/api/history/__init__.py
HISTORY_EXPORT_KINDS = ("snapshot", "clip")
HISTORY_EXPORT_STATUSES = ("pending", "processing", "ready", "failed")
HISTORY_MEDIA_PROFILES = ("primary", "tile")
HISTORY_CHANNEL_STATES = ("ready", "gap", "no_overlay", "degraded")
HISTORY_OVERLAY_STATES = ("ready", "no_overlay", "unaligned", "degraded")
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
history_export_asset_ttl_seconds: int = Field(default=3600, gt=0)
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
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
```

```python
# apps/api/db/models/__init__.py
from apps.api.db.models.history import HistoryExportAsset, HistoryExportJob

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
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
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

## Task 2: Add History Backend Services, Timeline Semantics, Media Ticketing, and Platform Export Jobs

**Files:**
- Create: `apps/api/history/schemas.py`
- Create: `apps/api/history/tickets.py`
- Create: `apps/api/history/media.py`
- Create: `apps/api/history/provider.py`
- Create: `apps/api/history/service.py`
- Create: `apps/api/history/export_rendering.py`
- Create: `apps/api/history/export_service.py`
- Create: `apps/api/routes/history.py`
- Modify: `apps/api/main.py`
- Test: `tests/system/test_history_api.py`

- [ ] **Step 1: Write failing backend/system tests for workspace bootstrap, anchor-aware states, ticketed media, pending export jobs, and export failure handling**

```python
# tests/system/test_history_api.py
def test_history_workspace_returns_primary_secondary_timelines_and_anchor_marker(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    result_version_id = seed_history_window(
        client,
        camera_id=camera_id,
        stream_session_id=stream_session_id,
        include_secondary_camera=True,
        secondary_camera_id=camera_ids[1],
        secondary_overlay_state="no_overlay",
    )

    response = client.get(
        "/api/v1/history/workspace",
        headers=headers,
        params=[
            ("camera_ids", str(camera_id)),
            ("camera_ids", str(camera_ids[1])),
            ("anchor_at", "2026-03-30T08:00:12Z"),
            ("result_version_id", str(result_version_id)),
        ],
    )

    assert response.status_code == 200
    body = response.json()
    assert body["selection"]["primary_camera_id"] == camera_id
    assert body["selection"]["camera_ids"] == [camera_id, camera_ids[1]]
    assert body["selection"]["result_version_id"] == result_version_id
    assert body["primary_channel"]["camera_id"] == camera_id
    assert body["secondary_channels"][0]["camera_id"] == camera_ids[1]
    assert body["timelines"][0]["anchor_at"] == "2026-03-30T08:00:12Z"
    assert any(item["kind"] == "recording_segment" for item in body["timelines"][0]["items"])
    assert any(item["kind"] == "playback_gap" for item in body["timelines"][0]["items"])
    assert any(item["kind"] == "result_coverage" for item in body["timelines"][0]["items"])
    assert body["secondary_channels"][0]["channel_state"] == "no_overlay"
    assert body["detail_summary"]["primary_camera_id"] == camera_id
    assert any(media["playlist_url"].startswith("/api/v1/history/media/cameras/") for media in body["media"])


def test_history_workspace_defaults_when_handoff_params_are_missing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.get("/api/v1/history/workspace", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["selection"]["primary_camera_id"] == camera_id
    assert body["selection"]["camera_ids"] == [camera_id]
    assert body["selection"]["anchor_at"].endswith("Z")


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
    playlist_url = workspace["primary_channel"]["media"]["playlist_url"]

    playlist_response = client.get(playlist_url)
    assert playlist_response.status_code == 200

    forbidden = client.get("/api/v1/history/media/cameras/999/primary/index.m3u8")
    assert forbidden.status_code == 403


def test_history_media_playlist_rejects_expired_ticket_and_workspace_refresh_returns_fresh_ticket(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, camera_id=camera_id, stream_session_id=stream_session_id)

    first_workspace = client.get(
        "/api/v1/history/workspace",
        headers=headers,
        params=[("camera_ids", str(camera_id)), ("anchor_at", "2026-03-30T08:00:12Z")],
    ).json()
    expired_ticket = issue_expired_history_media_ticket(
        camera_id=camera_id,
        profile="primary",
        window_start="2026-03-30T08:00:07Z",
        window_end="2026-03-30T08:00:17Z",
    )

    expired_response = client.get(
        f"/api/v1/history/media/cameras/{camera_id}/primary/index.m3u8?ticket={expired_ticket}"
    )
    assert expired_response.status_code == 403

    refreshed_workspace = client.get(
        "/api/v1/history/workspace",
        headers=headers,
        params=[("camera_ids", str(camera_id)), ("anchor_at", "2026-03-30T08:00:12Z")],
    ).json()
    assert refreshed_workspace["primary_channel"]["media"]["playlist_url"] != first_workspace["primary_channel"]["media"]["playlist_url"]


def test_history_workspace_handoff_params_do_not_bypass_history_view_permission(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_no_history_permission_client(monkeypatch, tmp_path)
    seed_history_window(client, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.get(
        "/api/v1/history/workspace",
        headers=headers,
        params=[("camera_ids", str(camera_id)), ("anchor_at", "2026-03-30T08:00:12Z")],
    )

    assert response.status_code == 403


def test_history_export_job_is_created_pending_then_reads_ready_with_protected_asset_download(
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
    assert body["status"] == "pending"
    assert body["asset"] is None

    status_response = client.get(
        f"/api/v1/history/exports/{body['id']}",
        headers=headers,
    )
    assert status_response.status_code == 200
    status_body = status_response.json()
    assert status_body["status"] == "ready"
    assert status_body["asset"]["content_type"].startswith("image/")

    asset_response = client.get(
        f"/api/v1/history/exports/{status_body['id']}/asset",
        headers=headers,
    )
    assert asset_response.status_code == 200
    assert asset_response.headers["content-type"].startswith("image/")


def test_history_export_asset_rejects_non_owner_download(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    owner_client, owner_headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    intruder_client, intruder_headers = build_second_history_user_client(monkeypatch, tmp_path)
    seed_history_window(owner_client, camera_id=camera_id, stream_session_id=stream_session_id)

    response = owner_client.post(
        "/api/v1/history/exports",
        headers=owner_headers,
        json={
            "export_kind": "snapshot",
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": "2026-03-30T08:00:12Z",
            "window_start": "2026-03-30T08:00:10Z",
            "window_end": "2026-03-30T08:00:14Z",
            "include_overlays": True,
        },
    )

    export_id = response.json()["id"]
    owner_client.get(f"/api/v1/history/exports/{export_id}", headers=owner_headers)

    intruder_response = intruder_client.get(
        f"/api/v1/history/exports/{export_id}/asset",
        headers=intruder_headers,
    )
    assert intruder_response.status_code == 404


def test_history_clip_export_job_reads_ready_with_protected_clip_download(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.post(
        "/api/v1/history/exports",
        headers=headers,
        json={
            "export_kind": "clip",
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": "2026-03-30T08:00:12Z",
            "window_start": "2026-03-30T08:00:10Z",
            "window_end": "2026-03-30T08:00:14Z",
            "include_overlays": True,
        },
    )

    assert response.status_code == 202
    status_response = client.get(f"/api/v1/history/exports/{response.json()['id']}", headers=headers)
    assert status_response.status_code == 200
    assert status_response.json()["status"] == "ready"
    assert status_response.json()["asset"]["content_type"] == "video/mp4"

    asset_response = client.get(
        f"/api/v1/history/exports/{status_response.json()['id']}/asset",
        headers=headers,
    )
    assert asset_response.status_code == 200
    assert asset_response.headers["content-type"] == "video/mp4"


def test_history_export_job_records_failure_reason_for_partial_gap_clip_window(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, camera_id=camera_id, stream_session_id=stream_session_id)

    response = client.post(
        "/api/v1/history/exports",
        headers=headers,
        json={
            "export_kind": "clip",
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": "2026-03-30T08:00:12Z",
            "window_start": "2026-03-30T08:00:07Z",
            "window_end": "2026-03-30T08:00:17Z",
            "include_overlays": True,
        },
    )

    assert response.status_code == 202
    job_id = response.json()["id"]

    status_response = client.get(f"/api/v1/history/exports/{job_id}", headers=headers)
    assert status_response.status_code == 200
    assert status_response.json()["status"] == "failed"
    assert "gap" in status_response.json()["failure_reason"].lower()
```

- [ ] **Step 2: Run the backend tests to verify the endpoints fail before implementation**

Run:

```bash
uv run pytest tests/system/test_history_api.py -k "history_workspace_returns_primary_secondary_timelines_and_anchor_marker or history_workspace_defaults_when_handoff_params_are_missing or history_media_playlist_requires_scoped_ticket or history_media_playlist_rejects_expired_ticket_and_workspace_refresh_returns_fresh_ticket or history_workspace_handoff_params_do_not_bypass_history_view_permission or history_export_job_is_created_pending_then_reads_ready_with_protected_asset_download or history_export_asset_rejects_non_owner_download or history_clip_export_job_reads_ready_with_protected_clip_download or history_export_job_records_failure_reason_for_partial_gap_clip_window" -v
```

Expected:

- `404 Not Found` for `/api/v1/history/*` endpoints

- [ ] **Step 3: Implement history schemas, ticketed media, anchor-aware workspace composition, real export rendering, export polling semantics, and the history router**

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
    anchor_at: datetime
    items: list[HistoryTimelineItemRead]
    alignment_warning_count_total: int


class HistoryCameraOptionRead(BaseModel):
    camera_id: int
    camera_slug: str
    display_name: str


class HistoryMediaDescriptorRead(BaseModel):
    camera_id: int
    profile: Literal["primary", "tile"]
    playlist_url: str
    expires_at: datetime
    status: str


class HistoryWorkspaceChannelRead(BaseModel):
    camera_id: int
    camera_slug: str
    display_name: str
    channel_state: Literal["ready", "gap", "no_overlay", "degraded"]
    recording_state: Literal["ready", "gap", "degraded"]
    overlay_state: Literal["ready", "no_overlay", "unaligned", "degraded"]
    anchor_label: str
    focused: bool
    media: HistoryMediaDescriptorRead


class HistoryWorkspaceDetailSummaryRead(BaseModel):
    anchor_at: datetime
    window_start: datetime
    window_end: datetime
    primary_camera_id: int
    primary_camera_name: str
    result_version_id: int | None
    result_version_slug: str | None
    alignment_warning_count_total: int
    notes: list[str]


class HistoryWorkspaceSnapshotRead(BaseModel):
    selection: HistorySelectionRead
    available_cameras: list[HistoryCameraOptionRead]
    primary_channel: HistoryWorkspaceChannelRead
    secondary_channels: list[HistoryWorkspaceChannelRead]
    detail_summary: HistoryWorkspaceDetailSummaryRead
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


class HistoryExportAssetRead(BaseModel):
    file_name: str
    content_type: str
    file_size_bytes: int
    expires_at: datetime | None


class HistoryExportJobRead(BaseModel):
    id: int
    export_kind: str
    status: str
    failure_reason: str | None
    asset: HistoryExportAssetRead | None = None
    created_at: datetime
    updated_at: datetime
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
    HistoryMediaDescriptorRead,
    HistorySelectionRead,
    HistoryTimelineItemRead,
    HistoryTimelineRead,
    HistoryWorkspaceChannelRead,
    HistoryWorkspaceDetailSummaryRead,
    HistoryWorkspaceSnapshotRead,
)
from apps.api.history.tickets import issue_history_media_ticket
from apps.api.recordings.service import build_recording_gaps, list_recording_segments
from apps.api.results.schemas import ResultOverlayRead
from apps.api.results.service import query_camera_result_coverage, query_camera_result_overlay
from apps.api.settings import get_settings


def query_history_timeline(
    db: Session,
    *,
    camera_id: int,
    anchor_at: datetime,
    start: datetime,
    end: datetime,
    result_version_id: int | None = None,
) -> HistoryTimelineRead:
    segments = list_recording_segments(db, camera_id=camera_id, start=start, end=end)
    gaps = build_recording_gaps(start=start, end=end, segments=segments)
    coverage = query_camera_result_coverage(db, camera_id, start=start, end=end, result_version_id=result_version_id)
    overlay = query_camera_result_overlay(db, camera_id, start=start, end=end, result_version_id=result_version_id)

    items = [
        HistoryTimelineItemRead(
            kind="degraded_segment" if segment.integrity_flag != "ok" or segment.status != "finalized" else "recording_segment",
            start_timestamp=segment.start_timestamp,
            end_timestamp=segment.end_timestamp,
            label="degraded_segment" if segment.integrity_flag != "ok" or segment.status != "finalized" else "recording_segment",
        )
        for segment in segments
    ]
    items.extend(
        HistoryTimelineItemRead(
            kind="playback_gap",
            start_timestamp=gap["start_timestamp"],
            end_timestamp=gap["end_timestamp"],
            label="playback_gap",
        )
        for gap in gaps
    )
    frame_timestamps = sorted(frame.absolute_timestamp for frame in overlay.frames)
    cursor = start
    for frame_timestamp in frame_timestamps:
        if frame_timestamp > cursor:
            items.append(
                HistoryTimelineItemRead(
                    kind="result_gap",
                    start_timestamp=cursor,
                    end_timestamp=frame_timestamp,
                    label="result_gap",
                )
            )
        interval_end = min(frame_timestamp + timedelta(milliseconds=250), end)
        items.append(
            HistoryTimelineItemRead(
                kind="result_coverage",
                start_timestamp=frame_timestamp,
                end_timestamp=interval_end,
                label="result_coverage",
            )
        )
        cursor = interval_end
    if cursor < end:
        items.append(
            HistoryTimelineItemRead(
                kind="result_gap",
                start_timestamp=cursor,
                end_timestamp=end,
                label="result_gap",
            )
        )
    return HistoryTimelineRead(
        camera_id=camera_id,
        anchor_at=anchor_at,
        items=sorted(items, key=lambda item: item.start_timestamp),
        alignment_warning_count_total=coverage.unaligned_frame_count,
    )


def _recording_state_at_anchor(anchor_at: datetime, timeline: HistoryTimelineRead) -> str:
    for item in timeline.items:
        if item.start_timestamp <= anchor_at <= item.end_timestamp:
            if item.kind == "playback_gap":
                return "gap"
            if item.kind == "degraded_segment":
                return "degraded"
    return "ready"


def _overlay_state_at_anchor(anchor_at: datetime, overlay: ResultOverlayRead) -> tuple[str, str]:
    anchor_frames = [
        frame
        for frame in overlay.frames
        if abs((frame.absolute_timestamp - anchor_at).total_seconds()) <= 0.25
    ]
    if not anchor_frames:
        return "no_overlay", "No overlay coverage"
    if not any(frame.alignment_status == "aligned" for frame in anchor_frames):
        return "unaligned", "Unaligned overlay"
    return "ready", "Aligned overlays ready"


def build_history_workspace(
    db: Session,
    *,
    camera_ids: list[int] | None,
    anchor_at: datetime | None,
    primary_camera_id: int | None = None,
    result_version_id: int | None = None,
) -> HistoryWorkspaceSnapshotRead:
    settings = get_settings()
    available_cameras = list_cameras(db)
    resolved_camera_ids = camera_ids or [available_cameras[0].id]
    resolved_anchor_at = anchor_at or datetime.now(UTC)
    window_end = resolved_anchor_at + timedelta(seconds=settings.history_default_window_seconds // 2)
    window_start = resolved_anchor_at - timedelta(seconds=settings.history_default_window_seconds // 2)
    cameras = [camera for camera in available_cameras if camera.id in set(resolved_camera_ids)]
    effective_primary = primary_camera_id or resolved_camera_ids[0]
    timelines = [
        query_history_timeline(
            db,
            camera_id=camera.id,
            anchor_at=resolved_anchor_at,
            start=window_start,
            end=window_end,
            result_version_id=result_version_id,
        )
        for camera in cameras
    ]

    channels: list[HistoryWorkspaceChannelRead] = []
    overlays: list[ResultOverlayRead] = []
    media: list[HistoryMediaDescriptorRead] = []

    for camera, timeline in zip(cameras, timelines):
        overlay = query_camera_result_overlay(
            db,
            camera.id,
            start=window_start,
            end=window_end,
            result_version_id=result_version_id,
        )
        overlays.append(overlay)
        recording_state = _recording_state_at_anchor(resolved_anchor_at, timeline)
        overlay_state, anchor_label = _overlay_state_at_anchor(resolved_anchor_at, overlay)
        channel_state = (
            "gap"
            if recording_state == "gap"
            else "degraded"
            if recording_state == "degraded" or overlay_state == "unaligned"
            else "no_overlay"
            if overlay_state == "no_overlay"
            else "ready"
        )
        ticket = issue_history_media_ticket(
            camera_id=camera.id,
            profile="primary" if camera.id == effective_primary else "tile",
            window_start=window_start,
            window_end=window_end,
        )
        descriptor = HistoryMediaDescriptorRead(
            camera_id=camera.id,
            profile="primary" if camera.id == effective_primary else "tile",
            playlist_url=f"/api/v1/history/media/cameras/{camera.id}/{'primary' if camera.id == effective_primary else 'tile'}/index.m3u8?ticket={ticket}",
            expires_at=datetime.now(UTC) + timedelta(seconds=get_settings().realtime_media_ticket_ttl_seconds),
            status="ready",
        )
        media.append(descriptor)
        channels.append(
            HistoryWorkspaceChannelRead(
                camera_id=camera.id,
                camera_slug=camera.slug,
                display_name=camera.name,
                channel_state=channel_state,
                recording_state=recording_state,
                overlay_state=overlay_state,
                anchor_label="Playback gap" if recording_state == "gap" else anchor_label,
                focused=camera.id == effective_primary,
                media=descriptor,
            )
        )

    primary_channel = next(channel for channel in channels if channel.camera_id == effective_primary)
    secondary_channels = [channel for channel in channels if channel.camera_id != effective_primary]
    return HistoryWorkspaceSnapshotRead(
        selection=HistorySelectionRead(
            anchor_at=resolved_anchor_at,
            window_start=window_start,
            window_end=window_end,
            primary_camera_id=effective_primary,
            camera_ids=resolved_camera_ids,
            result_version_id=result_version_id,
        ),
        available_cameras=[HistoryCameraOptionRead(camera_id=camera.id, camera_slug=camera.slug, display_name=camera.name) for camera in available_cameras],
        primary_channel=primary_channel,
        secondary_channels=secondary_channels,
        detail_summary=HistoryWorkspaceDetailSummaryRead(
            anchor_at=resolved_anchor_at,
            window_start=window_start,
            window_end=window_end,
            primary_camera_id=primary_channel.camera_id,
            primary_camera_name=primary_channel.display_name,
            result_version_id=result_version_id,
            result_version_slug=overlays[0].result_version_slug if overlays else None,
            alignment_warning_count_total=sum(timeline.alignment_warning_count_total for timeline in timelines),
            notes=[channel.anchor_label for channel in channels if channel.channel_state != "ready"],
        ),
        timelines=timelines,
        overlays=overlays,
        media=media,
        export_capabilities={"snapshot": True, "clip": True},
        server_time=datetime.now(UTC),
    )
```

```python
# apps/api/history/export_rendering.py
from __future__ import annotations

from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
import subprocess

import cv2
from sqlalchemy.orm import Session

from apps.api.db.models import HistoryExportAsset, HistoryExportJob
from apps.api.results.schemas import ResultOverlayFrameRead
from apps.api.recordings.service import build_recording_gaps, list_recording_segments
from apps.api.results.service import query_camera_result_overlay
from apps.api.settings import get_settings


class HistoryExportRenderError(RuntimeError):
    """Raised when a history export cannot be materialized from the requested window."""


def list_history_frame_paths(
    db: Session,
    *,
    camera_id: int,
    window_start: datetime,
    window_end: datetime,
) -> list[Path]:
    # Reuse the persisted Phase 4 recording-segment storage locator (`RecordingSegment.local_path`).
    # This is the existing recording boundary in the cumulative baseline, not a new raw-file discovery path.
    paths: list[Path] = []
    for segment in list_recording_segments(db, camera_id=camera_id, start=window_start, end=window_end):
        segment_dir = Path(segment.local_path)
        paths.extend(sorted(segment_dir.glob("frame-*.jpg")))
    return paths


def select_nearest_history_frame_path(
    db: Session,
    *,
    camera_id: int,
    anchor_at: datetime,
    window_start: datetime,
    window_end: datetime,
) -> Path | None:
    frame_paths = list_history_frame_paths(
        db,
        camera_id=camera_id,
        window_start=window_start,
        window_end=window_end,
    )
    return frame_paths[0] if frame_paths else None


def clip_window_overlaps_gap(
    db: Session,
    *,
    camera_id: int,
    window_start: datetime,
    window_end: datetime,
) -> bool:
    segments = list_recording_segments(db, camera_id=camera_id, start=window_start, end=window_end)
    gaps = build_recording_gaps(start=window_start, end=window_end, segments=segments)
    return len(gaps) > 0


def _draw_overlay(frame_path: Path, *, overlay_frame: ResultOverlayFrameRead | None) -> Path:
    image = cv2.imread(str(frame_path))
    if image is None:
        raise HistoryExportRenderError(f"Failed to read source frame {frame_path}")
    if overlay_frame is not None:
        for track in overlay_frame.tracks:
            x1, y1, x2, y2 = [int(value) for value in track.bbox]
            cv2.rectangle(image, (x1, y1), (x2, y2), (0, 220, 255), 2)
            cv2.putText(image, f"#{track.track_id}", (x1, max(18, y1 - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 220, 255), 1)
    rendered_path = frame_path.parent / f"rendered-{frame_path.name}"
    written = cv2.imwrite(str(rendered_path), image)
    if written is not True:
        raise HistoryExportRenderError(f"Failed to write rendered frame {rendered_path}")
    return rendered_path


def materialize_snapshot_export(db: Session, *, job: HistoryExportJob, export_root: Path) -> HistoryExportAsset:
    # Phase 7 policy: snapshot export is point-in-time. If the anchor frame exists, the export succeeds
    # even when the surrounding window has playback gaps.
    frame_path = select_nearest_history_frame_path(
        db,
        camera_id=job.primary_camera_id,
        anchor_at=job.anchor_at,
        window_start=job.window_start,
        window_end=job.window_end,
    )
    if frame_path is None:
        raise HistoryExportRenderError("Requested snapshot range falls inside a playback gap.")
    overlay = query_camera_result_overlay(
        db,
        job.primary_camera_id,
        start=job.window_start,
        end=job.window_end,
        result_version_id=job.result_version_id,
    )
    overlay_frame = overlay.frames[0] if job.include_overlays and overlay.frames else None
    rendered_frame_path = _draw_overlay(frame_path, overlay_frame=overlay_frame)
    asset_bytes = rendered_frame_path.read_bytes()
    asset_path = export_root / "snapshot.jpg"
    asset_path.write_bytes(asset_bytes)
    settings = get_settings()
    return HistoryExportAsset(
        export_job_id=job.id,
        storage_path=str(asset_path),
        file_name=asset_path.name,
        content_type="image/jpeg",
        file_size_bytes=len(asset_bytes),
        checksum=sha256(asset_bytes).hexdigest(),
        expires_at=job.created_at + timedelta(seconds=settings.history_export_asset_ttl_seconds),
    )


def materialize_clip_export(db: Session, *, job: HistoryExportJob, export_root: Path) -> HistoryExportAsset:
    # Phase 7 policy: clip export requires continuous coverage for the full requested window and never shrinks silently.
    frame_paths = list_history_frame_paths(
        db,
        camera_id=job.primary_camera_id,
        window_start=job.window_start,
        window_end=job.window_end,
    )
    if not frame_paths or clip_window_overlaps_gap(db, camera_id=job.primary_camera_id, window_start=job.window_start, window_end=job.window_end):
        raise HistoryExportRenderError("Clip export requires continuous playback coverage across the full requested window.")
    frame_dir = export_root / "frames"
    frame_dir.mkdir(parents=True, exist_ok=True)
    for frame_index, frame_path in enumerate(frame_paths):
        rendered_path = _draw_overlay(frame_path, overlay_frame=None)
        target_path = frame_dir / f"frame-{frame_index:06d}.jpg"
        target_path.write_bytes(rendered_path.read_bytes())
    asset_path = export_root / "clip.mp4"
    command = [
        "ffmpeg",
        "-y",
        "-framerate",
        "4",
        "-i",
        str(frame_dir / "frame-%06d.jpg"),
        "-pix_fmt",
        "yuv420p",
        str(asset_path),
    ]
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    if completed.returncode != 0:
        raise HistoryExportRenderError(completed.stderr.strip() or "ffmpeg failed while building the clip export.")
    asset_bytes = asset_path.read_bytes()
    settings = get_settings()
    return HistoryExportAsset(
        export_job_id=job.id,
        storage_path=str(asset_path),
        file_name=asset_path.name,
        content_type="video/mp4",
        file_size_bytes=len(asset_bytes),
        checksum=sha256(asset_bytes).hexdigest(),
        expires_at=job.created_at + timedelta(seconds=settings.history_export_asset_ttl_seconds),
    )
```

```python
# apps/api/history/export_service.py
from pathlib import Path

from fastapi import HTTPException, status
from sqlalchemy import select

from apps.api.db.models import HistoryExportAsset, HistoryExportJob
from apps.api.history.export_rendering import (
    HistoryExportRenderError,
    materialize_clip_export,
    materialize_snapshot_export,
)
from apps.api.history.schemas import HistoryExportAssetRead, HistoryExportJobCreate, HistoryExportJobRead
from apps.api.settings import get_settings


def _job_to_read(job: HistoryExportJob, asset: HistoryExportAsset | None = None) -> HistoryExportJobRead:
    effective_asset = asset
    return HistoryExportJobRead(
        id=job.id,
        export_kind=job.export_kind,
        status=job.status,
        failure_reason=job.failure_reason,
        asset=None
        if effective_asset is None
        else HistoryExportAssetRead(
            file_name=effective_asset.file_name,
            content_type=effective_asset.content_type,
            file_size_bytes=effective_asset.file_size_bytes,
            expires_at=effective_asset.expires_at,
        ),
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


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
        status="pending",
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return _job_to_read(job)


def process_history_export_job(db: Session, *, export_job_id: int, user_id: int) -> HistoryExportJob:
    job = db.get(HistoryExportJob, export_job_id)
    if job is None or job.requested_by_user_id != user_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="History export job not found")
    if job.status in {"ready", "failed"}:
        return job

    job.status = "processing"
    db.add(job)
    db.commit()
    db.refresh(job)

    export_root = get_settings().history_exports_root / str(job.id)
    export_root.mkdir(parents=True, exist_ok=True)
    try:
        asset = (
            materialize_snapshot_export(db, job=job, export_root=export_root)
            if job.export_kind == "snapshot"
            else materialize_clip_export(db, job=job, export_root=export_root)
        )
    except HistoryExportRenderError as error:
        job.status = "failed"
        job.failure_reason = str(error)
        db.add(job)
        db.commit()
        db.refresh(job)
        return job

    db.add(asset)
    job.status = "ready"
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def get_history_export_job(db: Session, *, export_job_id: int, user_id: int) -> HistoryExportJobRead:
    job = process_history_export_job(db, export_job_id=export_job_id, user_id=user_id)
    asset = db.scalar(
        select(HistoryExportAsset)
        .where(HistoryExportAsset.export_job_id == job.id)
        .order_by(HistoryExportAsset.id.asc())
    )
    return _job_to_read(job, asset)


def resolve_history_export_asset(db: Session, *, export_job_id: int, user_id: int) -> tuple[Path, str]:
    job = db.get(HistoryExportJob, export_job_id)
    if job is None or job.requested_by_user_id != user_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="History export job not found")
    if job.status != "ready":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="History export asset is not ready")
    asset = db.scalar(
        select(HistoryExportAsset)
        .where(HistoryExportAsset.export_job_id == export_job_id)
        .order_by(HistoryExportAsset.id.asc())
    )
    if asset is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="History export asset not found")
    return Path(asset.storage_path), asset.content_type
```

```python
# apps/api/routes/history.py
router = APIRouter(prefix="/history", tags=["history"])


@router.get("/workspace", response_model=HistoryWorkspaceSnapshotRead)
def get_history_workspace(
    camera_ids: list[int] | None = Query(default=None),
    anchor_at: datetime | None = Query(default=None),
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
    anchor_at: datetime = Query(...),
    result_version_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("history:view")),
) -> HistoryTimelineRead:
    return query_history_timeline(
        db,
        camera_id=camera_id,
        anchor_at=anchor_at,
        start=start,
        end=end,
        result_version_id=result_version_id,
    )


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

# inside create_app(), after the existing realtime router registration:
app.include_router(history_router, prefix=settings.api_prefix)
```

- [ ] **Step 4: Run the backend tests to verify the history API passes**

Run:

```bash
uv run pytest tests/system/test_history_api.py -k "history_workspace_returns_primary_secondary_timelines_and_anchor_marker or history_workspace_defaults_when_handoff_params_are_missing or history_media_playlist_requires_scoped_ticket or history_media_playlist_rejects_expired_ticket_and_workspace_refresh_returns_fresh_ticket or history_workspace_handoff_params_do_not_bypass_history_view_permission or history_export_job_is_created_pending_then_reads_ready_with_protected_asset_download or history_export_asset_rejects_non_owner_download or history_clip_export_job_reads_ready_with_protected_clip_download or history_export_job_records_failure_reason_for_partial_gap_clip_window" -v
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
  apps/api/history/export_rendering.py \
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


test("loads a default history workspace when /history is opened directly", async () => {
  window.history.pushState({}, "", "/history");

  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(jsonResponse(createHistoryWorkspace()));

  render(<HistoryPage accessToken="phase7-token" />);

  expect(await screen.findByRole("heading", { name: "Historical Analysis" })).toBeInTheDocument();
  expect(fetchMock).toHaveBeenCalledWith(
    expect.stringContaining("/history/workspace"),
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
export type HistoryWorkspaceChannel = {
  camera_id: number;
  camera_slug: string;
  display_name: string;
  channel_state: "ready" | "gap" | "no_overlay" | "degraded";
  recording_state: "ready" | "gap" | "degraded";
  overlay_state: "ready" | "no_overlay" | "unaligned" | "degraded";
  anchor_label: string;
  focused: boolean;
  media: {
    camera_id: number;
    profile: "primary" | "tile";
    playlist_url: string;
    expires_at: string;
    status: string;
  };
};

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
  timelines: Array<{
    camera_id: number;
    anchor_at: string;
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
    cameraIds?: number[];
    anchorAt?: string;
    primaryCameraId?: number | null;
    resultVersionId?: number | null;
  },
) {
  const params = new URLSearchParams();
  if (anchorAt !== undefined) {
    params.set("anchor_at", anchorAt);
  }
  for (const cameraId of cameraIds ?? []) {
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
  const [selectedCameraIds, setSelectedCameraIds] = useState<number[]>([]);
  const [primaryCameraId, setPrimaryCameraId] = useState<number | null>(null);
  const [anchorAt, setAnchorAt] = useState(searchParams.get("anchor_at") ?? new Date().toISOString());

  const requestedCameraId = Number(searchParams.get("camera_id") ?? "0");
  const initialCameraIds = useMemo(() => [requestedCameraId].filter((value) => value > 0), [requestedCameraId]);

  useEffect(() => {
    if (initialCameraIds.length > 0 && selectedCameraIds.length === 0) {
      setSelectedCameraIds(initialCameraIds);
      setPrimaryCameraId(initialCameraIds[0]);
    }
  }, [initialCameraIds, selectedCameraIds.length]);

  useEffect(() => {
    let cancelled = false;
    getHistoryWorkspace(accessToken, {
      cameraIds: selectedCameraIds,
      anchorAt,
      primaryCameraId,
    })
      .then((nextWorkspace) => {
        if (!cancelled) {
          setWorkspace(nextWorkspace);
          setPrimaryCameraId(nextWorkspace.selection.primary_camera_id);
          setSelectedCameraIds(nextWorkspace.selection.camera_ids);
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
  }, [accessToken, anchorAt, primaryCameraId, selectedCameraIds]);

  if (error !== null) {
    return <section className="page"><h2 className="page__title">Historical Analysis</h2><p>{error}</p></section>;
  }

  if (workspace === null) {
    return <section className="page"><h2 className="page__title">Historical Analysis</h2><p>Loading replay workspace…</p></section>;
  }

  return (
    <section className="page">
      <h2 className="page__title">Historical Analysis</h2>
      <p data-testid="history-anchor">{workspace.selection.anchor_at}</p>
    </section>
  );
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
- Create: `apps/web/src/history/HistoryDetailSummary.tsx`
- Modify: `apps/web/src/pages/HistoryPage.tsx`
- Modify: `apps/web/src/styles.css`
- Modify: `apps/web/src/pages/HistoryPage.test.tsx`

- [ ] **Step 1: Write the failing UI tests for timeline layers, shared-anchor promotion, aligned overlays, and local per-camera degradation states**

```tsx
// apps/web/src/pages/HistoryPage.test.tsx
test("renders recording coverage, result coverage, and the current anchor distinctly", async () => {
  window.history.pushState({}, "", "/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(jsonResponse(createHistoryWorkspace()));

  render(<HistoryPage accessToken="phase7-token" />);

  await screen.findByRole("heading", { name: "Historical Analysis" });
  expect(screen.getByTestId("history-timeline-anchor")).toHaveTextContent("2026-03-30T08:00:12Z");
  expect(screen.getAllByText("recording_segment").length).toBeGreaterThan(0);
  expect(screen.getAllByText("result_coverage").length).toBeGreaterThan(0);
  expect(screen.getAllByText("playback_gap").length).toBeGreaterThan(0);
});


test("scrubbing the timeline updates the shared anchor and refetches aligned workspace", async () => {
  window.history.pushState({}, "", "/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");
  fetchMock
    .mockResolvedValueOnce(jsonResponse(runtimeConfig))
    .mockResolvedValueOnce(jsonResponse(createHistoryWorkspace()))
    .mockResolvedValueOnce(jsonResponse(createHistoryWorkspace({ anchorAt: "2026-03-30T08:00:14Z" })));

  render(<HistoryPage accessToken="phase7-token" />);

  await screen.findByRole("heading", { name: "Historical Analysis" });
  fireEvent.change(screen.getByLabelText("Replay position"), { target: { value: "7" } });

  expect(await screen.findByTestId("history-anchor")).toHaveTextContent("2026-03-30T08:00:14Z");
});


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
  expect(screen.getByText("Primary camera: Demo Camera 02")).toBeInTheDocument();
});


test("single-camera replay surfaces aligned overlays when available", async () => {
  window.history.pushState({}, "", "/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(jsonResponse(createHistoryWorkspace()));

  render(<HistoryPage accessToken="phase7-token" />);

  expect(await screen.findByText("Aligned overlays ready")).toBeInTheDocument();
});


test("synchronized replay keeps secondary cameras around the same anchor", async () => {
  window.history.pushState({}, "", "/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");
  fetchMock
    .mockResolvedValueOnce(jsonResponse(runtimeConfig))
    .mockResolvedValueOnce(jsonResponse(createHistoryWorkspace()))
    .mockResolvedValueOnce(jsonResponse(createHistoryWorkspace({ replayMode: "synchronized", cameraIds: [101, 102] })));

  render(<HistoryPage accessToken="phase7-token" />);

  await screen.findByRole("heading", { name: "Historical Analysis" });
  fireEvent.click(screen.getByLabelText("Synchronized"));
  fireEvent.click(screen.getByLabelText("Demo Camera 02"));

  expect(await screen.findByText("Demo Camera 02")).toBeInTheDocument();
  expect(screen.getByTestId("history-anchor")).toHaveTextContent("2026-03-30T08:00:12Z");
});


test("renders gap, no-overlay, and unaligned states per channel without hiding other channels", async () => {
  window.history.pushState({}, "", "/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(
    jsonResponse(
      createHistoryWorkspace({
        secondaryOverlayState: "no_overlay",
        secondaryChannelState: "no_overlay",
        tertiaryOverlayState: "unaligned",
        tertiaryChannelState: "degraded",
      }),
    ),
  );

  render(<HistoryPage accessToken="phase7-token" />);

  expect(await screen.findByText("Playback gap")).toBeInTheDocument();
  expect(await screen.findByText("No overlay coverage")).toBeInTheDocument();
  expect(await screen.findByText("Unaligned overlay")).toBeInTheDocument();
  expect(screen.getByText("Selected window summary")).toBeInTheDocument();
  expect(screen.getByText("Demo Camera 01")).toBeInTheDocument();
  expect(screen.getByText("Demo Camera 02")).toBeInTheDocument();
});


test("renders degraded recording separately from unaligned overlay", async () => {
  window.history.pushState({}, "", "/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(
    jsonResponse(
      createHistoryWorkspace({
        secondaryRecordingState: "degraded",
        secondaryOverlayState: "ready",
      }),
    ),
  );

  render(<HistoryPage accessToken="phase7-token" />);

  expect(await screen.findByText("Recording degraded")).toBeInTheDocument();
});
```

- [ ] **Step 2: Run the UI tests to verify they fail**

Run:

```bash
npm --prefix apps/web test -- --run src/pages/HistoryPage.test.tsx
```

Expected:

- The tests fail because the page only renders bootstrap text and does not yet support timeline layers, promotion, detail summary, or channel-state badges

- [ ] **Step 3: Implement timeline rendering, shared-anchor primary/secondary playback, local degradation states, and the detail-summary region**

```tsx
// apps/web/src/history/HistorySelectionBar.tsx
type HistorySelectionBarProps = {
  anchorAt: string;
  replayMode: "single" | "synchronized";
  availableCameras: HistoryWorkspaceSnapshot["available_cameras"];
  selectedCameraIds: number[];
  onAnchorChange: (nextAnchorAt: string) => void;
  onReplayModeChange: (nextMode: "single" | "synchronized") => void;
  onToggleCamera: (cameraId: number) => void;
};

export function HistorySelectionBar({
  anchorAt,
  replayMode,
  availableCameras,
  selectedCameraIds,
  onAnchorChange,
  onReplayModeChange,
  onToggleCamera,
}: HistorySelectionBarProps) {
  return (
    <section className="history-selection-bar">
      <fieldset className="history-selection-bar__mode">
        <label>
          <input
            type="radio"
            name="history-replay-mode"
            checked={replayMode === "single"}
            onChange={() => onReplayModeChange("single")}
          />
          Single camera
        </label>
        <label>
          <input
            type="radio"
            name="history-replay-mode"
            checked={replayMode === "synchronized"}
            onChange={() => onReplayModeChange("synchronized")}
          />
          Synchronized
        </label>
      </fieldset>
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
  anchorAt: string;
  windowStart: string;
  windowEnd: string;
  timelines: HistoryWorkspaceSnapshot["timelines"];
  onScrub: (nextAnchorAt: string) => void;
};

export function HistoryTimeline({ anchorAt, windowStart, windowEnd, timelines, onScrub }: HistoryTimelineProps) {
  const startMillis = Date.parse(windowStart);
  const endMillis = Date.parse(windowEnd);
  const anchorMillis = Date.parse(anchorAt);
  const durationMillis = Math.max(endMillis - startMillis, 1);
  const scrubValue = String(Math.round((anchorMillis - startMillis) / 1000));
  return (
    <div className="history-timeline">
      <div className="history-timeline__anchor" data-testid="history-timeline-anchor">
        {anchorAt}
      </div>
      <label className="history-timeline__scrubber">
        Replay position
        <input
          aria-label="Replay position"
          type="range"
          min="0"
          max={String(Math.round(durationMillis / 1000))}
          value={scrubValue}
          onChange={(event) => {
            const nextAnchorAt = new Date(startMillis + Number(event.target.value) * 1000).toISOString();
            onScrub(nextAnchorAt);
          }}
        />
      </label>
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

import type { HistoryWorkspaceChannel, HistoryWorkspaceSnapshot } from "./types";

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
      {channel.recording_state === "degraded" ? <p>Recording degraded</p> : null}
      {channel.overlay_state === "no_overlay" ? <p>No overlay coverage</p> : null}
      {channel.overlay_state === "unaligned" ? <p>Unaligned overlay</p> : null}
      {channel.overlay_state === "ready" ? <p>Aligned overlays ready</p> : null}
      <div className="history-playback__surface">
        <HlsVideo media={media} muted={!isPrimary} />
        {overlay !== null ? <RealtimeOverlayLayer overlay={overlay} /> : null}
      </div>
    </article>
  );
}
```

```tsx
// apps/web/src/history/HistoryDetailSummary.tsx
import type { HistoryWorkspaceSnapshot } from "./types";

type HistoryDetailSummaryProps = {
  detailSummary: HistoryWorkspaceSnapshot["detail_summary"];
};

export function HistoryDetailSummary({ detailSummary }: HistoryDetailSummaryProps) {
  return (
    <aside className="history-detail-summary">
      <h3>Selected window summary</h3>
      <p>Primary camera: {detailSummary.primary_camera_name}</p>
      <p>Window: {detailSummary.window_start} to {detailSummary.window_end}</p>
      <p>Alignment warnings: {detailSummary.alignment_warning_count_total}</p>
      {detailSummary.notes.map((note) => (
        <p key={note}>{note}</p>
      ))}
    </aside>
  );
}
```

```tsx
// apps/web/src/pages/HistoryPage.tsx
const [primaryCameraId, setPrimaryCameraId] = useState<number | null>(null);
const [selectedCameraIds, setSelectedCameraIds] = useState<number[]>(initialCameraIds);
const [anchorState, setAnchorState] = useState(anchorAt);
const [replayMode, setReplayMode] = useState<"single" | "synchronized">("single");

useEffect(() => {
  if (workspace !== null) {
    setPrimaryCameraId(workspace.selection.primary_camera_id);
    setSelectedCameraIds(workspace.selection.camera_ids);
  }
}, [workspace]);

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

const primaryChannel = workspace.primary_channel;
const secondaryChannels = workspace.secondary_channels;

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
      replayMode={replayMode}
      availableCameras={workspace.available_cameras}
      selectedCameraIds={selectedCameraIds}
      onAnchorChange={setAnchorState}
      onReplayModeChange={setReplayMode}
      onToggleCamera={toggleCamera}
    />

    <HistoryTimeline
      anchorAt={workspace.selection.anchor_at}
      windowStart={workspace.selection.window_start}
      windowEnd={workspace.selection.window_end}
      timelines={workspace.timelines}
      onScrub={setAnchorState}
    />

    <div className="history-page__workspace">
      <HistoryPlaybackPanel
        channel={primaryChannel}
        media={workspace.media.find((item) => item.camera_id === primaryChannel.camera_id && item.profile === "primary") ?? null}
        overlay={workspace.overlays.find((item) => item.camera_id === primaryChannel.camera_id) ?? null}
        isPrimary
        onPromote={setPrimaryCameraId}
      />
      {replayMode === "synchronized" ? (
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
      ) : null}
      <HistoryDetailSummary detailSummary={workspace.detail_summary} />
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
  grid-template-columns: minmax(0, 2fr) minmax(18rem, 1fr);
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

.history-timeline__anchor {
  font-size: 0.875rem;
  color: rgba(255, 255, 255, 0.72);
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

.history-detail-summary {
  border: 1px solid rgba(255, 255, 255, 0.12);
  border-radius: 1rem;
  padding: 1rem;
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

- The timeline-layer test `PASS`es
- The timeline-scrub test `PASS`es
- The shared-anchor promotion test `PASS`es
- The aligned-overlay happy-path test `PASS`es
- The synchronized-mode test `PASS`es
- The per-camera gap/no-overlay/unaligned state test `PASS`es
- The degraded-recording distinction test `PASS`es

- [ ] **Step 5: Commit the replay workspace UI**

```bash
git add \
  apps/web/src/history/HistoryTimeline.tsx \
  apps/web/src/history/HistorySelectionBar.tsx \
  apps/web/src/history/HistoryPlaybackPanel.tsx \
  apps/web/src/history/HistoryDetailSummary.tsx \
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

- [ ] **Step 1: Write the failing frontend tests for snapshot polling/download and clip failure handling**

```tsx
// apps/web/src/pages/HistoryPage.test.tsx
test("downloads a snapshot asset when the export job settles ready", async () => {
  window.history.pushState({}, "", "/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");
  fetchMock
    .mockResolvedValueOnce(jsonResponse(runtimeConfig))
    .mockResolvedValueOnce(jsonResponse(createHistoryWorkspace()))
    .mockResolvedValueOnce(
      jsonResponse({
        id: 77,
        export_kind: "snapshot",
        status: "pending",
        failure_reason: null,
        created_at: "2026-03-30T08:00:12Z",
        updated_at: "2026-03-30T08:00:12Z",
        asset: null,
      }),
    )
    .mockResolvedValueOnce(
      jsonResponse({
        id: 77,
        export_kind: "snapshot",
        status: "ready",
        failure_reason: null,
        created_at: "2026-03-30T08:00:12Z",
        updated_at: "2026-03-30T08:00:13Z",
        asset: {
          file_name: "snapshot.jpg",
          content_type: "image/jpeg",
          file_size_bytes: 6,
          expires_at: "2026-03-30T09:00:12Z",
        },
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


test("downloads a clip asset when the export job settles ready", async () => {
  window.history.pushState({}, "", "/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");
  fetchMock
    .mockResolvedValueOnce(jsonResponse(runtimeConfig))
    .mockResolvedValueOnce(jsonResponse(createHistoryWorkspace()))
    .mockResolvedValueOnce(
      jsonResponse({
        id: 79,
        export_kind: "clip",
        status: "pending",
        failure_reason: null,
        created_at: "2026-03-30T08:00:12Z",
        updated_at: "2026-03-30T08:00:12Z",
        asset: null,
      }),
    )
    .mockResolvedValueOnce(
      jsonResponse({
        id: 79,
        export_kind: "clip",
        status: "ready",
        failure_reason: null,
        created_at: "2026-03-30T08:00:12Z",
        updated_at: "2026-03-30T08:00:13Z",
        asset: {
          file_name: "clip.mp4",
          content_type: "video/mp4",
          file_size_bytes: 12,
          expires_at: "2026-03-30T09:00:12Z",
        },
      }),
    )
    .mockResolvedValueOnce(new Response(new Blob(["phase7-clip"], { type: "video/mp4" })));

  const createObjectURL = vi.fn(() => "blob:phase7-clip");
  window.URL.createObjectURL = createObjectURL;

  render(<HistoryPage accessToken="phase7-token" />);

  fireEvent.click(await screen.findByRole("button", { name: "Export clip" }));

  await waitFor(() => expect(createObjectURL).toHaveBeenCalledTimes(1));
  expect(await screen.findByText("clip.mp4 ready")).toBeInTheDocument();
});


test("promoting a secondary camera changes the default export target", async () => {
  window.history.pushState({}, "", "/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");
  fetchMock
    .mockResolvedValueOnce(jsonResponse(runtimeConfig))
    .mockResolvedValueOnce(jsonResponse(createHistoryWorkspace()))
    .mockResolvedValueOnce(jsonResponse(createHistoryWorkspace({ primaryCameraId: 102 })))
    .mockResolvedValueOnce(
      jsonResponse({
        id: 80,
        export_kind: "snapshot",
        status: "failed",
        failure_reason: "phase7-test-stop",
        created_at: "2026-03-30T08:00:12Z",
        updated_at: "2026-03-30T08:00:13Z",
        asset: null,
      }),
    );

  render(<HistoryPage accessToken="phase7-token" />);

  await screen.findByRole("heading", { name: "Historical Analysis" });
  fireEvent.click(screen.getByRole("button", { name: "Promote Demo Camera 02" }));
  fireEvent.click(await screen.findByRole("button", { name: "Export snapshot" }));

  const exportCall = fetchMock.mock.calls.find(([url]) => String(url).includes("/history/exports"));
  expect(exportCall).toBeDefined();
  expect(JSON.parse(String(exportCall?.[1]?.body))).toMatchObject({
    primary_camera_id: 102,
  });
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
        status: "pending",
        failure_reason: null,
        created_at: "2026-03-30T08:00:12Z",
        updated_at: "2026-03-30T08:00:12Z",
        asset: null,
      }),
    )
    .mockResolvedValueOnce(
      jsonResponse({
        id: 78,
        export_kind: "clip",
        status: "failed",
        failure_reason: "Requested range is entirely inside a playback gap.",
        created_at: "2026-03-30T08:00:12Z",
        updated_at: "2026-03-30T08:00:13Z",
        asset: null,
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
export type HistoryExportAsset = {
  file_name: string;
  content_type: string;
  file_size_bytes: number;
  expires_at: string | null;
};

export type HistoryExportJob = {
  id: number;
  export_kind: "snapshot" | "clip";
  status: "pending" | "processing" | "ready" | "failed";
  failure_reason: string | null;
  asset: HistoryExportAsset | null;
  created_at: string;
  updated_at: string;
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
          {lastJob.asset !== null
            ? `${lastJob.asset.file_name} ready`
            : lastJob.failure_reason ?? `${lastJob.export_kind} ${lastJob.status}`}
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

async function pollHistoryExportUntilSettled(exportJobId: number): Promise<HistoryExportJob> {
  for (let attempt = 0; attempt < 5; attempt += 1) {
    const job = await getHistoryExport(accessToken, exportJobId);
    if (job.status === "ready" || job.status === "failed") {
      return job;
    }
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
  return getHistoryExport(accessToken, exportJobId);
}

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
    const settledJob =
      job.status === "ready" || job.status === "failed"
        ? job
        : await pollHistoryExportUntilSettled(job.id);
    setLastExportJob(settledJob);
    if (settledJob.status === "ready") {
      const { blob } = await downloadHistoryExportAsset(accessToken, settledJob.id);
      const blobUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = blobUrl;
      link.download = settledJob.asset?.file_name ?? `${settledJob.export_kind}-export`;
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

- The snapshot polling/download test `PASS`es
- The clip polling/download test `PASS`es
- The promoted-primary export-target test `PASS`es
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
- This suite explicitly reuses `/realtime` handoff coverage from `tests/system/test_realtime_api.py::test_realtime_dashboard_snapshot_includes_unified_events_focus_media_and_handoffs` and `tests/system/test_realtime_runtime.py`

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
- This suite explicitly reuses `/realtime` handoff coverage from `src/pages/RealtimePage.test.tsx` including the `"surfaces a history handoff link and a return-to-manual affordance from the active channel context"` case

- [ ] **Step 3: Smoke-check the history route through the app shell with both replay and export flows**

Run:

```bash
uv run pytest tests/system/test_history_api.py -k "history_workspace_returns_primary_secondary_timelines_and_anchor_marker" -v
uv run pytest tests/system/test_realtime_api.py -k "unified_events_focus_media_and_handoffs" -v
uv run pytest tests/system/test_history_api.py -k "history_export_job_is_created_pending_then_reads_ready_with_protected_asset_download or history_clip_export_job_reads_ready_with_protected_clip_download or history_export_job_records_failure_reason_for_partial_gap_clip_window" -v
npm --prefix apps/web test -- --run src/pages/RealtimePage.test.tsx -t "surfaces a history handoff link and a return-to-manual affordance from the active channel context"
npm --prefix apps/web test -- --run src/pages/HistoryPage.test.tsx -t "loads the history workspace from realtime handoff query params|loads a default history workspace when /history is opened directly|scrubbing the timeline updates the shared anchor and refetches aligned workspace|synchronized replay keeps secondary cameras around the same anchor|renders gap, no-overlay, and unaligned states per channel without hiding other channels|downloads a snapshot asset when the export job settles ready|downloads a clip asset when the export job settles ready|shows a clip export failure reason without clearing the workspace"
```

Expected:

- The backend handoff/bootstrap test `PASS`es
- The reused realtime-to-history handoff backend contract test `PASS`es
- The backend export success/failure smoke tests `PASS`
- The reused realtime-to-history handoff frontend test `PASS`es
- The frontend default-bootstrap, scrub, shared-anchor, visible-gap, and snapshot/clip export smoke tests `PASS`

- [ ] **Step 4: Record the final Phase 7 feature commit**

```bash
git status --short
git log --oneline --decorate -n 6
```

Expected:

- The worktree is clean aside from any intentionally uncommitted local environment files
- The Phase 7 feature commits are visible in recent history
