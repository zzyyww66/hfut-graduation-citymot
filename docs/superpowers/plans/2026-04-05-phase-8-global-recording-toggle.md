# Phase 8 Global Recording Toggle Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a single Phase 8 global recording toggle that defaults to off, so camera sessions can run without writing recording segments unless `CITYMOT_RECORDING_ENABLED=true` is explicitly set.

**Architecture:** Keep the toggle entirely in system settings and thread it through the existing session-start/runtime descriptor path. The runtime worker keeps the existing recorder object and status surface, but all recorder preparation, frame writes, and recorder-error propagation become explicit no-ops when recording is disabled, while analysis bootstrap and simulated-edge replay continue unchanged.

**Tech Stack:** FastAPI, SQLAlchemy, Pydantic Settings, pytest, existing Phase 4 recorder/runtime infrastructure

---

## Scope Contract

**Source spec:** `docs/superpowers/specs/2026-04-05-phase-8-global-recording-toggle-design.md`

**Target slice:** `Phase 8 Global Recording Toggle`

**Locked requirements:**

- The change is implemented in the Phase 8 worktree.
- The feature is a single global toggle, not a per-camera toggle.
- The toggle is configured only through system settings / `.env`.
- The default value is disabled.
- No new `/devices` UI control is added in this slice.
- No new request field is added to the start-session API in this slice.
- A new global setting controls whether recording is active.
- The setting defaults to `false`.
- When the setting is `false`, starting a camera session does not create or advance recording segments on disk or in the database.
- When the setting is `true`, the current recording behavior continues to work without functional regression.
- Realtime monitoring, result replay, and Phase 8 automatic analysis bootstrap still run when recording is disabled.
- When `CITYMOT_RECORDING_ENABLED=false`:
  - stream sessions still start normally
  - source adapters still load frames normally
  - simulated-edge result replay still publishes results normally
  - Phase 8 automatic analysis bootstrap still runs normally
  - no recording segment should be created for the session
  - no directory under `runtime/recordings/` should be materialized for the session
- The recording status surface should remain truthful:
  - recording is not active
  - no writer is running
  - no segment should appear merely because the session is healthy
- Recording disabled is an intentional runtime mode, not a degraded recording failure.
- The system must not:
  - mark the stream session failed just because recording is disabled
  - emit a fake recorder error
  - pretend a writer is active when it is not

**Locked non-goals:**

- a per-camera recording toggle
- a per-session recording toggle on the start endpoint
- a `/devices` UI switch or settings form
- new role or permission behavior for recording control
- changes to history requirements when recordings are absent
- any automatic cleanup or migration of previously recorded data

## File Structure

### Settings and documentation contract

- Modify: `apps/api/settings.py`
  Responsibility: define `recording_enabled` with a default of `False`.
- Modify: `.env.system.example`
  Responsibility: expose `CITYMOT_RECORDING_ENABLED=false` in the canonical env template.
- Modify: `README.md`
  Responsibility: document that recording is globally disabled by default and must be explicitly enabled for persisted segments.
- Modify: `tests/system/test_settings.py`
  Responsibility: freeze the new settings default and env override behavior.
- Modify: `tests/system/test_runtime_files.py`
  Responsibility: freeze the env-template and README contract.

### Runtime gating and regression coverage

- Modify: `apps/api/devices/session_service.py`
  Responsibility: pass `settings.recording_enabled` into both runtime descriptor creation paths.
- Modify: `apps/api/devices/runtime.py`
  Responsibility: gate recorder preparation, frame appends, finalization, and recorder-error propagation when recording is disabled while keeping session, replay, and analysis behavior intact.
- Modify: `tests/system/test_recording_runtime.py`
  Responsibility: add a default-disabled regression test and make the existing recording-focused runtime tests opt in explicitly.
- Modify: `tests/system/test_result_replay_runtime.py`
  Responsibility: make the replay runtime tests opt in explicitly when they rely on runtime-generated recording segments.

## Task 1: Lock the Settings and Documentation Contract

