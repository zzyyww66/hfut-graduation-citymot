from pathlib import Path

import yaml


def test_runtime_manifest_declares_expected_service_contract() -> None:
    compose_data = yaml.safe_load(Path("compose.system.yml").read_text(encoding="utf-8"))
    services = compose_data["services"]

    assert {"postgres", "redis"} <= set(services)
    assert compose_data["volumes"] == {
        "citymot-postgres": None,
        "citymot-redis": None,
    }

    postgres = services["postgres"]
    assert postgres["image"] == "postgres:16"
    assert postgres["environment"] == {
        "POSTGRES_DB": "citymot",
        "POSTGRES_USER": "citymot",
        "POSTGRES_PASSWORD": "citymot",
    }
    assert postgres["ports"] == ["5432:5432"]
    assert postgres["volumes"] == ["citymot-postgres:/var/lib/postgresql/data"]
    assert postgres["healthcheck"]["test"] == ["CMD-SHELL", "pg_isready -U citymot -d citymot"]

    redis = services["redis"]
    assert redis["image"] == "redis:7"
    assert redis["ports"] == ["6379:6379"]
    assert redis["volumes"] == ["citymot-redis:/data"]
    assert redis["healthcheck"]["test"] == ["CMD", "redis-cli", "ping"]


def test_env_template_declares_exact_system_defaults() -> None:
    lines = set(Path(".env.system.example").read_text(encoding="utf-8").splitlines())

    assert {
        "CITYMOT_APP_NAME=City MOT Platform",
        "CITYMOT_API_PREFIX=/api/v1",
        "CITYMOT_DATABASE_URL=postgresql+psycopg://citymot:citymot@localhost:5432/citymot",
        "CITYMOT_REDIS_URL=redis://localhost:6379/0",
        "CITYMOT_RECORDINGS_ROOT=runtime/recordings",
        "CITYMOT_RECORDING_SEGMENT_DURATION_SECONDS=15",
        "CITYMOT_RECORDING_RETENTION_DAYS=7",
        "CITYMOT_RECORDING_HEALTH_STALE_SECONDS=30",
        "CITYMOT_SIMULATED_EDGE_ROOT=runtime/demo/streams",
        "CITYMOT_RESULTS_ROOT=runtime/demo/results",
        "CITYMOT_RESULT_MANIFEST_PATH=runtime/demo/results/manifest.json",
        "CITYMOT_RESULT_REPLAY_BATCH_SIZE=12",
        "CITYMOT_RESULT_REPLAY_TICK_SECONDS=0.25",
        "CITYMOT_EDGE_INGEST_API_BASE_URL=http://127.0.0.1:8000/api/v1",
        "CITYMOT_EDGE_INGEST_TOKEN=dev-phase5-edge-token",
        "CITYMOT_REALTIME_HLS_ROOT=runtime/hls",
        "CITYMOT_REALTIME_WS_TICKET_TTL_SECONDS=30",
        "CITYMOT_REALTIME_MEDIA_TICKET_TTL_SECONDS=120",
        "CITYMOT_REALTIME_EVENT_LIMIT=25",
        "CITYMOT_REALTIME_HLS_SEGMENT_SECONDS=2",
        "CITYMOT_REALTIME_HLS_PLAYLIST_LENGTH=6",
        "CITYMOT_REALTIME_HLS_TILE_WIDTH=480",
        "CITYMOT_REALTIME_HLS_TILE_HEIGHT=270",
        "CITYMOT_REALTIME_HLS_PRIMARY_WIDTH=1280",
        "CITYMOT_REALTIME_HLS_PRIMARY_HEIGHT=720",
        "CITYMOT_UI_ORIGIN=http://localhost:5173",
        "CITYMOT_TIMEZONE=UTC",
    } <= lines


def test_start_system_script_uses_preflight_wait_and_env_driven_flow() -> None:
    script = Path("scripts/dev/start_system.sh").read_text(encoding="utf-8")

    assert 'command -v docker >/dev/null 2>&1' in script
    assert 'docker compose -f compose.system.yml up -d --wait postgres redis' in script
    assert 'mkdir -p runtime/recordings' in script
    assert 'mkdir -p runtime/demo/results' in script
    assert 'mkdir -p runtime/hls' in script
    assert 'echo "  cp .env.system.example .env"' in script
    assert 'echo "  uv sync --all-extras --all-groups"' in script
    assert 'echo "  uv run alembic upgrade head"' in script
    assert 'CITYMOT_DATABASE_URL=' not in script


