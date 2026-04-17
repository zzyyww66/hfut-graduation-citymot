from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ResultTrackIngest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    track_id: int
    bbox: list[float] = Field(min_length=4, max_length=4)
    score: float
    class_id: int


class ResultTrackPointIngest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    track_id: int
    anchor_x: float
    anchor_y: float


class ResultFrameIngest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    frame_index: int
    frame_timestamp_ms: int
    detections: list[dict[str, object]] = Field(default_factory=list)
    tracks: list[ResultTrackIngest] = Field(default_factory=list)
    track_points: list[ResultTrackPointIngest] = Field(default_factory=list)
    events: list[dict[str, object]] = Field(default_factory=list)


class ResultIngestBatchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    camera_id: int
    camera_slug: str
    stream_session_id: int
    dataset_slug: str
    dataset_started_at: datetime
    result_source_type: Literal["realtime", "offline_reanalysis"] = "realtime"
    result_version_slug: str | None = None
    rebind_live_realtime_overlay: bool = True
    channel_offset_ms: int = 0
    batch_sequence: int
    frames: list[ResultFrameIngest] = Field(default_factory=list)


class ResultIngestBatchRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    camera_id: int
    stream_session_id: int
    result_version_id: int
    result_version_slug: str
    dataset_slug: str
    batch_sequence: int
    status: str
    duplicate_frame_count: int
    duplicate_delivery_count: int
    alignment_warning_count: int
    last_received_at: datetime


class CameraResultStatusRead(BaseModel):
    camera_id: int
    result_version_id: int | None
    result_version_slug: str | None
    dataset_slug: str | None
    replay_state: str
    publisher_active: bool
    latest_stream_session_id: int | None
    latest_batch_sequence: int | None
    last_successful_ingest_at: datetime | None
    latest_frame_timestamp: datetime | None
    duplicate_delivery_count_total: int
    latest_alignment_warning_count: int
    alignment_warning_count_total: int
    latest_error: str | None


class ResultOverlayTrackRead(BaseModel):
    track_id: int
    bbox: list[float]
    score: float
    class_id: int
    event_label: str | None = None


class ResultOverlayFrameRead(BaseModel):
    id: int
    absolute_timestamp: datetime
    source_timestamp_ms: int | None = None
    alignment_status: str
    detections: list[dict[str, object]]
    tracks: list[ResultOverlayTrackRead]


class ResultOverlayRead(BaseModel):
    camera_id: int
    result_version_id: int | None
    result_version_slug: str | None
    dataset_slug: str | None
    frame_width: int | None = None
    frame_height: int | None = None
    frames: list[ResultOverlayFrameRead]
    alignment_warning_count_total: int


class ResultCoverageRead(BaseModel):
    camera_id: int
    result_version_id: int | None
    result_version_slug: str | None
    dataset_slug: str | None
    window_start: datetime
    window_end: datetime
    first_frame_timestamp: datetime | None
    last_frame_timestamp: datetime | None
    frame_count: int
    aligned_frame_count: int
    unaligned_frame_count: int


class AnalysisResultVersionRead(BaseModel):
    id: int
    slug: str
    source_type: str
    display_name: str
    is_active: bool
    availability_state: Literal["covered", "no_coverage", "incomplete", "degraded"]
    created_at: datetime


__all__ = [
    "CameraResultStatusRead",
    "AnalysisResultVersionRead",
    "ResultCoverageRead",
    "ResultFrameIngest",
    "ResultIngestBatchCreate",
    "ResultIngestBatchRead",
    "ResultOverlayFrameRead",
    "ResultOverlayRead",
    "ResultOverlayTrackRead",
    "ResultTrackIngest",
    "ResultTrackPointIngest",
]
