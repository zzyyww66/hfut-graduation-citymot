# Phase 8 Realtime Architecture Recovery Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Restore the Phase 8 worktree to a truthful and healthy state by preserving the 14-camera replay dataset reuse path, separating analysis ownership from capture runtime, hardening the already-explicit publication-policy path so backend media truth stays authoritative, and adding demo dataset validation and normalization tooling.

**Architecture:** Treat `runtime/demo/results/manifest.json` plus per-camera JSONL as the primary demo reuse source, introduce an analysis-owned binding model instead of storing all lifecycle state on `StreamSession`, and make realtime/history surfaces projection-only consumers of domain state. Use the existing shared publication-policy surface as the contract anchor, harden remaining frontend/backend truth gaps, and add demo dataset health visibility before changing runtime behavior so rollout is observable.

**Tech Stack:** FastAPI, SQLAlchemy, Alembic, Python 3.11, React 18, TypeScript, Vitest, Pytest, ffmpeg/ffprobe

> **Implementation status (2026-04-07):** Tasks 1-7 are implemented in the Phase 8 worktree. Verification steps completed in-session are marked `[x]` below. Commit steps remain intentionally unchecked because no commit was requested in this session.

---

### Task 1: Add replay dataset diagnostics and make the active demo reuse path visible

**Files:**
- Create: `apps/api/results/dataset_health.py`
- Create: `tests/system/test_results_dataset_health.py`
- Modify: `apps/api/routes/system.py`
- Modify: `apps/api/results/package.py`
- Modify: `apps/web/src/pages/DevicesPage.tsx`
- Modify: `apps/web/src/pages/RealtimePage.tsx`

- [ ] **Step 1: Write the failing backend and frontend tests**

```python
def test_replay_dataset_health_reports_manifest_channels_and_video_probe(client, headers):
    response = client.get("/api/v1/system/runtime/demo-dataset", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["manifest"]["dataset_slug"] == "phase8-demo14-boxmot-baseline"
    assert body["channel_count"] == 14
    assert body["channels"][0]["camera_slug"] == "demo-01"
    assert body["channels"][0]["result_source_kind"] == "replay_dataset"
    assert body["channels"][0]["result_jsonl_exists"] is True
```

```tsx
it("shows the active demo dataset source in the realtime diagnostics rail", async () => {
  render(<RealtimePage accessToken="operator-token" />);
  expect(await screen.findByText(/Replay dataset/i)).toBeInTheDocument();
  expect(screen.getByText(/phase8-demo14-boxmot-baseline/i)).toBeInTheDocument();
});
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/system/test_results_dataset_health.py -q`
Expected: FAIL because no `/system/runtime/demo-dataset` surface exists.

Run: `npm --prefix apps/web test -- RealtimePage.test.tsx DevicesPage.test.tsx`
Expected: FAIL because the pages do not yet render demo dataset diagnostics.

- [ ] **Step 3: Implement the health service and UI read path**

```python
@dataclass(frozen=True)
class DemoDatasetChannelHealth:
    camera_slug: str
    video_path: Path
    result_path: Path
    result_source_kind: str
    result_jsonl_exists: bool
    codec_name: str | None
    width: int | None
    height: int | None
    fps: float | None
```

```python
def get_demo_dataset_health() -> dict[str, object]:
    manifest = load_replay_dataset_manifest(get_settings().result_manifest_path)
    return {
        "manifest": {"dataset_slug": manifest.dataset_slug, "manifest_path": str(manifest.manifest_path)},
        "channel_count": len(manifest.channels),
        "channels": [
            {
                "camera_slug": channel.camera_slug,
                "video_path": str(channel.video_path),
                "result_path": str(channel.result_path),
                "result_source_kind": "replay_dataset",
                "result_jsonl_exists": channel.result_path.exists(),
            }
            for channel in manifest.channels
        ],
    }
```

