import { apiRequest } from "../lib/api";

import type {
  Camera,
  CameraCreate,
  CameraUpdate,
  EdgeNode,
  EdgeNodeCreate,
  EdgeNodeUpdate,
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

export function updateEdgeNode(
  edgeNodeId: number,
  payload: EdgeNodeUpdate,
  { accessToken }: DeviceRequestOptions,
) {
  return apiRequest<EdgeNode>(`/devices/edge-nodes/${edgeNodeId}`, {
    method: "PATCH",
    accessToken,
    body: payload,
  });
}

export function deleteEdgeNode(edgeNodeId: number, { accessToken }: DeviceRequestOptions) {
  return apiRequest<null>(`/devices/edge-nodes/${edgeNodeId}`, {
    method: "DELETE",
    accessToken,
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

export function updateCamera(
  cameraId: number,
  payload: CameraUpdate,
  { accessToken }: DeviceRequestOptions,
) {
  return apiRequest<Camera>(`/devices/cameras/${cameraId}`, {
    method: "PATCH",
    accessToken,
    body: payload,
  });
}

export function deleteCamera(cameraId: number, { accessToken }: DeviceRequestOptions) {
  return apiRequest<null>(`/devices/cameras/${cameraId}`, {
    method: "DELETE",
    accessToken,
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
