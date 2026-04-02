export type HistoryReplayMode = "single" | "synchronized";
export type HistoryExportKind = "snapshot" | "clip";
export type HistoryExportStatus = "pending" | "processing" | "ready" | "failed";

export type HistoryMediaDescriptor = {
  camera_id: number;
  profile: "primary" | "tile";
  playlist_url: string;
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
  alignment_warning_count_total: number;
  frames: HistoryOverlayFrame[];
};

export type HistoryWorkspaceSnapshot = {
  selection: HistoryWorkspaceSelection;
  available_cameras: HistoryAvailableCamera[];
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
    alignment_warning_count_total: number;
    notes: string[];
  };
  timelines: HistoryTimeline[];
  overlays: HistoryOverlay[];
  media: HistoryMediaDescriptor[];
  export_capabilities: HistoryExportCapabilities;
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
