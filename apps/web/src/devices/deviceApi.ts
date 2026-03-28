import { apiRequest } from "../lib/api";

import type {
  Camera,
  CameraCreate,
  EdgeNode,
  EdgeNodeCreate,
  StreamSession,
} from "./types";

type DeviceRequestOptions = {
  accessToken: string;
};

export function listEdgeNodes({ accessToken }: DeviceRequestOptions) {
  return apiRequest<EdgeNode[]>("/devices/edge-nodes", { accessToken });
}

export function createEdgeNode(
  payload: EdgeNodeCreate,
  { accessToken }: DeviceRequestOptions,
) {
  return apiRequest<EdgeNode>("/devices/edge-nodes", {
    method: "POST",
    accessToken,
    body: payload,
  });
}

export function listCameras({ accessToken }: DeviceRequestOptions) {
  return apiRequest<Camera[]>("/devices/cameras", { accessToken });
}

export function createCamera(payload: CameraCreate, { accessToken }: DeviceRequestOptions) {
  return apiRequest<Camera>("/devices/cameras", {
    method: "POST",
    accessToken,
    body: payload,
  });
}

export function listStreamSessions({ accessToken }: DeviceRequestOptions) {
  return apiRequest<StreamSession[]>("/devices/stream-sessions", { accessToken });
}

export function startCameraSession(cameraId: number, { accessToken }: DeviceRequestOptions) {
  return apiRequest<StreamSession>(`/devices/cameras/${cameraId}/start`, {
    method: "POST",
    accessToken,
  });
}

export function stopCameraSession(cameraId: number, { accessToken }: DeviceRequestOptions) {
  return apiRequest<StreamSession>(`/devices/cameras/${cameraId}/stop`, {
    method: "POST",
    accessToken,
  });
}
