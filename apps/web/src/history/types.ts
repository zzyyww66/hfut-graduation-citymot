export type HistoryReplayMode = "single" | "synchronized";
export type HistoryExportKind = "snapshot" | "clip";
export type HistoryExportStatus = "pending" | "processing" | "ready" | "failed";
export type HistoryResultVersionAvailabilityState =
  | "covered"
  | "no_coverage"
  | "incomplete"
  | "degraded";
export type HistoryAnalysisJobStatus =
  | "queued"
  | "processing"
  | "succeeded"
  | "failed";
export type HistoryTrackCoverageState =
  | "covered"
  | "no_coverage"
  | "incomplete"
  | "degraded";
export type HistoryTrackSummaryState = "tracked";

export type HistoryMediaDescriptor = {
  camera_id: number;
  profile: "primary" | "tile";
  playlist_url: string;
  mp4_url?: string | null;
  expires_at: string;
  status: string;
};

export type HistoryAvailableCamera = {
  camera_id: number;
  camera_slug: string;
  display_name: string;
};

export type HistoryWorkspaceSelection = {
  anchor_at: string;
  window_start: string;
  window_end: string;
  primary_camera_id: number;
  camera_ids: number[];
  result_version_id: number | null;
};

export type HistoryWorkspaceChannel = {
  camera_id: number;
  camera_slug: string;
  display_name: string;
  channel_state: "ready" | "gap" | "no_overlay" | "degraded";
  recording_state: "ready" | "gap" | "degraded";
  overlay_state: "ready" | "no_overlay" | "unaligned" | "degraded";
  anchor_label: string;
  focused: boolean;
  media: HistoryMediaDescriptor;
};

export type HistoryTimelineItem = {
  kind:
    | "recording_segment"
    | "playback_gap"
    | "degraded_segment"
    | "result_coverage"
    | "result_gap";
  start_timestamp: string;
  end_timestamp: string;
  label: string;
};

export type HistoryTimeline = {
  camera_id: number;
  anchor_at: string;
  alignment_warning_count_total: number;
  items: HistoryTimelineItem[];
};

export type HistoryOverlayFrame = {
  id: number;
  absolute_timestamp: string;
  source_timestamp_ms?: number | null;
  alignment_status: "aligned" | "unaligned";
  detections: Array<{
    bbox: [number, number, number, number];
    score: number;
    class_id: number;
  }>;
  tracks: Array<{
    track_id: number;
    bbox: [number, number, number, number];
    score: number;
    class_id: number;
  }>;
};

export type HistoryOverlay = {
  camera_id: number;
  result_version_id: number | null;
  result_version_slug: string | null;
  dataset_slug: string | null;
  frame_width: number | null;
  frame_height: number | null;
  alignment_warning_count_total: number;
  frames: HistoryOverlayFrame[];
};

export type HistoryResultVersionOption = {
  id: number;
  slug: string;
  source_type: "realtime" | "offline_reanalysis";
  display_name: string;
  availability_state: HistoryResultVersionAvailabilityState;
  is_selectable: boolean;
  is_active_monitoring_version: boolean;
  selected: boolean;
};

export type HistoryAnalysisJobSummary = {
  id: number;
  status: HistoryAnalysisJobStatus;
  progress_percent: number;
  primary_camera_id: number;
  target_result_version_id: number;
  target_result_version_slug: string;
  created_at: string;
  updated_at: string;
  failure_reason?: string | null;
  failure_stage?: string | null;
};

export type HistoryWorkspaceSnapshot = {
  selection: HistoryWorkspaceSelection;
  available_cameras: HistoryAvailableCamera[];
  available_result_versions: HistoryResultVersionOption[];
  selected_result_version: HistoryResultVersionOption | null;
  recent_analysis_jobs: HistoryAnalysisJobSummary[];
  primary_channel: HistoryWorkspaceChannel;
  secondary_channels: HistoryWorkspaceChannel[];
  detail_summary: {
    anchor_at: string;
    window_start: string;
    window_end: string;
    primary_camera_id: number;
    primary_camera_name: string;
    result_version_id: number | null;
    result_version_slug: string | null;
    active_monitoring_result_version_id: number | null;
    active_monitoring_result_version_slug: string | null;
    active_monitoring_result_origin: string | null;
    alignment_warning_count_total: number;
    notes: string[];
  };
  timelines: HistoryTimeline[];
  overlays: HistoryOverlay[];
  media: HistoryMediaDescriptor[];
  export_capabilities: HistoryExportCapabilities;
  analysis_job_capabilities: {
    create: boolean;
    poll: boolean;
  };
  track_search_capabilities: {
    search: boolean;
    detail: boolean;
  };
  server_time: string;
};

