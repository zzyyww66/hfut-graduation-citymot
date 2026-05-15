import { ApiError, apiRequest, buildApiUrl, resolveRuntimeUrl } from "../lib/api";

import type {
  HistoryAnalysisJob,
  HistoryAnalysisJobCreateRequest,
  HistoryExportAsset,
  HistoryExportAssetPayload,
  HistoryExportJob,
  HistoryExportRequest,
  HistoryTrackDetail,
  HistoryTrackSearchRequest,
  HistoryTrackSearchResponse,
  HistoryWorkspaceSnapshot,
} from "./types";

type GetHistoryWorkspaceOptions = {
  cameraIds?: number[];
  anchorAt?: string;
  primaryCameraId?: number | null;
  resultVersionId?: number | null;
};

export function getHistoryWorkspace(
  accessToken: string,
  {
    cameraIds,
    anchorAt,
    primaryCameraId,
    resultVersionId,
  }: GetHistoryWorkspaceOptions = {},
) {
  const params = new URLSearchParams();

  if (anchorAt !== undefined) {
    params.set("anchor_at", anchorAt);
  }
  for (const cameraId of cameraIds ?? []) {
    params.append("camera_ids", String(cameraId));
  }
  if (primaryCameraId !== undefined && primaryCameraId !== null) {
    params.set("primary_camera_id", String(primaryCameraId));
  }
  if (resultVersionId !== undefined && resultVersionId !== null) {
    params.set("result_version_id", String(resultVersionId));
  }

  const query = params.toString();
  const path = query.length === 0 ? "/history/workspace" : `/history/workspace?${query}`;

  return apiRequest<HistoryWorkspaceSnapshot>(path, {
    accessToken,
  });
}

export function createHistoryExport(
  accessToken: string,
  payload: HistoryExportRequest,
) {
  return apiRequest<HistoryExportJob>("/history/exports", {
    accessToken,
    body: payload,
    method: "POST",
    timeoutMs: 60_000,
  });
}

export function getHistoryExport(accessToken: string, exportJobId: number) {
  return apiRequest<HistoryExportJob>(`/history/exports/${exportJobId}`, {
    accessToken,
    timeoutMs: 180_000,
  });
}

export function createAnalysisJob(
  accessToken: string,
  payload: HistoryAnalysisJobCreateRequest,
) {
  return apiRequest<HistoryAnalysisJob>("/history/analysis-jobs", {
    accessToken,
    body: payload,
    method: "POST",
  });
}

export type TrackerOption = { key: string; label: string };

export function getAvailableTrackers(accessToken: string) {
  return apiRequest<TrackerOption[]>("/history/trackers", { accessToken });
}

export function getAnalysisJob(accessToken: string, jobId: number) {
  return apiRequest<HistoryAnalysisJob>(`/history/analysis-jobs/${jobId}`, {
    accessToken,
  });
}

export function searchHistoryTracks(
  accessToken: string,
  params: HistoryTrackSearchRequest,
) {
  const query = new URLSearchParams();

  for (const cameraId of params.cameraIds) {
    query.append("camera_ids", String(cameraId));
  }
  query.set("window_start", params.windowStart);
  query.set("window_end", params.windowEnd);
  query.set("result_version_id", String(params.resultVersionId));
  if (params.minDurationSeconds > 0) {
    query.set("min_duration_seconds", String(params.minDurationSeconds));
  }
  if (params.summaryState !== undefined && params.summaryState !== null) {
    query.set("summary_state", params.summaryState);
  }
  query.set("limit", String(params.limit));
  query.set("offset", String(params.offset));

  return apiRequest<HistoryTrackSearchResponse>(`/history/tracks/search?${query.toString()}`, {
    accessToken,
  });
}

export function getHistoryTrackDetail(accessToken: string, trackKey: string) {
  return apiRequest<HistoryTrackDetail>(
    `/history/tracks/${encodeURIComponent(trackKey)}`,
    {
      accessToken,
    },
  );
}

export async function fetchHistoryTrackPreviewUrl(
  accessToken: string,
  previewImageUrl: string,
  signal?: AbortSignal,
) {
  const resolvedPreviewUrl = new URL(await resolveRuntimeUrl(previewImageUrl));
  const apiBaseUrl = new URL(await buildApiUrl("/"));
  const apiBasePath = apiBaseUrl.pathname.endsWith("/")
    ? apiBaseUrl.pathname
    : `${apiBaseUrl.pathname}/`;
  const isUnderApiBasePath =
    resolvedPreviewUrl.pathname === apiBasePath.slice(0, -1) ||
    resolvedPreviewUrl.pathname.startsWith(apiBasePath);

  if (resolvedPreviewUrl.origin !== apiBaseUrl.origin || !isUnderApiBasePath) {
    throw new Error(
      "History track preview URL must use the configured API base path.",
    );
  }

  const response = await fetch(resolvedPreviewUrl.toString(), {
    headers: {
      Accept: "image/*",
      Authorization: `Bearer ${accessToken}`,
    },
    signal,
  });

  if (!response.ok) {
    const rawBody = await response.text();
    throw new ApiError(
      response.status,
      getErrorDetail(rawBody, response.statusText || "Request failed"),
    );
  }

  return URL.createObjectURL(await response.blob());
}

function getErrorDetail(rawBody: string, fallback: string) {
  if (rawBody.length === 0) {
    return fallback;
  }

  try {
    const parsedBody = JSON.parse(rawBody) as { detail?: string };
    return typeof parsedBody.detail === "string" ? parsedBody.detail : fallback;
  } catch {
    return fallback;
  }
}

export async function fetchHistoryExportAsset(
  accessToken: string,
  exportJobId: number,
  asset: HistoryExportAsset,
): Promise<HistoryExportAssetPayload> {
  const response = await fetch(await buildApiUrl(`/history/exports/${exportJobId}/asset`), {
    headers: {
      Accept: asset.content_type,
      Authorization: `Bearer ${accessToken}`,
    },
  });

  if (!response.ok) {
    const rawBody = await response.text();
    throw new ApiError(
      response.status,
      getErrorDetail(rawBody, response.statusText || "Request failed"),
    );
  }

  return {
    blob: await response.blob(),
    contentType: response.headers.get("Content-Type") ?? asset.content_type,
  };
}