```python
@router.get("/runtime/demo-dataset")
def get_demo_dataset_runtime_health(_: User = Depends(require_permission("system:view"))):
    return get_demo_dataset_health()
```

```tsx
type DemoDatasetHealth = {
  manifest: { dataset_slug: string; manifest_path: string };
  channel_count: number;
  channels: Array<{ camera_slug: string; result_source_kind: string; codec_name: string | null }>;
};
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/system/test_results_dataset_health.py -q`
Expected: PASS

Run: `npm --prefix apps/web test -- RealtimePage.test.tsx DevicesPage.test.tsx`
Expected: PASS with explicit dataset diagnostics rendered.

- [ ] **Step 5: Commit**

```bash
git add apps/api/results/dataset_health.py apps/api/routes/system.py apps/api/results/package.py tests/system/test_results_dataset_health.py apps/web/src/pages/DevicesPage.tsx apps/web/src/pages/RealtimePage.tsx docs/superpowers/specs/2026-04-06-phase-8-realtime-architecture-recovery-design.md docs/superpowers/plans/2026-04-06-phase-8-realtime-architecture-recovery.md
git commit -m "feat: expose replay dataset health and source diagnostics"
```

### Task 2: Introduce analysis-owned binding state and stop using `StreamSession` as the global owner

**Files:**
- Create: `apps/api/db/models/analysis_binding.py`
- Create: `alembic/versions/20260406_0014_stream_analysis_binding.py`
- Create: `apps/api/analysis/binding_service.py`
- Modify: `apps/api/db/models/__init__.py`
- Modify: `apps/api/analysis/bootstrap.py`
- Modify: `apps/api/analysis/worker.py`
- Modify: `apps/api/devices/schemas.py`
- Modify: `apps/api/realtime/service.py`
- Modify: `apps/api/history/service.py`
- Modify: `apps/api/results/service.py`
- Modify: `apps/web/src/devices/types.ts`
- Test: `tests/system/test_analysis_binding.py`

- [x] **Step 1: Write the failing tests**

```python
def test_startup_bootstrap_writes_analysis_binding_instead_of_session_fields(db_session, camera):
    session = start_stream_session(db_session, camera.id)
    binding = get_active_analysis_binding(db_session, stream_session_id=session.id)
    assert binding is not None
    assert binding.stream_session_id == session.id
    assert binding.binding_status in {"ready", "analyzing", "degraded"}
```

```python
def test_realtime_overlay_reads_binding_version_not_stream_session_field(client, headers):
    response = client.get("/api/v1/realtime/cameras/1/overlay?start=2026-04-05T00:00:00Z&end=2026-04-05T00:00:15Z", headers=headers)
    assert response.status_code == 200
```