def test_readme_documents_same_canonical_bootstrap_steps() -> None:
    readme = Path("README.md").read_text(encoding="utf-8")

    assert "## System Apps" in readme
    assert "cp .env.system.example .env" in readme
    assert "./scripts/dev/start_system.sh" in readme
    assert "uv sync --all-extras --all-groups" in readme
    assert "uv run alembic upgrade head" in readme
    assert "uv run uvicorn apps.api.main:app --reload --host 0.0.0.0 --port 8000" in readme
    assert "npm --prefix apps/web install" in readme
    assert "npm --prefix apps/web run dev -- --host 0.0.0.0 --port 5173" in readme
    assert "curl http://localhost:8000/api/v1/healthz" in readme


def test_readme_freezes_phase_one_tracking_and_demo_conventions() -> None:
    readme = Path("README.md").read_text(encoding="utf-8")

    assert "## Phase 1 Frozen Defaults" in readme
    assert (
        "- Tracking baseline: `yolov8m_pretrain_crowdhuman` detector + "
        "`osnet_x0_25_msmt17` ReID + `bytetrack` with "
        "`boxmot/configs/trackers/bytetrack_dual_tuned.yaml`."
    ) in readme
    assert (
        "- Demo stream convention: 14 simulated-edge replay channels named "
        "`demo-01` through `demo-14`, mapped to user-provided video streams."
    ) in readme
    assert (
        "- Demo video roots stay runtime-configured; Phase 1 does not hard-code "
        "local video dataset paths into platform boot code."
    ) in readme


def test_readme_documents_phase_four_recording_workflow() -> None:
    readme = Path("README.md").read_text(encoding="utf-8")

    assert "## Phase 4 Recording Workflow" in readme
    assert "Recording health and recent segments now surface inside `/devices`." in readme
    assert "Use the inline time-range query to inspect indexed segments and explicit gaps." in readme
    assert "RTSP remains contract-only for persisted recording segments in Phase 4." in readme


def test_readme_documents_phase_five_result_replay_workflow() -> None:
    readme = Path("README.md").read_text(encoding="utf-8")

    assert "## Phase 5 Structured Result Replay Workflow" in readme
    assert (
        "Keep the manifest camera slugs aligned with the platform cameras, for example "
        "`demo-01` through `demo-14`."
    ) in readme
    assert "CITYMOT_RESULT_MANIFEST_PATH=runtime/demo/results/manifest.json" in readme
    assert "CITYMOT_EDGE_INGEST_TOKEN=dev-phase5-edge-token" in readme
    assert (
        "Open `/realtime` to verify replay dataset status, last successful ingest time, "
        "duplicate deliveries, latest channel error, and recent overlay output."
    ) in readme
    assert (
        'curl -H "Authorization: Bearer <access-token>" '
        '"http://localhost:8000/api/v1/results/statuses?camera_ids=1"'
    ) in readme


def test_readme_documents_phase_six_realtime_dashboard_workflow() -> None:
    readme = Path("README.md").read_text(encoding="utf-8")

    assert "## Phase 6 Realtime Dashboard Workflow" in readme
    assert "CITYMOT_REALTIME_HLS_ROOT=runtime/hls" in readme
    assert "CITYMOT_REALTIME_WS_TICKET_TTL_SECONDS=30" in readme
    assert "CITYMOT_REALTIME_MEDIA_TICKET_TTL_SECONDS=120" in readme
    assert "CITYMOT_REALTIME_EVENT_LIMIT=25" in readme
    assert "CITYMOT_REALTIME_HLS_SEGMENT_SECONDS=2" in readme
    assert "CITYMOT_REALTIME_HLS_PLAYLIST_LENGTH=6" in readme
    assert "CITYMOT_REALTIME_HLS_TILE_WIDTH=480" in readme
    assert "CITYMOT_REALTIME_HLS_TILE_HEIGHT=270" in readme
    assert "CITYMOT_REALTIME_HLS_PRIMARY_WIDTH=1280" in readme
    assert "CITYMOT_REALTIME_HLS_PRIMARY_HEIGHT=720" in readme
    assert "The API materializes ticket-scoped HLS playlists and transport stream assets under `runtime/hls`." in readme
    assert "Open `/realtime` to monitor the control-tower rail, the primary focus stream, and the unified incident stack." in readme
    assert "Use the focus controls to switch between auto-follow, manual lock, and return modes while incidents are active." in readme
    assert "Treat the snapshot-hold banner as a degraded realtime transport signal: the dashboard is showing the last synchronized state while the websocket reconnects." in readme


