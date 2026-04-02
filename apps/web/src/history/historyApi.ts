import { apiRequest } from "../lib/api";

import type { HistoryWorkspaceSnapshot } from "./types";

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
