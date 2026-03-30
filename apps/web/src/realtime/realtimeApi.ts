import { apiRequest } from "../lib/api";

import type {
  CameraResultCoverage,
  CameraResultOverlay,
  ResultIngestStatus,
} from "./types";

export function listResultStatuses(cameraIds: number[], accessToken: string) {
  const params = new URLSearchParams();

  for (const cameraId of cameraIds) {
    params.append("camera_ids", String(cameraId));
  }

  return apiRequest<ResultIngestStatus[]>(`/results/statuses?${params.toString()}`, {
    accessToken,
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
    },
  );
}
