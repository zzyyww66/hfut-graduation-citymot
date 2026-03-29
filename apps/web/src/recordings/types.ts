export type RecordingSegmentStatus =
  | "writing"
  | "finalized"
  | "partial"
  | "failed"
  | "expired";

export type RecordingIntegrityFlag =
  | "ok"
  | "truncated"
  | "missing_file"
  | "corrupt";

export type RecordingGapReason = "missing_coverage" | "degraded_segment";

export type RecordingHealthState = "idle" | "recording" | "degraded" | "stale";

export type CameraRecordingStatus = {
  camera_id: number;
  health_state: RecordingHealthState;
  writer_active: boolean;
  active_segment_id: number | null;
  latest_segment_id: number | null;
  latest_segment_status: RecordingSegmentStatus | null;
  latest_integrity_flag: RecordingIntegrityFlag | null;
  latest_error: string | null;
  last_finalized_at: string | null;
  retention_days: number;
  next_expiry_at: string | null;
};

export type RecordingGap = {
  start_timestamp: string;
  end_timestamp: string;
  reason: RecordingGapReason;
};

export type RecordingSegment = {
  id: number;
  camera_id: number;
  stream_session_id: number;
  segment_index: number;
  start_timestamp: string;
  end_timestamp: string;
  local_path: string;
  container: string;
  codec: string;
  fps: number;
  frame_count: number;
  duration_seconds: number;
  status: RecordingSegmentStatus;
  integrity_flag: RecordingIntegrityFlag;
  last_error: string | null;
  retention_expires_at: string | null;
};

export type RecordingQueryResult = {
  camera_id: number;
  segments: RecordingSegment[];
  gaps: RecordingGap[];
  status: CameraRecordingStatus;
};
