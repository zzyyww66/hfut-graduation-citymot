export type RealtimeFocusMode =
  | "manual_locked"
  | "manual_with_auto_follow"
  | "auto_follow";

export type RealtimeEventSourceKind = "result" | "platform";
export type RealtimeEventSeverity = "info" | "warning" | "critical";
export type RealtimeMediaProfile = "tile" | "primary";
export type RealtimeMediaStatus =
  | "ready"
  | "standby"
  | "degraded"
  | "unavailable";
export type RealtimePublicationPolicy =
  | "full_grid"
  | "bounded_grid"
  | "focus_only";
export type RealtimeSocketEventType =
  | "dashboard.snapshot.refreshed"
  | "channel.updated"
  | "focus.updated"
  | "event.created"
  | "overlay.updated"
  | "media.status.changed";

export type RealtimeAnalysisState =
  | "ready_with_overlay"
  | "starting_analysis"
  | "video_only_degraded"
  | "stopped";
export type RealtimeOverlayStatus =
  | "ready"
  | "analysis_running"
  | "analysis_failed"
  | "no_active_result_version"
  | "no_result_coverage";

export type RealtimeChannelSummary = {
  camera_id: number;
  camera_slug: string;
  display_name: string;
  active_stream_session_id: number | null;
  stream_status: string;
  recording_health: string;
  result_freshness: string;
  analysis_state: RealtimeAnalysisState;
  overlay_status: RealtimeOverlayStatus;
  overlay_status_reason: string;
  analysis_origin: string | null;
  active_result_version_id: number | null;
  active_analysis_job_id: number | null;
  analysis_failure_stage: string | null;
  analysis_failure_reason: string | null;
  alert_count: number;
  latest_detection_count: number;
  latest_track_count: number;
  latest_event_count: number;
  latest_event_breakdown: Record<string, number> | null;
  focus_recommended: boolean;
  latest_error: string | null;
  history_handoff_url: string;
  video_url: string | null;
  focused: boolean;
};

export type RealtimeFocusState = {
  mode: RealtimeFocusMode;
  camera_id: number | null;
  locked_camera_id: number | null;
  return_camera_id: number | null;
  auto_follow_enabled: boolean;
  last_switch_reason: string | null;
  cooldown_active: boolean;
};

export type RealtimeFocusUpdate = {
  mode: RealtimeFocusMode;
  camera_id?: number | null;
  auto_follow_enabled: boolean;
};

export type RealtimeEvent = {
  event_id: string;
  camera_id: number | null;
  event_type: string;
  source_kind: RealtimeEventSourceKind;
  severity: RealtimeEventSeverity;
  occurred_at: string;
  title: string;
  detail: string | null;
  focus_recommended: boolean;
  focus_reason: string | null;
};

export type RealtimeMediaDescriptor = {
  camera_id: number;
  profile: RealtimeMediaProfile;
  playlist_url: string;
  expires_at: string;
  latency_class: string;
  status: RealtimeMediaStatus;
  latest_segment_end?: string | null;
};

export type RealtimeDashboardSnapshot = {
  channels: RealtimeChannelSummary[];
  focus: RealtimeFocusState;
  events: RealtimeEvent[];
  media: RealtimeMediaDescriptor[];
  publication_policy: RealtimePublicationPolicy;
  projection_revision: number;
  dropped_message_count: number;
  server_time: string;
  ws_ticket: string;
};

export type RealtimeDashboardSnapshotRefreshedMessage = {
  type: "dashboard.snapshot.refreshed";
  snapshot: RealtimeDashboardSnapshot;
};

export type RealtimeChannelUpdatedMessage = {
  type: "channel.updated";
  channel: RealtimeChannelSummary;
};

export type RealtimeFocusUpdatedMessage = {
  type: "focus.updated";
  focus: RealtimeFocusState;
};

export type RealtimeEventCreatedMessage = {
  type: "event.created";
  event: RealtimeEvent;
};

export type RealtimeOverlayUpdatedMessage = {
  type: "overlay.updated";
  camera_id: number;
  result_version_id: number | null;
  result_version_slug: string | null;
};

export type RealtimeMediaStatusChangedMessage = {
  type: "media.status.changed";
  media: RealtimeMediaDescriptor;
};

export type RealtimeSocketMessage =
  | RealtimeDashboardSnapshotRefreshedMessage
  | RealtimeChannelUpdatedMessage
  | RealtimeFocusUpdatedMessage
  | RealtimeEventCreatedMessage
  | RealtimeOverlayUpdatedMessage
  | RealtimeMediaStatusChangedMessage;

export type RealtimeOverlayBox = [number, number, number, number];

export type RealtimeOverlayDetection = {
  bbox: RealtimeOverlayBox;
  score: number;
  class_id: number;
};

export type RealtimeOverlayTrack = {
  track_id: number;
  bbox: RealtimeOverlayBox;
  score: number;
  class_id: number;
  event_label?: string | null;
};

export type RealtimeOverlayFrame = {
  id: number;
  absolute_timestamp: string;
  source_timestamp_ms?: number | null;
  alignment_status: ResultAlignmentStatus;
  detections: RealtimeOverlayDetection[];
  tracks: RealtimeOverlayTrack[];
};

export type RealtimeOverlay = {
  camera_id: number;
  result_version_id: number | null;
  result_version_slug: string | null;
  dataset_slug: string | null;
  frame_width: number | null;
  frame_height: number | null;
  alignment_warning_count_total: number;
  frames: RealtimeOverlayFrame[];
};

export type RealtimeOverlayWindow = {
  start: string;
  end: string;
};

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

export type OverlayBox = RealtimeOverlayBox;
export type OverlayDetection = RealtimeOverlayDetection;
export type OverlayTrack = RealtimeOverlayTrack;
export type OverlayFrame = RealtimeOverlayFrame;
export type CameraResultOverlay = RealtimeOverlay;
