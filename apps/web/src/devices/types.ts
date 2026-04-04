export type EdgeNodeType = "simulated_edge" | "single_machine" | "remote_edge";

export type SourceType = "file" | "simulated_edge" | "rtsp";

export type SessionStatus =
  | "idle"
  | "starting"
  | "running"
  | "degraded"
  | "stopped"
  | "failed";

export type StreamSessionAnalysisState =
  | "ready_with_overlay"
  | "starting_analysis"
  | "video_only_degraded"
  | "stopped";

export type EdgeNode = {
  id: number;
  slug: string;
  name: string;
  node_type: EdgeNodeType;
  description: string | null;
  created_at: string;
};

export type EdgeNodeCreate = {
  slug: string;
  name: string;
  node_type: EdgeNodeType;
  description?: string;
};

export type EdgeNodeUpdate = {
  name?: string;
  node_type?: EdgeNodeType;
  description?: string | null;
};

export type Camera = {
  id: number;
  slug: string;
  name: string;
  edge_node_id: number | null;
  source_type: SourceType;
  source_uri: string;
  status: string;
  last_error: string | null;
  config: Record<string, unknown> | null;
  created_at: string;
};

export type CameraCreate = {
  slug: string;
  name: string;
  edge_node_id: number | null;
  source_type: SourceType;
  source_uri: string;
  config?: Record<string, unknown> | null;
};

export type CameraUpdate = {
  name?: string;
  edge_node_id?: number | null;
  source_type?: SourceType;
  source_uri?: string;
  config?: Record<string, unknown> | null;
};

export type StreamSession = {
  id: number;
  camera_id: number;
  status: SessionStatus;
  health_state: string;
  reconnect_attempts: number;
  reconnect_backoff_seconds: number;
  normalized_source: Record<string, unknown>;
  last_error: string | null;
  analysis_state: StreamSessionAnalysisState;
  analysis_origin: string | null;
  active_result_version_id: number | null;
  active_analysis_job_id: number | null;
  analysis_failure_stage: string | null;
  analysis_failure_reason: string | null;
  started_at: string;
  last_heartbeat_at: string | null;
  stopped_at: string | null;
};
