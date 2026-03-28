from pathlib import Path

import yaml


def test_runtime_manifest_declares_postgres_and_redis() -> None:
    compose_data = yaml.safe_load(Path("compose.system.yml").read_text(encoding="utf-8"))

    assert {"postgres", "redis"} <= set(compose_data["services"].keys())


def test_env_template_declares_required_system_variables() -> None:
    text = Path(".env.system.example").read_text(encoding="utf-8")

    for key in (
        "CITYMOT_DATABASE_URL",
        "CITYMOT_REDIS_URL",
        "CITYMOT_UI_ORIGIN",
        "CITYMOT_RECORDINGS_ROOT",
    ):
        assert key in text