def test_readme_mentions_auto_realtime_bootstrap_and_history_defaulting() -> None:
    readme = Path("README.md").read_text(encoding="utf-8")
    phase_eight_section = readme.split("## Phase 8 Automatic Realtime Analysis Bootstrap\n\n", 1)[
        1
    ].split("\n## ", 1)[0]
    expected_lines = [
        "Starting a camera session from `/devices` automatically bootstraps analysis.",
        "- The active Phase 8 demo path is replay-dataset reuse from "
        "`runtime/demo/results/manifest.json` plus per-camera JSONL and MP4 files.",
        "- If a camera slug is present in that replay dataset and its JSONL validates, "
        "startup binds the session to replay reuse first and the UI reports "
        "`replay_dataset` as the active monitoring source.",
        "- `runtime/demo/cache/<camera-slug>/` is optional fixed demo cache, not the "
        "default replay dataset path.",
        "- Fixed demo-cache reuse is controlled by `CITYMOT_DEMO_CACHE_ENABLED` and "
        "`CITYMOT_DEMO_CACHE_CAMERA_IDS`, and only runs after replay-dataset reuse is "
        "unavailable.",
        "- When enabled, fixed demo-cache reuse only succeeds when the canonical "
        "`<camera-slug>-demo-cache` result still has database frame coverage and the "
        "matching disk package validates successfully.",
        "- If that disk package is missing or invalid, startup treats fixed demo cache as "
        "a miss and the UI does not claim fixed-cache readiness.",
        "- If neither replay reuse nor fixed demo cache is available, the backend creates "
        "an automatic `auto_startup` live analysis job and the UI stays in an analyzing "
        "state until overlay coverage arrives.",
        "- The first successful `auto_startup` run for an eligible demo camera can still "
        "materialize `runtime/demo/cache/<camera-slug>/` and canonically promote the "
        "result version to `<camera-slug>-demo-cache`.",
        "- If an `auto_startup` job for the same camera and active session is already "
        "queued or processing, the platform reuses that job instead of creating a duplicate.",
        "- If the bootstrap path itself fails, `/devices` and `/realtime` truthfully show "
        "degraded analysis state while the session remains available for video-only "
        "monitoring.",
        "- `/history` remains version-aware, but history defaults to the active monitoring "
        "result version while preserving manual alternate selection.",
    ]

    last_index = -1
    for line in expected_lines:
        current_index = phase_eight_section.index(line)
        assert current_index > last_index
        last_index = current_index


def test_readme_mentions_demo_cache_materialization_for_fixed_demo_cameras() -> None:
    readme = Path("README.md").read_text(encoding="utf-8")
    phase_eight_section = readme.split("## Phase 8 Automatic Realtime Analysis Bootstrap\n\n", 1)[
        1
    ].split("\n## ", 1)[0]

    expected_lines = [
        "- Fixed demo-cache reuse is controlled by `CITYMOT_DEMO_CACHE_ENABLED` and "
        "`CITYMOT_DEMO_CACHE_CAMERA_IDS`, and only runs after replay-dataset reuse is "
        "unavailable.",
        "- When enabled, fixed demo-cache reuse only succeeds when the canonical "
        "`<camera-slug>-demo-cache` result still has database frame coverage and the "
        "matching disk package validates successfully.",
        "- If that disk package is missing or invalid, startup treats fixed demo cache as "
        "a miss and the UI does not claim fixed-cache readiness.",
        "- If neither replay reuse nor fixed demo cache is available, the backend creates "
        "an automatic `auto_startup` live analysis job and the UI stays in an analyzing "
        "state until overlay coverage arrives.",
        "- The first successful `auto_startup` run for an eligible demo camera can still "
        "materialize `runtime/demo/cache/<camera-slug>/` and canonically promote the "
        "result version to `<camera-slug>-demo-cache`.",
    ]

    last_index = -1
    for line in expected_lines:
        current_index = phase_eight_section.index(line)
        assert current_index > last_index
        last_index = current_index


def test_spec_freezes_phase_one_tracking_baseline_to_dual_tuned() -> None:
    spec = Path("docs/superpowers/specs/2026-03-27-city-mot-system-design.md").read_text(
        encoding="utf-8"
    )

    assert (
        "- The frozen system tracking baseline is `yolov8m_pretrain_crowdhuman` + "
        "`osnet_x0_25_msmt17` + `bytetrack` with "
        "`boxmot/configs/trackers/bytetrack_dual_tuned.yaml`."
    ) in spec
