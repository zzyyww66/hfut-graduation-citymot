from pathlib import Path

from apps.api.settings import Settings, get_settings


def clear_citymot_env(monkeypatch):
    monkeypatch.delenv("CITYMOT_APP_NAME", raising=False)
    monkeypatch.delenv("CITYMOT_API_PREFIX", raising=False)
    monkeypatch.delenv("CITYMOT_DATABASE_URL", raising=False)
    monkeypatch.delenv("CITYMOT_REDIS_URL", raising=False)
    monkeypatch.delenv("CITYMOT_RECORDINGS_ROOT", raising=False)
    monkeypatch.delenv("CITYMOT_SIMULATED_EDGE_ROOT", raising=False)
    monkeypatch.delenv("CITYMOT_UI_ORIGIN", raising=False)
    monkeypatch.delenv("CITYMOT_TIMEZONE", raising=False)
    monkeypatch.delenv("CITYMOT_RTSP_CONNECT_TIMEOUT_SECONDS", raising=False)
    monkeypatch.delenv("CITYMOT_STREAM_RECONNECT_BACKOFF_SECONDS", raising=False)
    monkeypatch.delenv("CITYMOT_STREAM_HEALTH_POLL_INTERVAL_SECONDS", raising=False)
    monkeypatch.delenv("CITYMOT_RECORDING_SEGMENT_DURATION_SECONDS", raising=False)
    monkeypatch.delenv("CITYMOT_RECORDING_RETENTION_DAYS", raising=False)
    monkeypatch.delenv("CITYMOT_RECORDING_HEALTH_STALE_SECONDS", raising=False)
    monkeypatch.delenv("CITYMOT_RESULTS_ROOT", raising=False)
    monkeypatch.delenv("CITYMOT_RESULT_MANIFEST_PATH", raising=False)
    monkeypatch.delenv("CITYMOT_RESULT_REPLAY_BATCH_SIZE", raising=False)
    monkeypatch.delenv("CITYMOT_RESULT_REPLAY_TICK_SECONDS", raising=False)
    monkeypatch.delenv("CITYMOT_EDGE_INGEST_API_BASE_URL", raising=False)
    monkeypatch.delenv("CITYMOT_EDGE_INGEST_TOKEN", raising=False)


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
    assert settings.simulated_edge_root == Path("runtime/demo/streams")
    assert settings.ui_origin == "http://localhost:5173"
    assert settings.timezone == "UTC"
    assert settings.rtsp_connect_timeout_seconds == 10
    assert settings.stream_reconnect_backoff_seconds == 5
    assert settings.stream_health_poll_interval_seconds == 1.0