**Files:**
- Modify: `apps/api/settings.py`
- Modify: `.env.system.example`
- Modify: `README.md`
- Modify: `tests/system/test_settings.py`
- Modify: `tests/system/test_runtime_files.py`

- [ ] **Step 1: Write the failing settings and docs tests**

```python
# tests/system/test_settings.py
def clear_citymot_env(monkeypatch):
    monkeypatch.delenv("CITYMOT_RECORDINGS_ROOT", raising=False)
    monkeypatch.delenv("CITYMOT_RECORDING_ENABLED", raising=False)
    monkeypatch.delenv("CITYMOT_SIMULATED_EDGE_ROOT", raising=False)
    monkeypatch.delenv("CITYMOT_TIMEZONE", raising=False)
    monkeypatch.delenv("CITYMOT_STREAM_HEALTH_POLL_INTERVAL_SECONDS", raising=False)
    monkeypatch.delenv("CITYMOT_RECORDING_SEGMENT_DURATION_SECONDS", raising=False)
    monkeypatch.delenv("CITYMOT_RECORDING_RETENTION_DAYS", raising=False)
    monkeypatch.delenv("CITYMOT_RECORDING_HEALTH_STALE_SECONDS", raising=False)


def test_phase_four_recording_settings_defaults_ignore_env_file(monkeypatch, tmp_path):
    clear_citymot_env(monkeypatch)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("CITYMOT_RECORDING_ENABLED=true\n", encoding="utf-8")

    settings = Settings(_env_file=None)

    assert settings.recording_enabled is False
    assert settings.recording_segment_duration_seconds == 15
    assert settings.recording_retention_days == 7
    assert settings.recording_health_stale_seconds == 30


def test_settings_honor_recording_enabled_env_override(monkeypatch, tmp_path):
    clear_citymot_env(monkeypatch)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CITYMOT_RECORDING_ENABLED", "true")

    settings = Settings(_env_file=None)

    assert settings.recording_enabled is True
```

```python
# tests/system/test_runtime_files.py
def test_env_template_declares_exact_system_defaults() -> None:
    lines = set(Path(".env.system.example").read_text(encoding="utf-8").splitlines())

    assert {
        "CITYMOT_RECORDINGS_ROOT=runtime/recordings",
        "CITYMOT_RECORDING_ENABLED=false",
        "CITYMOT_RECORDING_SEGMENT_DURATION_SECONDS=15",
        "CITYMOT_RECORDING_RETENTION_DAYS=7",
        "CITYMOT_RECORDING_HEALTH_STALE_SECONDS=30",
    } <= lines


def test_readme_documents_phase_four_recording_workflow() -> None:
    readme = Path("README.md").read_text(encoding="utf-8")

    assert "## Phase 4 Recording Workflow" in readme
    assert (
        "Recording is globally disabled by default. Set `CITYMOT_RECORDING_ENABLED=true` "
        "in `.env` before starting sessions when you need persisted recording segments."
    ) in readme


def test_readme_documents_phase_six_realtime_dashboard_workflow() -> None:
    readme = Path("README.md").read_text(encoding="utf-8")

    assert (
        "When you need recording-backed control-tower media, enable "
        "`CITYMOT_RECORDING_ENABLED=true` before starting camera sessions."
    ) in readme
```

- [ ] **Step 2: Run the settings/docs tests to verify they fail**

Run:

```bash
uv run pytest tests/system/test_settings.py tests/system/test_runtime_files.py -v
```

Expected:

- FAIL because `Settings` does not yet expose `recording_enabled`
- FAIL because `.env.system.example` does not yet declare `CITYMOT_RECORDING_ENABLED=false`
- FAIL because `README.md` does not yet document the new default-off recording contract

- [ ] **Step 3: Write the minimal settings and docs implementation**

```python
# apps/api/settings.py
recordings_root: Path = Field(default_factory=lambda: Path("runtime/recordings"))
recording_enabled: bool = False
simulated_edge_root: Path = Field(default_factory=lambda: Path("runtime/demo/streams"))
```

