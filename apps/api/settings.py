from functools import lru_cache
from pathlib import Path

from pydantic import EmailStr, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from apps.api.realtime import (
    DEFAULT_REALTIME_EVENT_LIMIT,
    DEFAULT_REALTIME_HLS_PLAYLIST_LENGTH,
    DEFAULT_REALTIME_HLS_PRIMARY_HEIGHT,
    DEFAULT_REALTIME_HLS_PRIMARY_WIDTH,
    DEFAULT_REALTIME_HLS_SEGMENT_SECONDS,
    DEFAULT_REALTIME_HLS_TILE_HEIGHT,
    DEFAULT_REALTIME_HLS_TILE_WIDTH,
    DEFAULT_REALTIME_MEDIA_TICKET_TTL_SECONDS,
    DEFAULT_REALTIME_WS_TICKET_TTL_SECONDS,
)
from apps.api.realtime.publication_policy import RealtimePublicationPolicy

FIXED_DEMO_CACHE_CAMERA_IDS = tuple(f"demo-{index:02d}" for index in range(1, 15))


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
    realtime_hls_root: Path = Field(default_factory=lambda: Path("runtime/hls"))
    realtime_ws_ticket_ttl_seconds: int = Field(default=DEFAULT_REALTIME_WS_TICKET_TTL_SECONDS, gt=0)
    realtime_media_ticket_ttl_seconds: int = Field(default=DEFAULT_REALTIME_MEDIA_TICKET_TTL_SECONDS, gt=0)
    realtime_event_limit: int = Field(default=DEFAULT_REALTIME_EVENT_LIMIT, gt=0)
    realtime_publication_policy: RealtimePublicationPolicy = "full_grid"
    realtime_dashboard_eager_secondary_limit: int = Field(default=0, ge=0)
    realtime_hls_segment_seconds: int = Field(default=DEFAULT_REALTIME_HLS_SEGMENT_SECONDS, gt=0)
    realtime_hls_playlist_length: int = Field(default=DEFAULT_REALTIME_HLS_PLAYLIST_LENGTH, gt=1)
    realtime_hls_tile_width: int = Field(default=DEFAULT_REALTIME_HLS_TILE_WIDTH, gt=0)
    realtime_hls_tile_height: int = Field(default=DEFAULT_REALTIME_HLS_TILE_HEIGHT, gt=0)
    realtime_hls_primary_width: int = Field(default=DEFAULT_REALTIME_HLS_PRIMARY_WIDTH, gt=0)
    realtime_hls_primary_height: int = Field(default=DEFAULT_REALTIME_HLS_PRIMARY_HEIGHT, gt=0)
    realtime_primary_direct_enabled: bool = True
    history_exports_root: Path = Field(default_factory=lambda: Path("runtime/history/exports"))
    analysis_jobs_root: Path = Field(default_factory=lambda: Path("runtime/history/analysis-jobs"))
    analysis_job_processing_stale_seconds: int = Field(default=120, gt=0)
    analysis_job_lease_seconds: int = Field(default=30, gt=0)
    analysis_job_max_attempts: int = Field(default=3, gt=0)
    analysis_job_max_recent: int = Field(default=5, gt=0)
    analysis_track_detail_frame_limit: int = Field(default=3, gt=0)
    demo_cache_enabled: bool = False
    demo_cache_camera_ids: list[str] = Field(default_factory=list)
    history_default_window_seconds: int = Field(default=30, gt=0)
    history_max_window_seconds: int = Field(default=300, gt=0)
    history_export_asset_ttl_seconds: int = Field(default=3600, gt=0)
    ui_origin: str = "http://localhost:5173"
    timezone: str = "UTC"
    rtsp_connect_timeout_seconds: int = Field(default=10, gt=0)
    stream_reconnect_backoff_seconds: int = Field(default=5, gt=0)
    stream_health_poll_interval_seconds: float = Field(default=1.0, gt=0)
    stream_heartbeat_persist_interval_seconds: float = Field(default=5.0, gt=0)
    recording_enabled: bool = False
    recording_segment_duration_seconds: int = Field(default=15, gt=0)
    recording_retention_days: int = Field(default=7, gt=0)
    recording_health_stale_seconds: int = Field(default=30, gt=0)
    auth_secret_key: SecretStr | None = None
    auth_algorithm: str = "HS256"
    auth_access_token_ttl_minutes: int = 60
    bootstrap_admin_email: EmailStr | None = None
    bootstrap_admin_password: SecretStr | None = None
    bootstrap_admin_name: str = "系统管理员"
    subprocess_ffmpeg_concurrency: int = Field(default=4, gt=0, le=32)
    subprocess_ffprobe_concurrency: int = Field(default=8, gt=0, le=32)
    subprocess_boxmot_concurrency: int = Field(default=2, gt=0, le=16)
    subprocess_ffmpeg_timeout_seconds: float = Field(default=60.0, gt=0)
    subprocess_ffprobe_timeout_seconds: float = Field(default=10.0, gt=0)
    subprocess_boxmot_timeout_seconds: float = Field(default=900.0, gt=0)
    hls_preheat_enabled: bool = True
    hls_preheat_concurrency: int = Field(default=4, gt=0, le=16)
    recording_post_processor_enabled: bool = True
    recording_post_processor_queue_size: int = Field(default=100, gt=0, le=10000)
    event_behavior_detection_enabled: bool = False
    analysis_demo_fast_reanalysis_enabled: bool = True

    @field_validator("demo_cache_camera_ids")
    @classmethod
    def validate_demo_cache_camera_ids(cls, value: list[str]) -> list[str]:
        invalid_camera_ids = [
            camera_id
            for camera_id in value
            if camera_id not in FIXED_DEMO_CACHE_CAMERA_IDS
        ]
        if invalid_camera_ids:
            invalid_tokens = ", ".join(invalid_camera_ids)
            raise ValueError(
                "CITYMOT_DEMO_CACHE_CAMERA_IDS must contain only fixed demo camera ids "
                f"demo-01 through demo-14; got {invalid_tokens}"
            )
        return value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
