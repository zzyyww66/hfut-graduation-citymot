export type RegionRule = {
  id: number;
  camera_id: number;
  name: string;
  rule_type: "region" | "line";
  geometry: { points: number[][] };
  status: "active" | "disabled";
  config: Record<string, unknown> | null;
  created_at: string;
  updated_at: string;
};

export type EventCamera = {
  id: number;
  slug: string;
  name: string;
};

export type RegionRuleCreate = {
  camera_id: number;
  name: string;
  rule_type: "region" | "line";
  geometry: { points: number[][] };
  config?: Record<string, unknown> | null;
};

export type RegionRuleUpdate = {
  name?: string;
  status?: "active" | "disabled";
  geometry?: { points: number[][] };
  config?: Record<string, unknown> | null;
};

export type TrackEvent = {
  id: number;
  camera_id: number;
  analysis_result_version_id: number;
  stream_session_id: number;
  rule_id: number;
  rule_name: string | null;
  track_id: number;
  event_type: string;
  occurred_at: string;
  detail: Record<string, unknown> | null;
  created_at: string;
};

export type TrackEventListResponse = {
  events: TrackEvent[];
  total_count: number;
};

export type StatisticsSnapshot = {
  id: number;
  camera_id: number;
  bucket_type: string;
  bucket_start: string;
  bucket_end: string;
  pedestrian_count: number;
  region_entry_count: number;
  line_crossing_count: number;
  dwell_event_count: number;
  total_event_count: number;
  avg_dwell_seconds: number | null;
  computed_at: string;
};

export type TrafficTrendResponse = {
  camera_id: number;
  bucket_type: string;
  snapshots: StatisticsSnapshot[];
};

export type CameraStatisticsSummary = {
  camera_id: number;
  start: string;
  end: string;
  pedestrian_count: number;
  region_entry_count: number;
  line_crossing_count: number;
  dwell_event_count: number;
  total_event_count: number;
  avg_dwell_seconds: number | null;
};

export type RuleEventCount = {
  rule_id: number;
  rule_name: string;
  rule_type: "region" | "line" | string;
  camera_id: number;
  event_count: number;
  region_entry_count: number;
  region_exit_count: number;
  line_crossing_count: number;
  dwell_event_count: number;
  unique_track_count: number;
};

export type RuleEventCountListResponse = {
  items: RuleEventCount[];
};