```text
# .env.system.example
CITYMOT_RECORDINGS_ROOT=runtime/recordings
CITYMOT_RECORDING_ENABLED=false
CITYMOT_SIMULATED_EDGE_ROOT=runtime/demo/streams
```

```markdown
# README.md
## Phase 4 Recording Workflow

Recording health and recent segments now surface inside `/devices`.
Use the inline time-range query to inspect indexed segments and explicit gaps.
Recording is globally disabled by default. Set `CITYMOT_RECORDING_ENABLED=true` in `.env`
before starting sessions when you need persisted recording segments.

## Phase 6 Realtime Dashboard Workflow

When you need recording-backed control-tower media, enable
`CITYMOT_RECORDING_ENABLED=true` before starting camera sessions.
```

```python
# tests/system/test_settings.py
def clear_citymot_env(monkeypatch):
    monkeypatch.delenv("CITYMOT_RECORDING_ENABLED", raising=False)
    monkeypatch.delenv("CITYMOT_RECORDING_SEGMENT_DURATION_SECONDS", raising=False)
    monkeypatch.delenv("CITYMOT_RECORDING_RETENTION_DAYS", raising=False)
    monkeypatch.delenv("CITYMOT_RECORDING_HEALTH_STALE_SECONDS", raising=False)


def test_phase_four_recording_settings_defaults_ignore_env_file(monkeypatch, tmp_path):
    clear_citymot_env(monkeypatch)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("CITYMOT_RECORDING_ENABLED=true\n", encoding="utf-8")
    settings = Settings(_env_file=None)
    assert settings.recording_enabled is False


def test_settings_honor_recording_enabled_env_override(monkeypatch, tmp_path):
    clear_citymot_env(monkeypatch)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CITYMOT_RECORDING_ENABLED", "true")
    settings = Settings(_env_file=None)
    assert settings.recording_enabled is True
```

- [ ] **Step 4: Run the settings/docs tests to verify they pass**

Run:

```bash
uv run pytest tests/system/test_settings.py tests/system/test_runtime_files.py -v
```

Expected:

- PASS with `recording_enabled` defaulting to `False`
- PASS with the explicit env override returning `True`
- PASS with `.env.system.example` and `README.md` freezing the new contract

- [ ] **Step 5: Commit the settings/docs contract**

```bash
git add apps/api/settings.py .env.system.example README.md tests/system/test_settings.py tests/system/test_runtime_files.py
git commit -m "fix: add phase8 recording toggle contract"
```

## Task 2: Gate the Runtime Recorder While Keeping Session Startup Healthy

**Files:**
- Modify: `apps/api/devices/session_service.py`
- Modify: `apps/api/devices/runtime.py`
- Modify: `tests/system/test_recording_runtime.py`
- Modify: `tests/system/test_result_replay_runtime.py`

- [ ] **Step 1: Write the failing default-disabled runtime test and explicit test opt-ins**