export type HistoryExportCapabilities = {
  snapshot: boolean;
  clip: boolean;
};

export type HistoryExportRequest = {
  export_kind: HistoryExportKind;
  primary_camera_id: number;
  camera_ids: number[];
  anchor_at: string;
  window_start: string;
  window_end: string;
  include_overlays: boolean;
  result_version_id: number | null;
};

export type HistoryExportAsset = {
  file_name: string;
  content_type: string;
  file_size_bytes: number;
  expires_at: string | null;
};

export type HistoryExportAssetPayload = {
  blob: Blob;
  contentType: string;
};

export type HistoryExportJob = {
  id: number;
  export_kind: HistoryExportKind;
  status: HistoryExportStatus;
  failure_reason: string | null;
  asset: HistoryExportAsset | null;
  created_at: string;
  updated_at: string;
};

export type HistoryAnalysisJobCreateRequest = {
  primary_camera_id: number;
  camera_ids: number[];
  anchor_at: string;
  window_start: string;
  window_end: string;
  base_result_version_id: number | null;
  requested_note?: string | null;
};

export type HistoryAnalysisJob = {
  id: number;
  job_type: "offline_reanalysis";
  status: HistoryAnalysisJobStatus;
  primary_camera_id: number;
  camera_ids: number[];
  anchor_at: string;
  window_start: string;
  window_end: string;
  progress_percent: number;
  failure_reason: string | null;
  failure_stage: string | null;
  requested_note: string | null;
  base_result_version_id: number | null;
  target_result_version: {
    id: number;
    slug: string;
    source_type: "realtime" | "offline_reanalysis";
    display_name: string;
  };
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  runs: Array<{
    id: number;
    attempt_number: number;
    worker_id: string;
    status: "processing" | "succeeded" | "failed";
    heartbeat_at: string | null;
    failure_reason: string | null;
    failure_stage: string | null;
    started_at: string | null;
    finished_at: string | null;
  }>;
};

export type HistoryTrackSearchItem = {
  track_key: string;
  camera_id: number;
  stream_session_id: number;
  track_id: number;
  result_version_id: number;
  result_version_slug: string | null;
  start_timestamp: string;
  end_timestamp: string;
  duration_seconds: number;
  observation_count: number;
  state_summary: HistoryTrackSummaryState;
  max_score: number;
};

export type HistoryTrackSearchResponse = {
  items: HistoryTrackSearchItem[];
  total: number;
  coverage_state: HistoryTrackCoverageState;
};

export type HistoryTrackSearchRequest = {
  cameraIds: number[];
  windowStart: string;
  windowEnd: string;
  resultVersionId: number;
  minDurationSeconds: number;
  summaryState?: HistoryTrackSummaryState | null;
  limit: number;
  offset: number;
};

export type HistoryTrackDetail = {
  track_key: string;
  camera_id: number;
  camera_display_name: string;
  stream_session_id: number;
  track_id: number;
  result_version_id: number;
  result_version_slug: string | null;
  start_timestamp: string;
  end_timestamp: string;
  duration_seconds: number;
  observation_count: number;
  state_summary: HistoryTrackSummaryState;
  trajectory_summary: {
    dominant_state: HistoryTrackSummaryState;
    start_anchor: [number, number];
    end_anchor: [number, number];
  };
  representative_frames: Array<{
    frame_index: number;
    absolute_timestamp: string;
    bbox: [number, number, number, number];
    score: number;
    alignment_status: "aligned" | "unaligned";
    preview_image_url: string;
  }>;
  history_handoff: {
    camera_id: number;
    anchor_at: string;
    anchor_state: "exact" | "clamped";
    result_version_id: number;
    track_key: string;
  };
};