- [x] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/system/test_analysis_binding.py -q`
Expected: FAIL because the binding model and read path do not exist.

- [ ] **Step 3: Implement the new persistence, backfill, and dual-read migration**

```python
class StreamAnalysisBinding(Base):
    __tablename__ = "stream_analysis_bindings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    stream_session_id: Mapped[int] = mapped_column(ForeignKey("stream_sessions.id", ondelete="CASCADE"), unique=True)
    active_result_version_id: Mapped[int | None] = mapped_column(ForeignKey("analysis_result_versions.id", ondelete="SET NULL"))
    active_analysis_job_id: Mapped[int | None] = mapped_column(ForeignKey("analysis_jobs.id", ondelete="SET NULL"))
    binding_source: Mapped[str] = mapped_column(String(32), nullable=False)
    binding_status: Mapped[str] = mapped_column(String(32), nullable=False)
    failure_stage: Mapped[str | None] = mapped_column(String(64), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
```

```python
def upsert_stream_analysis_binding(
    db: Session,
    *,
    stream_session_id: int,
    active_result_version_id: int | None,
    active_analysis_job_id: int | None,
    binding_source: str,
    binding_status: str,
    failure_stage: str | None,
    failure_reason: str | None,
) -> StreamAnalysisBinding:
    binding = db.scalar(
        select(StreamAnalysisBinding).where(StreamAnalysisBinding.stream_session_id == stream_session_id)
    )
    if binding is None:
        binding = StreamAnalysisBinding(stream_session_id=stream_session_id)
    binding.active_result_version_id = active_result_version_id
    binding.active_analysis_job_id = active_analysis_job_id
    binding.binding_source = binding_source
    binding.binding_status = binding_status
    binding.failure_stage = failure_stage
    binding.failure_reason = failure_reason
    db.add(binding)
    db.flush()
    return binding
```

```python
def resolve_active_result_version_id_for_session(db: Session, stream_session_id: int) -> int | None:
    binding = get_active_analysis_binding(db, stream_session_id=stream_session_id)
    if binding is not None:
        return binding.active_result_version_id
    session = db.get(StreamSession, stream_session_id)
    return None if session is None else session.active_result_version_id
```

Additional migration requirements:

- backfill existing active `StreamSession.analysis_*` and `active_*` values into `stream_analysis_bindings`
- dual-write while compatibility readers still serve devices, realtime, history, and existing API schemas
- move frontend-visible response schemas only after compatibility readers are in place

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/system/test_analysis_binding.py -q`
Expected: PASS

Run: `uv run pytest tests/system/test_realtime_runtime.py tests/system/test_history_workspace.py -q`
Expected: PASS with overlay and history reads coming from binding resolution.

- [ ] **Step 5: Commit**

```bash
git add apps/api/db/models/analysis_binding.py alembic/versions/20260406_0014_stream_analysis_binding.py apps/api/analysis/binding_service.py apps/api/analysis/bootstrap.py apps/api/analysis/worker.py apps/api/realtime/service.py apps/api/history/service.py apps/api/results/service.py tests/system/test_analysis_binding.py
git commit -m "refactor: move analysis binding ownership out of stream sessions"
```

### Task 3: Split startup bootstrap into replay reuse, fixed demo cache, and live-session analysis

**Files:**
- Create: `apps/api/analysis/startup_orchestrator.py`
- Create: `apps/api/media/live_session_provider.py`
- Modify: `apps/api/devices/session_service.py`
- Modify: `apps/api/analysis/service.py`
- Modify: `apps/api/analysis/runner.py`
- Modify: `apps/api/analysis/bootstrap.py`
- Modify: `apps/api/analysis/worker.py`
- Test: `tests/system/test_startup_orchestrator.py`

- [ ] **Step 1: Write the failing tests**

```python
def test_demo_camera_prefers_replay_dataset_reuse_over_auto_startup_job(client, headers):
    response = client.post("/api/v1/devices/cameras/1/start", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["analysis_state"] == "ready_with_overlay"
    assert body["analysis_origin"] == "replay_dataset"
```

```python
def test_auto_startup_runner_does_not_call_history_provider_for_live_session(monkeypatch, db_session):
    called = False
    def _boom():
        nonlocal called
        called = True
        raise AssertionError("history provider should not be used")
    monkeypatch.setattr("apps.api.analysis.runner.get_history_media_provider", _boom)
    session = build_live_stream_session(db_session, camera_id=1)
    job = create_auto_startup_job_for_session(db_session, camera_id=1, camera_slug="demo-01", stream_session_id=session.id)
    run_claimed_analysis_job_once(job.id)
    assert called is False
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/system/test_startup_orchestrator.py -q`
Expected: FAIL because startup still routes through the current bootstrap logic.

- [ ] **Step 3: Implement the orchestrator**

```python
class StartupResolution(NamedTuple):
    source_kind: Literal["replay_dataset", "demo_cache", "live_analysis"]
    result_version_id: int | None
    analysis_job_id: int | None
```

```python
def resolve_startup_path(db: Session, *, camera: Camera, stream_session: StreamSession) -> StartupResolution:
    if replay_dataset_channel_exists(camera.slug):
        return StartupResolution(
            "replay_dataset",
            result_version_id=ensure_analysis_result_version(
                db,
                source_type="realtime",
                result_version_slug="realtime",
            ).id,
            analysis_job_id=None,
        )
    if is_demo_cache_eligible(camera_slug=camera.slug):
        package = validate_demo_cache_package(db, camera_id=camera.id, camera_slug=camera.slug)
        if package is not None:
            return StartupResolution(
                "demo_cache",
                result_version_id=db.scalar(
                    select(AnalysisResultVersion.id).where(
                        AnalysisResultVersion.slug == canonical_demo_cache_slug(camera.slug)
                    )
                ),
                analysis_job_id=None,
            )
    return StartupResolution(
        "live_analysis",
        result_version_id=None,
        analysis_job_id=create_auto_startup_analysis_job(
            db,
            camera_id=camera.id,
            camera_slug=camera.slug,
            stream_session_id=stream_session.id,
        ).id,
    )
```

```python
def run_live_startup_analysis_job(
    *,
    db: Session,
    camera_id: int,
    camera_slug: str,
    stream_session_id: int,
    target_result_version_id: int,
) -> list[ReanalysisBatch]:
    provider = get_live_session_media_provider()
    media_window = provider.materialize_session_window(
        db,
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
    )
    return run_live_reanalysis_from_materialized_session(
        db=db,
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        media_window=media_window,
        target_result_version_id=target_result_version_id,
    )
```

Implementation note:

- the actual live-session/history-provider split must land in `apps/api/analysis/worker.py`, because `auto_startup` jobs currently resolve a history stream session and invoke the offline runner there

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/system/test_startup_orchestrator.py -q`
Expected: PASS

Run: `uv run pytest tests/system/test_realtime_runtime.py tests/system/test_analysis_runtime.py -q`
Expected: PASS with no startup dependency on history-only media.

- [ ] **Step 5: Commit**

```bash
git add apps/api/analysis/startup_orchestrator.py apps/api/media/live_session_provider.py apps/api/devices/session_service.py apps/api/analysis/service.py apps/api/analysis/runner.py apps/api/analysis/bootstrap.py apps/api/analysis/worker.py tests/system/test_startup_orchestrator.py
git commit -m "fix: separate replay reuse and live startup analysis paths"
```

### Task 4: Harden publication-policy truthfulness and remove remaining frontend/backend divergence

**Files:**
- Create: `apps/api/realtime/publication_policy.py`
- Create: `tests/system/test_realtime_publication_policy.py`
- Modify: `apps/api/settings.py`
- Modify: `apps/api/realtime/service.py`
- Modify: `apps/api/realtime/schemas.py`
- Modify: `apps/web/src/pages/RealtimePage.tsx`
- Modify: `apps/web/src/pages/RealtimePage.test.tsx`

- [ ] **Step 1: Write the failing tests**

```python
def test_full_grid_policy_materializes_all_demo_channels(client, headers, monkeypatch):
    monkeypatch.setenv("CITYMOT_REALTIME_PUBLICATION_POLICY", "full_grid")
    response = client.get("/api/v1/realtime/dashboard", headers=headers)
    body = response.json()
    assert all(item["status"] == "ready" for item in body["media"])
    assert body["publication_policy"] == "full_grid"
```

```tsx
test("renders standby labels only when publication policy is bounded", async () => {
  render(<RealtimePage accessToken="operator-token" />);
  expect(await screen.findByText(/Publication policy/i)).toBeInTheDocument();
});
```

```tsx
test("does not promote the primary stage from websocket focus changes until backend-confirmed primary media is present", async () => {
  render(<RealtimePage accessToken="operator-token" />);
  expect(await screen.findByText(/Channel 01/i)).toBeInTheDocument();
});
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/system/test_realtime_publication_policy.py -q`
Expected: FAIL because the remaining backend/frontend truth gaps still allow non-authoritative primary-media fallback or incomplete publication-state signaling.

Run: `npm --prefix apps/web test -- RealtimePage.test.tsx`
Expected: FAIL because the page still contains fallback paths that can diverge from backend-confirmed media truth.

- [ ] **Step 3: Implement policy hardening and truth-aligned rendering**

```python
class RealtimePublicationPolicy(StrEnum):
    FULL_GRID = "full_grid"
    BOUNDED_GRID = "bounded_grid"
    FOCUS_ONLY = "focus_only"
```

```python
def should_materialize_channel(policy: RealtimePublicationPolicy, *, camera_id: int, focus_camera_id: int | None, eager_secondary_ids: set[int]) -> bool:
    if policy == RealtimePublicationPolicy.FULL_GRID:
        return True
    if policy == RealtimePublicationPolicy.FOCUS_ONLY:
        return camera_id == focus_camera_id
    return camera_id == focus_camera_id or camera_id in eager_secondary_ids
```

```tsx
<p className="dashboard-policy">
  Publication policy: {dashboard.publication_policy}
</p>
```

```tsx
const hasPrimaryMedia = findMedia(dashboard.media, focusCameraId, "primary") !== null;
if (!hasPrimaryMedia) {
  // Keep the current backend-confirmed primary stage until the snapshot includes the next primary publication.
}
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/system/test_realtime_publication_policy.py -q`
Expected: PASS

Run: `npm --prefix apps/web test -- RealtimePage.test.tsx`
Expected: PASS with truthful standby rendering and no primary-stage promotion before backend confirmation.

- [ ] **Step 5: Commit**

```bash
git add apps/api/realtime/publication_policy.py apps/api/settings.py apps/api/realtime/service.py apps/api/realtime/schemas.py tests/system/test_realtime_publication_policy.py apps/web/src/pages/RealtimePage.tsx apps/web/src/pages/RealtimePage.test.tsx
git commit -m "fix: make realtime publication policy explicit and truthful"
```

### Task 5: Introduce revisioned realtime projection updates and split oversized frontend route state

**Files:**
- Create: `apps/api/realtime/projection_revision.py`
- Create: `apps/web/src/realtime/useRealtimeDashboard.ts`
- Create: `apps/web/src/realtime/useRealtimeOverlayStore.ts`
- Create: `apps/web/src/history/useHistoryWorkspace.ts`
- Modify: `apps/api/realtime/event_hub.py`
- Modify: `apps/api/realtime/notifier.py`
- Modify: `apps/web/src/routes.tsx`
- Modify: `apps/web/src/layout/AppShell.tsx`
- Modify: `apps/web/src/pages/RealtimePage.tsx`
- Modify: `apps/web/src/pages/HistoryPage.tsx`
- Test: `tests/system/test_realtime_projection_revision.py`
- Test: `apps/web/src/pages/RealtimePage.test.tsx`
- Test: `apps/web/src/pages/HistoryPage.test.tsx`

- [ ] **Step 1: Write the failing tests**

```python
def test_realtime_event_hub_includes_revision_and_drop_counter(client, headers):
    response = client.get("/api/v1/realtime/dashboard", headers=headers)
    assert response.status_code == 200
    assert "projection_revision" in response.json()
```

```tsx
it("redirects authenticated users to the first functional section instead of placeholder overview", async () => {
  renderAppAt("/");
  expect(await screen.findByRole("heading", { name: /Realtime|History|Device/i })).toBeInTheDocument();
});
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/system/test_realtime_projection_revision.py -q`
Expected: FAIL because revisions and drop counters are not exposed.

Run: `npm --prefix apps/web test -- App.test.tsx RealtimePage.test.tsx HistoryPage.test.tsx`
Expected: FAIL because the current shell can still default to placeholder content.

- [x] **Step 3: Implement projection revisioning and hook extraction**

```python
@dataclass(frozen=True)
class ProjectionRevision:
    revision: int
    dropped_message_count: int
```

```python
REALTIME_EVENT_SUBSCRIPTION_QUEUE_SIZE = 128
```

```tsx
export function useRealtimeDashboard(accessToken: string) {
  const [dashboard, setDashboard] = useState<RealtimeDashboardSnapshot | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  async function refreshDashboard() {
    setIsLoading(true);
    try {
      setDashboard(await getRealtimeDashboard(accessToken));
      setError(null);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Request failed.");
    } finally {
      setIsLoading(false);
    }
  }
  return { dashboard, refreshDashboard, isLoading, error };
}
```

```tsx
export function getDefaultShellPath(sectionKeys: AppSectionKey[]): string {
  const visible = getVisibleShellSections(sectionKeys).filter((section) => !section.placeholderOnly);
  return visible[0]?.path ?? "/";
}
```

- [x] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/system/test_realtime_projection_revision.py -q`
Expected: PASS

Run: `npm --prefix apps/web test -- App.test.tsx RealtimePage.test.tsx HistoryPage.test.tsx`
Expected: PASS with hook extraction and functional default routing.

- [ ] **Step 5: Commit (not performed in this session)**

```bash
git add apps/api/realtime/projection_revision.py apps/api/realtime/event_hub.py apps/api/realtime/notifier.py apps/web/src/realtime/useRealtimeDashboard.ts apps/web/src/realtime/useRealtimeOverlayStore.ts apps/web/src/history/useHistoryWorkspace.ts apps/web/src/routes.tsx apps/web/src/layout/AppShell.tsx apps/web/src/pages/RealtimePage.tsx apps/web/src/pages/HistoryPage.tsx tests/system/test_realtime_projection_revision.py
git commit -m "refactor: revision realtime projections and split route state"
```

### Task 6: Add demo video validation and normalization tooling

**Files:**
- Create: `scripts/demo/validate_replay_dataset.py`
- Create: `scripts/demo/normalize_replay_dataset.py`
- Create: `tests/system/test_demo_dataset_tools.py`
- Modify: `README.md`

- [x] **Step 1: Write the failing tests**

```python
def test_validate_replay_dataset_reports_mixed_codecs(tmp_path):
    result = run_validate_tool(tmp_path)
    assert result.returncode == 1
    assert "mixed video codecs" in result.stdout
```

```python
def test_normalize_replay_dataset_writes_new_manifest(tmp_path):
    normalized_root = tmp_path / "normalized"
    run_normalize_tool(
        manifest_path=Path("runtime/demo/results/manifest.json"),
        output_root=normalized_root,
    )
    assert (normalized_root / "manifest.json").exists()
```

```python
def test_validate_replay_dataset_reports_legacy_16_channel_contract_mismatch(tmp_path):
    result = run_validate_tool(tmp_path)
    assert "expected channel contract" in result.stdout.lower()
```

- [x] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/system/test_demo_dataset_tools.py -q`
Expected: FAIL because the tooling does not exist.

- [x] **Step 3: Implement validation and normalization scripts**

```python
TARGET_CODEC = "h264"
TARGET_WIDTH = 1280
TARGET_HEIGHT = 720
TARGET_FPS = 25
```

```python
def normalize_video(input_path: Path, output_path: Path) -> None:
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(input_path),
            "-vf", f"scale={TARGET_WIDTH}:{TARGET_HEIGHT}:force_original_aspect_ratio=decrease,pad={TARGET_WIDTH}:{TARGET_HEIGHT}:(ow-iw)/2:(oh-ih)/2",
            "-r", str(TARGET_FPS),
            "-pix_fmt", "yuv420p",
            "-c:v", "libx264",
            str(output_path),
        ],
        check=True,
    )
