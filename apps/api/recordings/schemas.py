from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

RecordingSegmentStatus = Literal["writing", "finalized", "partial", "failed", "expired"]
RecordingIntegrityFlag = Literal["ok", "truncated", "missing_file", "corrupt"]
RecordingGapReason = Literal["missing_coverage", "degraded_segment"]
RecordingHealthState = Literal["idle", "recording", "degraded", "stale"]


class RecordingGapRead(BaseModel):
    start_timestamp: datetime
    end_timestamp: datetime
    reason: RecordingGapReason


class RecordingSegmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    camera_id: int
    stream_session_id: int
    segment_index: int
    start_timestamp: datetime
    end_timestamp: datetime
    local_path: str
    container: str
    codec: str
    fps: float
    frame_count: int
    duration_seconds: float
    status: RecordingSegmentStatus
    integrity_flag: RecordingIntegrityFlag
    last_error: str | None = None
    retention_expires_at: datetime | None = None


class CameraRecordingStatusRead(BaseModel):
    camera_id: int
    health_state: RecordingHealthState
    writer_active: bool = False
    active_segment_id: int | None = None
    latest_segment_id: int | None = None
    latest_segment_status: RecordingSegmentStatus | None = None
    latest_integrity_flag: RecordingIntegrityFlag | None = None
    latest_error: str | None = None
    last_finalized_at: datetime | None = None
    retention_days: int
    next_expiry_at: datetime | None = None


class RecordingQueryResponse(BaseModel):
    camera_id: int
    segments: list[RecordingSegmentRead]
    gaps: list[RecordingGapRead]
    status: CameraRecordingStatusRead


__all__ = [
    "CameraRecordingStatusRead",
    "RecordingGapRead",
    "RecordingGapReason",
    "RecordingHealthState",
    "RecordingIntegrityFlag",
    "RecordingQueryResponse",
    "RecordingSegmentRead",
    "RecordingSegmentStatus",
]