def test_phase_four_recording_settings_defaults_ignore_env_file(monkeypatch, tmp_path):
    clear_citymot_env(monkeypatch)
    monkeypatch.delenv("CITYMOT_RECORDING_SEGMENT_DURATION_SECONDS", raising=False)
    monkeypatch.delenv("CITYMOT_RECORDING_RETENTION_DAYS", raising=False)
    monkeypatch.delenv("CITYMOT_RECORDING_HEALTH_STALE_SECONDS", raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("CITYMOT_RECORDING_RETENTION_DAYS=99\n", encoding="utf-8")

    settings = Settings(_env_file=None)

    assert settings.recording_segment_duration_seconds == 15
    assert settings.recording_retention_days == 7
    assert settings.recording_health_stale_seconds == 30


def test_phase_five_result_settings_defaults_ignore_env_file(monkeypatch, tmp_path) -> None:
    clear_citymot_env(monkeypatch)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("CITYMOT_EDGE_INGEST_TOKEN=env-override\n", encoding="utf-8")

    settings = Settings(_env_file=None)

    assert settings.results_root == Path("runtime/demo/results")
    assert settings.result_manifest_path == Path("runtime/demo/results/manifest.json")
    assert settings.result_replay_batch_size == 12
    assert settings.result_replay_tick_seconds == 0.25
    assert settings.edge_ingest_api_base_url == "http://127.0.0.1:8000/api/v1"
    assert settings.edge_ingest_token.get_secret_value() == "dev-phase5-edge-token"


def test_phase_six_realtime_settings_defaults(monkeypatch, tmp_path) -> None:
    clear_citymot_env(monkeypatch)
    monkeypatch.delenv("CITYMOT_REALTIME_HLS_ROOT", raising=False)
    monkeypatch.delenv("CITYMOT_REALTIME_WS_TICKET_TTL_SECONDS", raising=False)
    monkeypatch.delenv("CITYMOT_REALTIME_MEDIA_TICKET_TTL_SECONDS", raising=False)
    monkeypatch.delenv("CITYMOT_REALTIME_EVENT_LIMIT", raising=False)
    monkeypatch.delenv("CITYMOT_REALTIME_HLS_SEGMENT_SECONDS", raising=False)
    monkeypatch.delenv("CITYMOT_REALTIME_HLS_PLAYLIST_LENGTH", raising=False)
    monkeypatch.delenv("CITYMOT_REALTIME_HLS_TILE_WIDTH", raising=False)
    monkeypatch.delenv("CITYMOT_REALTIME_HLS_TILE_HEIGHT", raising=False)
    monkeypatch.delenv("CITYMOT_REALTIME_HLS_PRIMARY_WIDTH", raising=False)
    monkeypatch.delenv("CITYMOT_REALTIME_HLS_PRIMARY_HEIGHT", raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("CITYMOT_REALTIME_EVENT_LIMIT=99\n", encoding="utf-8")

    settings = Settings(_env_file=None)

    assert settings.realtime_hls_root == Path("runtime/hls")
    assert settings.realtime_ws_ticket_ttl_seconds == 30
    assert settings.realtime_media_ticket_ttl_seconds == 1800
    assert settings.realtime_event_limit == 25
    assert settings.realtime_hls_segment_seconds == 2
    assert settings.realtime_hls_playlist_length == 6
    assert settings.realtime_hls_tile_width == 480
    assert settings.realtime_hls_tile_height == 270
    assert settings.realtime_hls_primary_width == 1280
    assert settings.realtime_hls_primary_height == 720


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


def test_settings_honor_citymot_env_overrides(monkeypatch, tmp_path):
    clear_citymot_env(monkeypatch)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CITYMOT_APP_NAME", "Configured City MOT")
    monkeypatch.setenv("CITYMOT_API_PREFIX", "/api/internal")
    monkeypatch.setenv("CITYMOT_DATABASE_URL", "postgresql+psycopg://override")
    monkeypatch.setenv("CITYMOT_REDIS_URL", "redis://cache:6379/9")
    monkeypatch.setenv("CITYMOT_RECORDINGS_ROOT", "runtime/custom-recordings")
    monkeypatch.setenv("CITYMOT_SIMULATED_EDGE_ROOT", "runtime/custom-demo")
    monkeypatch.setenv("CITYMOT_UI_ORIGIN", "https://ui.example.test")
    monkeypatch.setenv("CITYMOT_TIMEZONE", "Asia/Shanghai")
    monkeypatch.setenv("CITYMOT_RTSP_CONNECT_TIMEOUT_SECONDS", "21")
    monkeypatch.setenv("CITYMOT_STREAM_RECONNECT_BACKOFF_SECONDS", "9")
    monkeypatch.setenv("CITYMOT_STREAM_HEALTH_POLL_INTERVAL_SECONDS", "2.5")

    settings = Settings(_env_file=None)

    assert settings.app_name == "Configured City MOT"
    assert settings.api_prefix == "/api/internal"
    assert settings.database_url == "postgresql+psycopg://override"
    assert settings.redis_url == "redis://cache:6379/9"
    assert settings.recordings_root == Path("runtime/custom-recordings")
    assert settings.simulated_edge_root == Path("runtime/custom-demo")
    assert settings.ui_origin == "https://ui.example.test"
    assert settings.timezone == "Asia/Shanghai"
    assert settings.rtsp_connect_timeout_seconds == 21
    assert settings.stream_reconnect_backoff_seconds == 9
    assert settings.stream_health_poll_interval_seconds == 2.5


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