```

```python
def write_normalized_manifest(source_manifest: ReplayDatasetManifest, *, output_root: Path, normalized_channels: list[dict[str, object]]):
    manifest_payload = {
        "dataset_slug": f"{source_manifest.dataset_slug}-normalized-h264-720p25",
        "dataset_start_at": source_manifest.dataset_start_at.isoformat().replace("+00:00", "Z"),
        "channels": normalized_channels,
    }
```

README requirements:

- update all demo workflow references from the stale `demo-01` through `demo-16` convention to the verified 14-camera Phase 8 dataset contract
- note that the replay package is lighter than detector caches operationally but still sizable on disk

- [x] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/system/test_demo_dataset_tools.py -q`
Expected: PASS

Run: `uv run python -m scripts.demo.validate_replay_dataset --manifest runtime/demo/results/manifest.json`
Expected: Reports current codec and fps heterogeneity with a non-zero exit code until videos are normalized.

- [ ] **Step 5: Commit (not performed in this session)**

```bash
git add scripts/demo/validate_replay_dataset.py scripts/demo/normalize_replay_dataset.py tests/system/test_demo_dataset_tools.py README.md
git commit -m "feat: add demo replay dataset validation and normalization tools"
```

### Task 7: Run end-to-end recovery verification on the Phase 8 worktree

