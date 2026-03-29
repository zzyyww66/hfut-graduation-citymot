from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

RecordingSegmentStatus = Literal["writing", "finalized", "partial", "failed", "expired"]
RecordingIntegrityFlag = Literal["ok", "truncated", "missing_file", "corrupt"]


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


__all__ = ["RecordingIntegrityFlag", "RecordingSegmentRead", "RecordingSegmentStatus"]
