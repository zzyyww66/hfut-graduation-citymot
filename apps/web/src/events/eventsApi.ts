import { apiRequest, buildApiUrl } from "../lib/api";
import type {
  CameraStatisticsSummary,
  RegionRule,
  RegionRuleCreate,
  RegionRuleUpdate,
  TrackEventListResponse,
  TrafficTrendResponse,
} from "./types";

type RequestOptions = { accessToken: string };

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

export async function exportTrackEventsCsvUrl(
  params: {
    cameraIds?: number[];
    eventTypes?: string[];
    start?: string;
    end?: string;
  },
  { accessToken }: RequestOptions,
): Promise<string> {
  const parts: string[] = [];
  if (params.cameraIds?.length) {
    for (const id of params.cameraIds) parts.push(`camera_ids=${id}`);
  }
  if (params.eventTypes?.length) {
    for (const t of params.eventTypes) parts.push(`event_types=${t}`);
  }
  if (params.start) parts.push(`start=${encodeURIComponent(params.start)}`);
  if (params.end) parts.push(`end=${encodeURIComponent(params.end)}`);
  const query = parts.length ? `?${parts.join("&")}` : "";
  return buildApiUrl(`/events/track-events/export${query}`);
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
