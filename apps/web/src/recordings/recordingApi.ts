import { apiRequest } from "../lib/api";

import type { CameraRecordingStatus, RecordingQueryResult } from "./types";

type RecordingRequestOptions = {
  accessToken: string;
};

export function listRecordingStatuses(
  cameraIds: number[],
  { accessToken }: RecordingRequestOptions,
) {
  const params = new URLSearchParams();

  for (const cameraId of cameraIds) {
    params.append("camera_ids", String(cameraId));
  }

  return apiRequest<CameraRecordingStatus[]>(`/recordings/statuses?${params.toString()}`, {
    accessToken,
  });
}

export function queryRecordingSegments(
  cameraId: number,
  start: string,
  end: string,
  { accessToken }: RecordingRequestOptions,
) {
  const params = new URLSearchParams({
    camera_id: String(cameraId),
    start,
    end,
  });

  return apiRequest<RecordingQueryResult>(`/recordings/segments?${params.toString()}`, {
    accessToken,
  });
}
