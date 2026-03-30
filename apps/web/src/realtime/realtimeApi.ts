import { apiRequest } from "../lib/api";

import type { CameraResultOverlay, ResultIngestStatus } from "./types";

export function listResultStatuses(cameraIds: number[], accessToken: string) {
  const params = new URLSearchParams();

  for (const cameraId of cameraIds) {
    params.append("camera_ids", String(cameraId));
  }

  return apiRequest<ResultIngestStatus[]>(`/results/statuses?${params.toString()}`, {
    accessToken,
  });
}

export function getCameraOverlay(cameraId: number, accessToken: string) {
  return apiRequest<CameraResultOverlay>(`/results/cameras/${cameraId}/overlay`, {
    accessToken,
  });
}
