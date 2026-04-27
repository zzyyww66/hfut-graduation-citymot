# AGENTS.md - CityMOT Graduation Project Guidelines

> These instructions apply to the whole repository. If a nested `AGENTS.md`
> is added later, it overrides this file for its subtree.

## 1. Project Context

This repository is a graduation project built from BoxMOT:

- `boxmot/` keeps the tracking library and the improved ByteTrack implementation.
- `apps/api/` is the CityMOT FastAPI backend.
- `apps/web/` is the CityMOT React/Vite frontend.
- `scripts/demo/` contains one-click demo startup and demo dataset utilities.
- `docs/` and `project_notes/` are part of the final project deliverables.

Do not treat this repository as a plain upstream BoxMOT clone. The GitHub-facing
entry point is `README.md`, and the original BoxMOT README is archived at
`docs/upstream-boxmot-readme.md`.

## 2. Environment

Use `uv` for Python commands from the repository root:

```bash
uv sync --all-extras --all-groups
uv run <command>
```

Run Python entry points as modules, not as loose scripts:

```bash
uv run python -m apps.api.bootstrap.seed_rbac
uv run python -m scripts.demo.seed_demo
uv run python -m scripts.demo.register_demo_recordings
uv run python -m boxmot.engine.cli --help
```

Frontend commands run through npm in `apps/web`:

```bash
npm --prefix apps/web install
npm --prefix apps/web run dev -- --host 0.0.0.0 --port 5173
npm --prefix apps/web test -- --run
```

The local demo expects PostgreSQL, ffmpeg/ffprobe, Node.js, npm, and the demo
dataset under `runtime/demo/results/`.

## 3. Demo Workflow

For a graduation presentation, prefer the one-click script:

```bash
./scripts/demo/start_demo.sh
```

It checks local config and demo data, migrates the database, seeds RBAC, starts
the backend, starts the 14 demo camera sessions, registers history playback
recordings for cameras 1/2/3, and starts the frontend.

Startup logs:

```text
/tmp/citymot-demo-startup.log
/tmp/citymot-backend.log
/tmp/citymot-frontend.log
```

If the script fails, inspect those logs before changing code.

## 4. Repository Hygiene

Commit source code, tests, migrations, config templates, and documentation.

Do not commit:

- `.env`
- `.venv/`
- `runtime/`
- `apps/web/node_modules/`
- `apps/web/dist/`
- `site/`
- large datasets
- generated runs or caches
- model weights such as `*.pt`, `*.onnx`, `*.engine`
- PostgreSQL dumps unless explicitly requested and reviewed

Use `.env.example` for shareable local defaults. Runtime data and database
state must be distributed separately from Git.

## 5. Backend Guidelines

Backend code lives under `apps/api/`.

- Use existing route/service/schema boundaries.
- Keep SQLAlchemy queries explicit and scoped.
- Use existing settings from `apps.api.settings`.
- Avoid hard-coded absolute local paths.
- Use the project logger style instead of `print` in library code.
- When behavior changes, update Alembic migrations, tests, and docs as needed.

Historical playback is sensitive to `recording_segments`, HLS materialization,
and `stream_session_id` filtering. If you touch history or results overlay
logic, run focused history tests.

## 6. Frontend Guidelines

Frontend code lives under `apps/web/`.

- Follow the existing React + TypeScript + CSS module structure.
- Keep API calls in feature API modules such as `historyApi.ts`, `eventsApi.ts`,
  `realtimeApi.ts`, or `deviceApi.ts`.
- Reuse UI primitives from `apps/web/src/ui/`.
- Preserve demo ergonomics: `/realtime`, `/history`, `/events`, and
  `/statistics` should stay easy to open during a live presentation.
- Avoid introducing new heavy UI dependencies unless they clearly reduce
  complexity.

When changing presentation-critical pages, check desktop layout manually or with
browser tooling.

## 7. Algorithm Guidelines

The improved ByteTrack implementation is in:

- `boxmot/trackers/bytetrack/bytetrack.py`
- `boxmot/trackers/bytetrack/spatial_prior.py`
- `boxmot/trackers/bytetrack/basetrack.py`
- `boxmot/configs/trackers/bytetrack.yaml`
- `boxmot/configs/trackers/bytetrack_dual_tuned.yaml`

Keep the original ByteTrack high-score / low-score association flow stable
unless the task explicitly concerns tracker behavior. Lifecycle additions such
as birth gating, recent-lost recovery, long-term recovery, exit-zone handling,
and spatial prior logic need focused tests.

## 8. Documentation Guidelines

Update docs when behavior, startup, project structure, or demo expectations
change.

Important docs:

- `README.md` - GitHub project entry point.
- `docs/quickstart.md` - shortest runnable path.
- `docs/citymot-demo-runbook.md` - full demo operation and troubleshooting.
- `docs/system-architecture.md` - system-level overview.
- `docs/algorithm/spl-bytetrack.md` - algorithm summary for graduation defense.
- `docs/github-release-checklist.md` - upload and artifact checklist.
- `project_notes/` - algorithm experiments and defense materials.

Do not bury presentation-critical instructions only in old phase plans under
`docs/superpowers/`.

## 9. Testing

Choose tests based on the change.

General checks:

```bash
git diff --check
uv run mkdocs build --strict
```

History playback checks:

```bash
uv run pytest tests/system/test_history_api.py -k "filters_overlay_to_recording_stream_session or resolves_existing_assets_without_rematerializing"
```

ByteTrack focused checks:

```bash
uv run pytest tests/unit/test_trackers.py -k "zombie_reid_global_assignment_prefers_appearance or zombie_reid_gate_blocks_wrong_appearance_rescue"
```

Frontend checks:

```bash
npm --prefix apps/web test -- --run
```

One-click script syntax check:

```bash
bash -n scripts/demo/start_demo.sh
uv run python -m py_compile scripts/demo/register_demo_recordings.py
```

Do not fake test results. If a test cannot run because a GPU, database, model
weight, or demo dataset is unavailable, state the exact command and reason.

## 10. Commit Style

Use concise conventional commit prefixes:

- `feat:` for features
- `fix:` for bug fixes
- `docs:` for documentation-only changes
- `refactor:` for internal restructuring
- `test:` for tests
- `ci:` for CI/tooling
- `perf:` for performance changes

Keep commits focused. Avoid mixing unrelated algorithm, backend, frontend, and
documentation changes unless the task is explicitly a repository-wide cleanup.