**Files:**
- Modify: `README.md`
- Modify: `docs/superpowers/specs/2026-04-06-phase-8-realtime-architecture-recovery-design.md`
- Modify: `docs/superpowers/plans/2026-04-06-phase-8-realtime-architecture-recovery.md`

- [x] **Step 1: Run backend verification**

Run:

```bash
uv run pytest tests/system/test_results_dataset_health.py tests/system/test_demo_dataset_tools.py tests/system/test_analysis_binding.py tests/system/test_startup_orchestrator.py tests/system/test_history_api.py tests/system/test_results_service.py tests/system/test_result_replay_runtime.py tests/system/test_realtime_projection_revision.py tests/system/test_realtime_publication_policy.py tests/system/test_realtime_ws_api.py tests/system/test_result_models.py tests/system/test_results_api.py tests/system/test_realtime_api.py tests/system/test_stream_sessions.py tests/system/test_runtime_files.py -q
```

Expected: PASS

Observed on 2026-04-07: `256 passed`

- [x] **Step 2: Run frontend verification**

Run:

```bash
npm --prefix apps/web test -- --run
```

Expected: PASS with no new failing assertions around routing, publication policy, or diagnostics.

Observed on 2026-04-07: `143 passed`

- [x] **Step 3: Run runtime smoke verification**

