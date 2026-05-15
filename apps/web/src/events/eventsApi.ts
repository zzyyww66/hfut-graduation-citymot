import { apiFetch, apiRequest } from "../lib/api";
import type {
  EventCamera,
  CameraStatisticsSummary,
  RegionRule,
  RegionRuleCreate,
  RegionRuleUpdate,
  RuleEventCountListResponse,
  TrackEventListResponse,
  TrafficTrendResponse,
} from "./types";

type RequestOptions = { accessToken: string };
const RULE_SAVE_TIMEOUT_MS = 120_000;

export function listEventCameras({ accessToken }: RequestOptions): Promise<EventCamera[]> {
  return apiRequest<EventCamera[]>("/events/cameras", { accessToken });
}

export function listRegionRules(
  params: { cameraId?: number },
  { accessToken }: RequestOptions,
): Promise<RegionRule[]> {
  const query = params.cameraId != null ? `?camera_id=${params.cameraId}` : "";
  return apiRequest<RegionRule[]>(`/events/rules${query}`, { accessToken });
}

export function createRegionRule(
  payload: RegionRuleCreate,
  { accessToken }: RequestOptions,
): Promise<RegionRule> {
  return apiRequest<RegionRule>("/events/rules", {
    method: "POST",
    body: payload,
    accessToken,
    timeoutMs: RULE_SAVE_TIMEOUT_MS,
  });
}

export function updateRegionRule(
  ruleId: number,
  payload: RegionRuleUpdate,
  { accessToken }: RequestOptions,
): Promise<RegionRule> {
  return apiRequest<RegionRule>(`/events/rules/${ruleId}`, {
    method: "PATCH",
    body: payload,
    accessToken,
    timeoutMs: RULE_SAVE_TIMEOUT_MS,
  });
}

export function deleteRegionRule(
  ruleId: number,
  { accessToken }: RequestOptions,
): Promise<void> {
  return apiRequest<void>(`/events/rules/${ruleId}`, {
    method: "DELETE",
    accessToken,
  });
}

export function queryTrackEvents(
  params: {
    cameraIds?: number[];
    eventTypes?: string[];
    ruleIds?: number[];
    start?: string;
    end?: string;
    limit?: number;
    offset?: number;
  },
  { accessToken }: RequestOptions,
): Promise<TrackEventListResponse> {
  const parts: string[] = [];
  if (params.cameraIds?.length) {
    for (const id of params.cameraIds) parts.push(`camera_ids=${id}`);
  }
  if (params.eventTypes?.length) {
    for (const t of params.eventTypes) parts.push(`event_types=${t}`);
  }
  if (params.ruleIds?.length) {
    for (const id of params.ruleIds) parts.push(`rule_ids=${id}`);
  }
  if (params.start) parts.push(`start=${encodeURIComponent(params.start)}`);
  if (params.end) parts.push(`end=${encodeURIComponent(params.end)}`);
  if (params.limit != null) parts.push(`limit=${params.limit}`);
  if (params.offset != null) parts.push(`offset=${params.offset}`);
  const query = parts.length ? `?${parts.join("&")}` : "";
  return apiRequest<TrackEventListResponse>(`/events/track-events${query}`, {
    accessToken,
  });
}

function buildTrackEventsExportPath(params: {
  cameraIds?: number[];
  eventTypes?: string[];
  ruleIds?: number[];
  start?: string;
  end?: string;
}): string {
  const parts: string[] = [];
  if (params.cameraIds?.length) {
    for (const id of params.cameraIds) parts.push(`camera_ids=${id}`);
  }
  if (params.eventTypes?.length) {
    for (const t of params.eventTypes) parts.push(`event_types=${t}`);
  }
  if (params.ruleIds?.length) {
    for (const id of params.ruleIds) parts.push(`rule_ids=${id}`);
  }
  if (params.start) parts.push(`start=${encodeURIComponent(params.start)}`);
  if (params.end) parts.push(`end=${encodeURIComponent(params.end)}`);
  const query = parts.length ? `?${parts.join("&")}` : "";
  return `/events/track-events/export${query}`;
}

