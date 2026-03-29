from datetime import datetime

from pydantic import BaseModel, ConfigDict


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
    status: str
    integrity_flag: str
    last_error: str | None = None
    retention_expires_at: datetime | None = None


__all__ = ["RecordingSegmentRead"]
