from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from apps.api.results.schemas import ResultOverlayRead
from apps.api.settings import get_settings

HistoryTimelineItemKind = Literal[
    "recording_segment",
    "playback_gap",
    "degraded_segment",
    "result_coverage",
    "result_gap",
]
HistoryChannelState = Literal["ready", "gap", "no_overlay", "degraded"]
HistoryRecordingState = Literal["ready", "gap", "degraded"]
HistoryOverlayState = Literal["ready", "no_overlay", "unaligned", "degraded"]
HistoryMediaProfile = Literal["primary", "tile"]
HistoryExportKind = Literal["snapshot", "clip"]
HistoryExportStatus = Literal["pending", "processing", "ready", "failed"]
HistoryTrackCoverageState = Literal["covered", "no_coverage", "incomplete", "degraded"]
HistoryTrackSummaryState = Literal["tracked"]


def _normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def validate_history_window(
    start: datetime,
    end: datetime,
    *,
    start_label: str = "start",
    end_label: str = "end",
) -> tuple[datetime, datetime]:
    normalized_start = _normalize_utc(start)
    normalized_end = _normalize_utc(end)
    if normalized_start >= normalized_end:
        raise ValueError(f"{start_label} must be before {end_label}")

    max_window_seconds = get_settings().history_max_window_seconds
    if (normalized_end - normalized_start).total_seconds() > float(max_window_seconds):
        raise ValueError(f"History window must not exceed {max_window_seconds} seconds")

    return normalized_start, normalized_end


class HistorySelectionRead(BaseModel):
    anchor_at: datetime
    window_start: datetime
    window_end: datetime
    primary_camera_id: int
    camera_ids: list[int]
    result_version_id: int | None = None


class HistoryTimelineItemRead(BaseModel):
    kind: HistoryTimelineItemKind
    start_timestamp: datetime
    end_timestamp: datetime
    label: str


class HistoryTimelineRead(BaseModel):
    camera_id: int
    anchor_at: datetime
    items: list[HistoryTimelineItemRead]
    alignment_warning_count_total: int


class HistoryCameraOptionRead(BaseModel):
    camera_id: int
    camera_slug: str
    display_name: str


class HistoryMediaDescriptorRead(BaseModel):
    camera_id: int
    profile: HistoryMediaProfile
    playlist_url: str
    mp4_url: str | None = None
    expires_at: datetime
    status: str


class HistoryWorkspaceChannelRead(BaseModel):
    camera_id: int
    camera_slug: str
    display_name: str
    channel_state: HistoryChannelState
    recording_state: HistoryRecordingState
    overlay_state: HistoryOverlayState
    anchor_label: str
    focused: bool
    media: HistoryMediaDescriptorRead


class HistoryWorkspaceDetailSummaryRead(BaseModel):
    anchor_at: datetime
    window_start: datetime
    window_end: datetime
    primary_camera_id: int
    primary_camera_name: str
    result_version_id: int | None
    result_version_slug: str | None
    active_monitoring_result_version_id: int | None
    active_monitoring_result_version_slug: str | None
    active_monitoring_result_origin: str | None = None
    alignment_warning_count_total: int
    notes: list[str]


class HistoryResultVersionOptionRead(BaseModel):
    id: int
    slug: str
    source_type: str
    display_name: str
    availability_state: Literal["covered", "no_coverage", "incomplete", "degraded"]
    is_selectable: bool
    is_active_monitoring_version: bool
    selected: bool


class HistoryAnalysisJobSummaryRead(BaseModel):
    id: int
    status: str
    progress_percent: int
    primary_camera_id: int
    target_result_version_id: int
    target_result_version_slug: str
    created_at: datetime
    updated_at: datetime


class HistoryWorkspaceSnapshotRead(BaseModel):
    selection: HistorySelectionRead
    available_cameras: list[HistoryCameraOptionRead]
    available_result_versions: list[HistoryResultVersionOptionRead]
    selected_result_version: HistoryResultVersionOptionRead | None
    recent_analysis_jobs: list[HistoryAnalysisJobSummaryRead]
    primary_channel: HistoryWorkspaceChannelRead
    secondary_channels: list[HistoryWorkspaceChannelRead]
    detail_summary: HistoryWorkspaceDetailSummaryRead
    timelines: list[HistoryTimelineRead]
    overlays: list[ResultOverlayRead]
    media: list[HistoryMediaDescriptorRead]
    export_capabilities: dict[str, bool]
    analysis_job_capabilities: dict[str, bool]
    track_search_capabilities: dict[str, bool]
    server_time: datetime


class HistoryTrackSearchItemRead(BaseModel):
    track_key: str
    camera_id: int
    stream_session_id: int
    track_id: int
    result_version_id: int
    result_version_slug: str | None
    start_timestamp: datetime
    end_timestamp: datetime
    duration_seconds: float
    observation_count: int
    state_summary: HistoryTrackSummaryState
    max_score: float


class HistoryTrackSearchRead(BaseModel):
    items: list[HistoryTrackSearchItemRead]
    total: int
    coverage_state: HistoryTrackCoverageState


class HistoryTrackRepresentativeFrameRead(BaseModel):
    frame_index: int
    absolute_timestamp: datetime
    bbox: list[float]
    score: float
    alignment_status: str
    preview_image_url: str


class HistoryTrackHandoffRead(BaseModel):
    camera_id: int
    anchor_at: datetime
    anchor_state: Literal["exact", "clamped"]
    result_version_id: int
    track_key: str


class HistoryTrackTrajectorySummaryRead(BaseModel):
    dominant_state: HistoryTrackSummaryState
    start_anchor: list[float]
    end_anchor: list[float]


class HistoryTrackDetailRead(BaseModel):
    track_key: str
    camera_id: int
    camera_display_name: str
    stream_session_id: int
    track_id: int
    result_version_id: int
    result_version_slug: str | None
    start_timestamp: datetime
    end_timestamp: datetime
    duration_seconds: float
    observation_count: int
    state_summary: HistoryTrackSummaryState
    trajectory_summary: HistoryTrackTrajectorySummaryRead
    representative_frames: list[HistoryTrackRepresentativeFrameRead]
    history_handoff: HistoryTrackHandoffRead


class HistoryExportJobCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    export_kind: HistoryExportKind
    primary_camera_id: int
    camera_ids: list[int] = Field(min_length=1)
    anchor_at: datetime
    window_start: datetime
    window_end: datetime
    include_overlays: bool = True
    result_version_id: int | None = None

    @model_validator(mode="after")
    def validate_export_window(self) -> "HistoryExportJobCreate":
        self.window_start, self.window_end = validate_history_window(
            self.window_start,
            self.window_end,
            start_label="window_start",
            end_label="window_end",
        )
        self.anchor_at = _normalize_utc(self.anchor_at)
        if not self.window_start <= self.anchor_at < self.window_end:
            raise ValueError("anchor_at must fall within [window_start, window_end)")
        if self.primary_camera_id not in self.camera_ids:
            raise ValueError("primary_camera_id must be included in camera_ids")
        return self


class HistoryExportAssetRead(BaseModel):
    file_name: str
    content_type: str
    file_size_bytes: int
    expires_at: datetime | None


class HistoryExportJobRead(BaseModel):
    id: int
    export_kind: HistoryExportKind
    status: HistoryExportStatus
    failure_reason: str | None
    asset: HistoryExportAssetRead | None = None
    created_at: datetime
    updated_at: datetime