function fileNameFromContentDisposition(value: string | null): string | null {
  if (value === null) return null;
  const match = /filename="?([^";]+)"?/i.exec(value);
  return match?.[1] ?? null;
}

export async function downloadTrackEventsCsv(
  params: {
    cameraIds?: number[];
    eventTypes?: string[];
    ruleIds?: number[];
    start?: string;
    end?: string;
  },
  { accessToken }: RequestOptions,
): Promise<{ blob: Blob; fileName: string }> {
  const response = await apiFetch(buildTrackEventsExportPath(params), {
    accessToken,
    headers: { Accept: "text/csv" },
    timeoutMs: 60_000,
  });
  return {
    blob: await response.blob(),
    fileName:
      fileNameFromContentDisposition(response.headers.get("Content-Disposition")) ??
      "events.csv",
  };
}

export function getTrafficTrend(
  params: {
    cameraId: number;
    start: string;
    end: string;
    bucketType?: string;
  },
  { accessToken }: RequestOptions,
): Promise<TrafficTrendResponse> {
  const bt = params.bucketType ?? "hourly";
  const query = `?camera_id=${params.cameraId}&start=${encodeURIComponent(params.start)}&end=${encodeURIComponent(params.end)}&bucket_type=${bt}`;
  return apiRequest<TrafficTrendResponse>(`/events/statistics/trend${query}`, {
    accessToken,
  });
}

export type HeatmapResponse = { camera_id: number; grid: number[][] };
export type TrajectoryPoint = { x: number; y: number };
export type TrajectoriesResponse = { camera_id: number; trajectories: TrajectoryPoint[][] };

export function getHeatmap(
  params: { cameraId: number; start: string; end: string },
  { accessToken }: RequestOptions,
): Promise<HeatmapResponse> {
  const query = `?camera_id=${params.cameraId}&start=${encodeURIComponent(params.start)}&end=${encodeURIComponent(params.end)}`;
  return apiRequest<HeatmapResponse>(`/events/statistics/heatmap${query}`, { accessToken });
}

export function getTrajectories(
  params: { cameraId: number; start: string; end: string; limit?: number },
  { accessToken }: RequestOptions,
): Promise<TrajectoriesResponse> {
  const limit = params.limit ?? 50;
  const query = `?camera_id=${params.cameraId}&start=${encodeURIComponent(params.start)}&end=${encodeURIComponent(params.end)}&limit=${limit}`;
  return apiRequest<TrajectoriesResponse>(`/events/statistics/trajectories${query}`, { accessToken });
}



export function getCameraStatisticsSummary(
  params: { cameraId: number; start: string; end: string },
  { accessToken }: RequestOptions,
): Promise<CameraStatisticsSummary> {
  const query = `?camera_id=${params.cameraId}&start=${encodeURIComponent(params.start)}&end=${encodeURIComponent(params.end)}`;
  return apiRequest<CameraStatisticsSummary>(
    `/events/statistics/summary${query}`,
    { accessToken },
  );
}

export function getRuleEventCounts(
  params: { cameraIds?: number[]; start?: string; end?: string },
  { accessToken }: RequestOptions,
): Promise<RuleEventCountListResponse> {
  const parts: string[] = [];
  if (params.cameraIds?.length) {
    for (const id of params.cameraIds) parts.push(`camera_ids=${id}`);
  }
  if (params.start) parts.push(`start=${encodeURIComponent(params.start)}`);
  if (params.end) parts.push(`end=${encodeURIComponent(params.end)}`);
  const query = parts.length ? `?${parts.join("&")}` : "";
  return apiRequest<RuleEventCountListResponse>(
    `/events/statistics/rules${query}`,
    { accessToken },
  );
}
