from pathlib import Path

from apps.api.settings import Settings


def test_settings_defaults(monkeypatch):
    monkeypatch.delenv("CITYMOT_APP_NAME", raising=False)
    monkeypatch.delenv("CITYMOT_API_PREFIX", raising=False)
    monkeypatch.delenv("CITYMOT_DATABASE_URL", raising=False)
    monkeypatch.delenv("CITYMOT_REDIS_URL", raising=False)
    monkeypatch.delenv("CITYMOT_RECORDINGS_ROOT", raising=False)
    monkeypatch.delenv("CITYMOT_UI_ORIGIN", raising=False)

    settings = Settings()

    assert settings.app_name == "City MOT Platform"
    assert settings.api_prefix == "/api/v1"
    assert settings.database_url.startswith("postgresql+psycopg://")
    assert settings.redis_url == "redis://localhost:6379/0"
    assert settings.recordings_root == Path("runtime/recordings")
    assert settings.ui_origin == "http://localhost:5173"
    assert settings.timezone == "UTC"