```python
# tests/system/test_recording_runtime.py
@pytest.fixture(autouse=True)
def enable_recording_for_recording_runtime_regressions(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CITYMOT_RECORDING_ENABLED", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_file_session_does_not_write_segments_when_recording_disabled_by_default(
    configured_db: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del configured_db
    monkeypatch.delenv("CITYMOT_RECORDING_ENABLED", raising=False)
    monkeypatch.setenv("CITYMOT_RECORDINGS_ROOT", str(tmp_path / "recordings"))
    get_settings.cache_clear()

    class EndlessFrameLoader:
        def __init__(self, source: str) -> None:
            self.source = source

        def __iter__(self):
            while True:
                yield np.zeros((8, 8, 3), dtype=np.uint8)

    monkeypatch.setattr(device_adapters, "LazyDataLoader", EndlessFrameLoader)

    with SessionLocal() as session:
        edge_node = EdgeNode(slug="no-record-node", name="No Record Node", node_type="single_machine")
        camera = Camera(
            slug="no-record-cam-01",
            name="No Record Camera 01",
            edge_node=edge_node,
            source_type="file",
            source_uri=str(tmp_path / "no-record-cam-01.mp4"),
        )
        Path(camera.source_uri).write_bytes(b"video")
        session.add_all([edge_node, camera])
        session.commit()

        stream_session = start_stream_session(session, camera.id)
        wait_for_stream_session(
            stream_session.id,
            lambda current: current.status == "running" and current.health_state == "healthy",
        )
        time.sleep(0.2)
        snapshot = get_ingestion_runtime_manager().get_recording_snapshot(camera.id)
        stop_stream_session(session, camera.id)

        segments = session.scalars(
            select(RecordingSegment)
            .where(RecordingSegment.camera_id == camera.id)
            .order_by(RecordingSegment.segment_index)
        ).all()

        assert snapshot is not None
        assert snapshot.writer_active is False
        assert snapshot.active_segment_id is None
        assert snapshot.latest_finalized_at is None
        assert snapshot.last_recorder_error is None
        assert segments == []
        assert list((tmp_path / "recordings").rglob("metadata.json")) == []
```

```python
# tests/system/test_result_replay_runtime.py
@pytest.fixture(autouse=True)
def enable_recording_for_result_replay_runtime_regressions(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CITYMOT_RECORDING_ENABLED", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
```

- [ ] **Step 2: Run the new default-disabled runtime test to verify it fails**

Run:

```bash
uv run pytest tests/system/test_recording_runtime.py::test_file_session_does_not_write_segments_when_recording_disabled_by_default -v
```

Expected:

- FAIL because the current runtime still prepares the recorder and writes segments even when `CITYMOT_RECORDING_ENABLED` is unset

- [ ] **Step 3: Write the minimal runtime implementation**

```python
# apps/api/devices/session_service.py
runtime_manager.start_session(
    RuntimeSessionDescriptor(
        camera_id=camera_id,
        camera_slug=camera.slug,
        stream_session_id=stream_session.id,
        stream_session_started_at=stream_session.started_at,
        normalized_source=normalized_source,
        adapter=source_adapter,
        reconnect_backoff_seconds=stream_session.reconnect_backoff_seconds,
        health_poll_interval_seconds=settings.stream_health_poll_interval_seconds,
        recording_enabled=settings.recording_enabled,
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
```

