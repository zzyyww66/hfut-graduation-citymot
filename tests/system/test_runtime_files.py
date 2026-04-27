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


def test_env_template_declares_demo_defaults() -> None:
    lines = set(Path(".env.system.example").read_text(encoding="utf-8").splitlines())

    assert {
        "CITYMOT_APP_NAME=CityMOT Graduation Demo",
        "CITYMOT_API_PREFIX=/api/v1",
        "CITYMOT_DATABASE_URL=postgresql+psycopg://citymot:citymot@127.0.0.1:5432/citymot",
        "CITYMOT_RECORDINGS_ROOT=runtime/recordings",
        "CITYMOT_SIMULATED_EDGE_ROOT=runtime/demo/streams",
        "CITYMOT_RESULTS_ROOT=runtime/demo/results",
        "CITYMOT_RESULT_MANIFEST_PATH=runtime/demo/results/manifest.json",
        "CITYMOT_EDGE_INGEST_API_BASE_URL=http://127.0.0.1:8000/api/v1",
        "CITYMOT_EDGE_INGEST_TOKEN=dev-phase5-edge-token",
        "CITYMOT_REALTIME_HLS_ROOT=runtime/hls",
        "CITYMOT_REALTIME_PUBLICATION_POLICY=full_grid",
        "CITYMOT_RECORDING_ENABLED=false",
        "CITYMOT_HLS_PREHEAT_ENABLED=true",
        "CITYMOT_BOOTSTRAP_ADMIN_EMAIL=admin@citymot.io",
        "CITYMOT_BOOTSTRAP_ADMIN_PASSWORD=change-me-now",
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


def test_readme_documents_current_citymot_entrypoints() -> None:
    readme = Path("README.md").read_text(encoding="utf-8")

    assert "# CityMOT: 基于改进 ByteTrack 的城市多目标跟踪监控系统" in readme
    assert "./scripts/demo/start_demo.sh" in readme
    assert "uv run python -m scripts.demo.seed_demo" in readme
    assert "uv run python -m scripts.demo.register_demo_recordings" in readme
    assert "npm --prefix apps/web run dev -- --host 0.0.0.0 --port 5173" in readme
    assert "https://github.com/zzyyww66/SPL-ByteTrack" in readme
    assert "docs/system-architecture.md" in readme
    assert "docs/upstream-boxmot-readme.md" in readme


def test_published_docs_are_limited_to_github_scope() -> None:
    published_docs = {
        str(path)
        for path in Path("docs").rglob("*")
        if path.is_file()
    }

    assert published_docs == {
        "docs/logo/logo.png",
        "docs/modes/eval.md",
        "docs/modes/generate.md",
        "docs/modes/track.md",
        "docs/modes/tune.md",
        "docs/system-architecture.md",
        "docs/trackers/boosttrack.md",
        "docs/trackers/botsort.md",
        "docs/trackers/bytetrack.md",
        "docs/trackers/deepocsort.md",
        "docs/trackers/ocsort.md",
        "docs/trackers/strongsort.md",
        "docs/upstream-boxmot-readme.md",
    }
