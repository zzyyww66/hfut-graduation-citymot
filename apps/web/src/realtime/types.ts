export type ResultReplayState = "idle" | "running" | "degraded" | "completed";
export type ResultAlignmentStatus = "aligned" | "unaligned";

export type ResultIngestStatus = {
  camera_id: number;
  result_version_id: number | null;
  result_version_slug: string | null;
  dataset_slug: string | null;
  replay_state: ResultReplayState;
  publisher_active: boolean;
  latest_stream_session_id: number | null;
  latest_batch_sequence: number | null;
  last_successful_ingest_at: string | null;
  latest_frame_timestamp: string | null;
  duplicate_delivery_count_total: number;
  alignment_warning_count_total: number;
  latest_error: string | null;
};

export type OverlayBox = [number, number, number, number];

export type OverlayDetection = {
  bbox: OverlayBox;
  score: number;
  class_id: number;
};

export type OverlayTrack = {
  track_id: number;
  bbox: OverlayBox;
  score: number;
  class_id: number;
};

export type OverlayFrame = {
  id: number;
  absolute_timestamp: string;
  alignment_status: ResultAlignmentStatus;
  detections: OverlayDetection[];
  tracks: OverlayTrack[];
};

export type CameraResultOverlay = {
  camera_id: number;
  result_version_id: number | null;
  result_version_slug: string | null;
  dataset_slug: string | null;
  alignment_warning_count_total: number;
  frames: OverlayFrame[];
};

export type CameraResultCoverage = {
  camera_id: number;
  result_version_id: number | null;
  result_version_slug: string | null;
  dataset_slug: string | null;
  window_start: string;
  window_end: string;
  first_frame_timestamp: string | null;
  last_frame_timestamp: string | null;
  frame_count: number;
  aligned_frame_count: number;
  unaligned_frame_count: number;
};
