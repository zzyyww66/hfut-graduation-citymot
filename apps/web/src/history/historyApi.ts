import { ApiError, apiRequest, buildApiUrl } from "../lib/api";

import type {
  HistoryExportAsset,
  HistoryExportAssetPayload,
  HistoryExportJob,
  HistoryExportRequest,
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
  });
}

export function getHistoryExport(accessToken: string, exportJobId: number) {
  return apiRequest<HistoryExportJob>(`/history/exports/${exportJobId}`, {
    accessToken,
  });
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
