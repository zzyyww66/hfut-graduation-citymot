import { apiRequest } from "../lib/api";

import type {
  CameraResultCoverage,
  CameraResultOverlay,
  RealtimeDashboardSnapshot,
  RealtimeFocusState,
  RealtimeFocusUpdate,
  RealtimeOverlay,
  RealtimeOverlayWindow,
  ResultIngestStatus,
} from "./types";

type RequestOptions = {
  signal?: AbortSignal;
};

function buildOverlayQuery(window: RealtimeOverlayWindow): string {
  const params = new URLSearchParams({
    start: window.start,
    end: window.end,
  });

  return params.toString();
}

export function getRealtimeDashboard(
  accessToken: string,
  options: RequestOptions = {},
) {
  return apiRequest<RealtimeDashboardSnapshot>("/realtime/dashboard", {
    accessToken,
    signal: options.signal,
  });
}

export function patchRealtimeFocus(
  accessToken: string,
  payload: RealtimeFocusUpdate,
  options: RequestOptions = {},
) {
  return apiRequest<RealtimeFocusState>("/realtime/focus", {
    accessToken,
    body: payload,
    method: "PATCH",
    signal: options.signal,
  });
}

export function refreshRealtimeOverlay(
  cameraId: number,
  accessToken: string,
  window: RealtimeOverlayWindow,
  options: RequestOptions = {},
) {
  return apiRequest<RealtimeOverlay>(
    `/realtime/cameras/${cameraId}/overlay?${buildOverlayQuery(window)}`,
    {
      accessToken,
      signal: options.signal,
    },
  );
}

export function listResultStatuses(
  cameraIds: number[],
  accessToken: string,
  options: RequestOptions = {},
) {
  const params = new URLSearchParams();

  for (const cameraId of cameraIds) {
    params.append("camera_ids", String(cameraId));
  }

  return apiRequest<ResultIngestStatus[]>(`/results/statuses?${params.toString()}`, {
    accessToken,
    signal: options.signal,
  });
}

export function getCameraOverlay(
  cameraId: number,
  accessToken: string,
  {
    start,
    end,
    resultVersionId,
  }: {
    start: string;
    end: string;
    resultVersionId?: number | null;
  },
  options: RequestOptions = {},
) {
  const params = new URLSearchParams({
    start,
    end,
  });

  if (resultVersionId !== undefined && resultVersionId !== null) {
    params.set("result_version_id", String(resultVersionId));
  }

  return apiRequest<CameraResultOverlay>(
    `/results/cameras/${cameraId}/overlay?${params.toString()}`,
    {
      accessToken,
      signal: options.signal,
    },
  );
}

export function getCameraCoverage(
  cameraId: number,
  accessToken: string,
  {
    start,
    end,
    resultVersionId,
  }: {
    start: string;
    end: string;
    resultVersionId?: number | null;
  },
  options: RequestOptions = {},
) {
  const params = new URLSearchParams({
    start,
    end,
  });

  if (resultVersionId !== undefined && resultVersionId !== null) {
    params.set("result_version_id", String(resultVersionId));
  }

  return apiRequest<CameraResultCoverage>(
    `/results/cameras/${cameraId}/coverage?${params.toString()}`,
    {
      accessToken,
      signal: options.signal,
    },
  );
}
