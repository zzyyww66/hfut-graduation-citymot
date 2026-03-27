from pathlib import Path

from apps.api.settings import Settings, get_settings


def clear_citymot_env(monkeypatch):
    monkeypatch.delenv("CITYMOT_APP_NAME", raising=False)
    monkeypatch.delenv("CITYMOT_API_PREFIX", raising=False)
    monkeypatch.delenv("CITYMOT_DATABASE_URL", raising=False)
    monkeypatch.delenv("CITYMOT_REDIS_URL", raising=False)
    monkeypatch.delenv("CITYMOT_RECORDINGS_ROOT", raising=False)
    monkeypatch.delenv("CITYMOT_UI_ORIGIN", raising=False)
    monkeypatch.delenv("CITYMOT_TIMEZONE", raising=False)


def test_settings_defaults_ignore_env_file(monkeypatch, tmp_path):
    clear_citymot_env(monkeypatch)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("CITYMOT_APP_NAME=Developer Override\n", encoding="utf-8")

    settings = Settings(_env_file=None)

    assert settings.app_name == "City MOT Platform"
    assert settings.api_prefix == "/api/v1"
    assert settings.database_url.startswith("postgresql+psycopg://")
    assert settings.redis_url == "redis://localhost:6379/0"
    assert settings.recordings_root == Path("runtime/recordings")
    assert settings.ui_origin == "http://localhost:5173"
    assert settings.timezone == "UTC"


def test_settings_honor_citymot_env_overrides(monkeypatch, tmp_path):
    clear_citymot_env(monkeypatch)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CITYMOT_APP_NAME", "Configured City MOT")
    monkeypatch.setenv("CITYMOT_API_PREFIX", "/api/internal")
    monkeypatch.setenv("CITYMOT_DATABASE_URL", "postgresql+psycopg://override")
    monkeypatch.setenv("CITYMOT_REDIS_URL", "redis://cache:6379/9")
    monkeypatch.setenv("CITYMOT_RECORDINGS_ROOT", "runtime/custom-recordings")
    monkeypatch.setenv("CITYMOT_UI_ORIGIN", "https://ui.example.test")
    monkeypatch.setenv("CITYMOT_TIMEZONE", "Asia/Shanghai")

    settings = Settings(_env_file=None)

    assert settings.app_name == "Configured City MOT"
    assert settings.api_prefix == "/api/internal"
    assert settings.database_url == "postgresql+psycopg://override"
    assert settings.redis_url == "redis://cache:6379/9"
    assert settings.recordings_root == Path("runtime/custom-recordings")
    assert settings.ui_origin == "https://ui.example.test"
    assert settings.timezone == "Asia/Shanghai"


def test_get_settings_caches_result(monkeypatch, tmp_path):
    clear_citymot_env(monkeypatch)
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    monkeypatch.setenv("CITYMOT_APP_NAME", "First Name")

    first = get_settings()

    monkeypatch.setenv("CITYMOT_APP_NAME", "Second Name")
    second = get_settings()

    assert second is first
    assert second.app_name == "First Name"

    get_settings.cache_clear()
    refreshed = get_settings()

    assert refreshed is not first
    assert refreshed.app_name == "Second Name"
    get_settings.cache_clear()
