from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

from apps.api.realtime.publication_policy import PublicationPolicy, RealtimeMediaStatus

AnalysisState = Literal[
    "ready_with_overlay",
    "starting_analysis",
    "video_only_degraded",
    "stopped",
]
OverlayStatus = Literal[
    "ready",
    "analysis_running",
    "analysis_failed",
    "no_active_result_version",
    "no_result_coverage",
]


class RealtimeChannelSummaryRead(BaseModel):
    camera_id: int
    camera_slug: str
    display_name: str
    active_stream_session_id: int | None = None
    stream_status: str
    recording_health: str
    result_freshness: str
    alert_count: int
    latest_detection_count: int = 0
    latest_track_count: int = 0
    latest_event_count: int = 0
    latest_event_breakdown: dict[str, int] | None = None
    focus_recommended: bool = False
    latest_error: str | None = None
    analysis_state: AnalysisState
    overlay_status: OverlayStatus
    overlay_status_reason: str
    analysis_origin: str | None = None
    active_result_version_id: int | None = None
    active_analysis_job_id: int | None = None
    analysis_failure_stage: str | None = None
    analysis_failure_reason: str | None = None
    history_handoff_url: str
    video_url: str | None = None
    focused: bool


class RealtimeFocusStateRead(BaseModel):
    mode: Literal["manual_locked", "manual_with_auto_follow", "auto_follow"]
    camera_id: int | None = None
    locked_camera_id: int | None = None
    return_camera_id: int | None = None
    auto_follow_enabled: bool
    last_switch_reason: str | None = None
    cooldown_active: bool


class RealtimeEventRead(BaseModel):
    event_id: str
    camera_id: int | None = None
    event_type: str
    source_kind: Literal["result", "platform"]
    severity: Literal["info", "warning", "critical"]
    occurred_at: datetime
    title: str
    detail: str | None = None
    focus_recommended: bool
    focus_reason: str | None = None


class RealtimeMediaDescriptorRead(BaseModel):
    camera_id: int
    profile: Literal["tile", "primary"]
    playlist_url: str
    expires_at: datetime
    latency_class: str
    status: RealtimeMediaStatus
    latest_segment_end: datetime | None = None


class RealtimeDashboardSnapshotRead(BaseModel):
    channels: list[RealtimeChannelSummaryRead]
    focus: RealtimeFocusStateRead
    events: list[RealtimeEventRead]
    media: list[RealtimeMediaDescriptorRead]
    publication_policy: PublicationPolicy
    projection_revision: int
    dropped_message_count: int
    server_time: datetime
    ws_ticket: str


class RealtimeFocusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["manual_locked", "manual_with_auto_follow", "auto_follow"]
    camera_id: int | None = None
    auto_follow_enabled: bool = True

    @model_validator(mode="after")
    def validate_mode_specific_camera_id(self) -> "RealtimeFocusUpdate":
        if self.mode in {"manual_locked", "manual_with_auto_follow"} and self.camera_id is None:
            raise ValueError("camera_id is required for manual focus modes")
        if self.mode == "auto_follow" and self.camera_id is not None:
            raise ValueError("camera_id must be omitted for auto_follow mode")
        return self
