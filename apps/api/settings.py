from functools import lru_cache
from pathlib import Path

from pydantic import EmailStr, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CITYMOT_",
        env_file=".env",
        extra="ignore",
    )

    app_name: str = "City MOT Platform"
    api_prefix: str = "/api/v1"
    database_url: str = "postgresql+psycopg://citymot:citymot@localhost:5432/citymot"
    redis_url: str = "redis://localhost:6379/0"
    recordings_root: Path = Field(default_factory=lambda: Path("runtime/recordings"))
    simulated_edge_root: Path = Field(default_factory=lambda: Path("runtime/demo/streams"))
    results_root: Path = Field(default_factory=lambda: Path("runtime/demo/results"))
    result_manifest_path: Path = Field(default_factory=lambda: Path("runtime/demo/results/manifest.json"))
    result_replay_batch_size: int = Field(default=12, gt=0)
    result_replay_tick_seconds: float = Field(default=0.25, gt=0)
    edge_ingest_api_base_url: str = "http://127.0.0.1:8000/api/v1"
    edge_ingest_token: SecretStr = SecretStr("dev-phase5-edge-token")
    ui_origin: str = "http://localhost:5173"
    timezone: str = "UTC"
    rtsp_connect_timeout_seconds: int = Field(default=10, gt=0)
    stream_reconnect_backoff_seconds: int = Field(default=5, gt=0)
    stream_health_poll_interval_seconds: float = Field(default=1.0, gt=0)
    recording_segment_duration_seconds: int = Field(default=15, gt=0)
    recording_retention_days: int = Field(default=7, gt=0)
    recording_health_stale_seconds: int = Field(default=30, gt=0)
    auth_secret_key: SecretStr | None = None
    auth_algorithm: str = "HS256"
    auth_access_token_ttl_minutes: int = 60
    bootstrap_admin_email: EmailStr | None = None
    bootstrap_admin_password: SecretStr | None = None
    bootstrap_admin_name: str = "System Administrator"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