```python
# apps/api/devices/runtime.py
@dataclass(frozen=True)
class RuntimeSessionDescriptor:
    camera_id: int
    camera_slug: str
    stream_session_id: int
    stream_session_started_at: datetime
    normalized_source: NormalizedSource
    adapter: SourceAdapter
    reconnect_backoff_seconds: int
    health_poll_interval_seconds: float
    recording_enabled: bool
    recordings_root: str
    recording_segment_duration_seconds: int
    recording_retention_days: int
    result_manifest_path: str
    result_replay_batch_size: int
    result_replay_tick_seconds: float
    edge_ingest_api_base_url: str
    edge_ingest_token: str
    database_url: str


def _set_recording_snapshot(self, *, last_recorder_error: str | None) -> None:
    effective_error = last_recorder_error if self.descriptor.recording_enabled else None
    self._recording_snapshot = RecordingRuntimeSnapshot(
        camera_id=self.descriptor.camera_id,
        writer_active=self._recorder.is_open(),
        active_segment_id=self._recorder.current_segment_id,
        last_recorder_error=effective_error,
        latest_finalized_at=self._recorder.latest_finalized_at,
    )


def start(self) -> None:
    if self.descriptor.recording_enabled and self._result_replayer is not None:
        self._recorder.prepare_for_capture(
            self._recording_timestamp_for(self.descriptor.stream_session_started_at)
        )
        self._set_recording_snapshot(last_recorder_error=None)
    self._thread.start()
    if self._result_thread is not None:
        self._result_thread.start()


def _prepare_recorder_if_enabled(self, started_at: datetime) -> None:
    if not self.descriptor.recording_enabled:
        self._set_recording_snapshot(last_recorder_error=None)
        return
    self._recorder.prepare_for_capture(self._recording_timestamp_for(started_at))
    self._set_recording_snapshot(last_recorder_error=None)


def _record_frame_if_enabled(self, frame: np.ndarray) -> str | None:
    if not self.descriptor.recording_enabled:
        self._set_recording_snapshot(last_recorder_error=None)
        return None

    try:
        captured_at = self._recording_timestamp_for(datetime.now(UTC))
        self._recorder.append_frame(frame, captured_at=captured_at)
        self._set_recording_snapshot(last_recorder_error=None)
        return None
    except OSError as error:
        finished_at = self._recording_timestamp_for(datetime.now(UTC))
        recorder_error = self._finalize_recorder(
            status="failed",
            integrity_flag="corrupt",
            last_error=str(error),
            finished_at=finished_at,
        )
        self._set_recording_snapshot(last_recorder_error=recorder_error)
        return recorder_error
    except Exception as error:  # pragma: no cover - defensive path
        LOGGER.exception(
            "Camera %s stream session %s recorder failed while processing a frame",
            self.descriptor.camera_id,
            self.descriptor.stream_session_id,
        )
        finished_at = self._recording_timestamp_for(datetime.now(UTC))
        recorder_error = self._finalize_open_segment_for_interruption(
            last_error=str(error),
            finished_at=finished_at,
        )
        self._set_recording_snapshot(last_recorder_error=recorder_error)
        return recorder_error


# apps/api/devices/runtime.py
# inside _run(), in the branch that just created active_stream:
self._prepare_recorder_if_enabled(datetime.now(UTC))
self._persist_probe(probe, status="running")
continue


# apps/api/devices/runtime.py
# inside _run(), immediately after reading one frame from active_stream:
recorder_error = self._record_frame_if_enabled(frame)
if recorder_error is not None:
    self._persist_runtime_state(
        status="degraded",
        health_state="degraded",
        last_error=recorder_error,
        last_heartbeat_at=datetime.now(UTC),
    )
    self._mark_initial_state_ready()
    if self._stop_event.wait(timeout=self._retry_delay_seconds()):
        break
    continue
```

Implementation notes that are part of the requirement:

- Do **not** change the `/devices` route signature or Pydantic response models.
- Do **not** turn “recording disabled” into a stream-session failure.
- Do **not** let source interruptions leak into `last_recorder_error` when recording is disabled; `last_recorder_error` must stay `None` unless the recorder was actually active.

- [ ] **Step 4: Run the focused runtime regressions to verify they pass**

Run:

```bash
uv run pytest \
  tests/system/test_recording_runtime.py::test_file_session_does_not_write_segments_when_recording_disabled_by_default \
  tests/system/test_recording_runtime.py::test_file_session_writes_segment_rows_and_metadata \
  tests/system/test_result_replay_runtime.py::test_simulated_edge_sessions_replay_through_authenticated_ingest_api_with_shared_clock \
  -v
```

Expected:

- PASS for the new default-disabled regression
- PASS for the existing explicit-enabled file-recording regression
- PASS for the simulated-edge replay regression that still relies on runtime-generated segments under explicit opt-in

- [ ] **Step 5: Commit the runtime gating change**

```bash
git add apps/api/devices/session_service.py apps/api/devices/runtime.py tests/system/test_recording_runtime.py tests/system/test_result_replay_runtime.py
git commit -m "fix: disable recording by default in phase8 runtime"
```

## Verification Checklist

- `Settings().recording_enabled` defaults to `False`.
- `.env.system.example` declares `CITYMOT_RECORDING_ENABLED=false`.
- `README.md` no longer implies that every started session records by default.
- Starting a session with recording disabled keeps the stream healthy, keeps analysis/replay alive, and creates no recording segments.
- Recording runtime tests and replay runtime tests opt in explicitly when they require persisted segments.