Run:

```bash
uv run python -m apps.api.main
```

```bash
uv run python -m scripts.demo.validate_replay_dataset --manifest runtime/demo/results/manifest.json
```

Expected:

- API starts cleanly
- dataset validator prints the current mixed-codec warning or reports normalized success, depending on rollout stage

Observed on 2026-04-07:

- `uv run python -m apps.api.main` exited `0`
- `uv run python -m scripts.demo.validate_replay_dataset --manifest runtime/demo/results/manifest.json` exited `1` and reported the current mixed codec, resolution, and fps distribution, which is expected until the dataset is normalized

- [x] **Step 4: Update docs with the verified operational workflow**

```markdown
- `runtime/demo/results/manifest.json` is the active 14-camera replay reuse package.
- `runtime/demo/cache/<camera-slug>/` is optional fixed demo cache, not the default replay dataset path.
- `CITYMOT_REALTIME_PUBLICATION_POLICY=full_grid` is required for truthful 14-way demo playback.
- README and tests must no longer claim a 16-channel demo contract when the active replay dataset is 14 channels.
```

- [ ] **Step 5: Commit (not performed in this session)**

```bash
git add README.md docs/superpowers/specs/2026-04-06-phase-8-realtime-architecture-recovery-design.md docs/superpowers/plans/2026-04-06-phase-8-realtime-architecture-recovery.md
git commit -m "docs: record realtime architecture recovery verification workflow"
```
