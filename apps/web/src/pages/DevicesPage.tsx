import { useEffect, useMemo, useRef, useState } from "react";

import {
  createCamera,
  createEdgeNode,
  deleteCamera,
  deleteEdgeNode,
  listCameras,
  listEdgeNodes,
  listStreamSessions,
  startCameraSession,
  stopCameraSession,
  updateCamera,
  updateEdgeNode,
} from "../devices/deviceApi";
import { listRecordingStatuses, queryRecordingSegments } from "../recordings/recordingApi";
import type {
  Camera,
  CameraCreate,
  CameraUpdate,
  EdgeNode,
  EdgeNodeCreate,
  EdgeNodeType,
  EdgeNodeUpdate,
  SourceType,
  StreamSession,
} from "../devices/types";
import type {
  CameraRecordingStatus,
  RecordingGap,
  RecordingSegment,
} from "../recordings/types";
import {
  findDemoDatasetChannel,
  getDemoDatasetDiagnostics,
} from "../system/demoDatasetApi";
import type { DemoDatasetDiagnostics } from "../system/demoDatasetApi";

type DevicesPageProps = {
  accessToken: string;
  canManageDevices: boolean;
};

const RUNTIME_REFRESH_INTERVAL_MS = 1000;
const RECENT_RECORDING_WINDOW_MS = 15 * 60 * 1000;

const EDGE_NODE_TYPE_LABELS: Record<EdgeNodeType, string> = {
  simulated_edge: "Simulated edge",
  single_machine: "Single machine",
  remote_edge: "Remote edge",
};

const SOURCE_TYPE_LABELS: Record<SourceType, string> = {
  file: "File replay",
  simulated_edge: "Simulated edge",
  rtsp: "RTSP",
};

function createEmptyEdgeNodeDraft(): EdgeNodeCreate {
  return {
    slug: "",
    name: "",
    node_type: "single_machine",
    description: "",
  };
}

function createEmptyCameraDraft(): CameraCreate {
  return {
    slug: "",
    name: "",
    edge_node_id: null,
    source_type: "file",
    source_uri: "",
  };
}

function compareByName<T extends { name: string; id: number }>(left: T, right: T) {
  return left.name.localeCompare(right.name) || left.id - right.id;
}

function formatErrorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Request failed.";
}

function normalizeOptionalText(value: string | undefined) {
  const trimmed = value?.trim() ?? "";
  return trimmed.length === 0 ? null : trimmed;
}

function resolveRuntimeSource(
  operationalSession: StreamSession | undefined,
  fallbackSourceUri: string,
) {
  const resolvedUri = operationalSession?.normalized_source["resolved_uri"];
  return typeof resolvedUri === "string" ? resolvedUri : fallbackSourceUri;
}

function formatHeartbeat(value: string | null | undefined) {
  return value ?? "Not started";
}

function formatAnalysisStateLabel(
  value: StreamSession["analysis_state"] | null | undefined,
) {
  switch (value) {
    case "ready_with_overlay":
      return "Overlay ready";
    case "starting_analysis":
      return "Analysis in progress";
    case "video_only_degraded":
      return "Video only degraded";
    case "stopped":
      return "Stopped";
    default:
      return "Unavailable";
  }
}

function formatOptionalStatusText(value: string | null | undefined) {
  if (value === null || value === undefined || value === "") {
    return "None";
  }

  return value.replace(/[_-]+/g, " ");
}

function formatOptionalNumericValue(value: number | null | undefined) {
  if (value === null || value === undefined) {
    return "None";
  }

  return String(value);
}

function upsertStreamSession(
  currentSessions: StreamSession[],
  nextSession: StreamSession,
): StreamSession[] {
  const remainingSessions = currentSessions.filter((session) => session.id !== nextSession.id);
  return [nextSession, ...remainingSessions];
}

function resolveSelectedCameraId(
  currentCameraId: number | null,
  nextCameras: Camera[],
) {
  if (
    currentCameraId !== null &&
    nextCameras.some((camera) => camera.id === currentCameraId)
  ) {
    return currentCameraId;
  }

  return nextCameras[0]?.id ?? null;
}

function parseSessionTimestamp(value: string | null | undefined) {
  if (value === null || value === undefined) {
    return Number.NEGATIVE_INFINITY;
  }

  const parsed = Date.parse(value);
  return Number.isNaN(parsed) ? Number.NEGATIVE_INFINITY : parsed;
}

function getSessionRecencyScore(session: StreamSession) {
  return Math.max(
    parseSessionTimestamp(session.stopped_at),
    parseSessionTimestamp(session.last_heartbeat_at),
    parseSessionTimestamp(session.started_at),
  );
}

function createRecentRecordingQueryRange(anchorTimestamp: string | null | undefined) {
  const endDate = anchorTimestamp ? new Date(anchorTimestamp) : new Date();
  const normalizedEndDate = Number.isNaN(endDate.getTime()) ? new Date() : endDate;
  const startDate = new Date(normalizedEndDate.getTime() - RECENT_RECORDING_WINDOW_MS);

  return {
    start: startDate.toISOString(),
    end: normalizedEndDate.toISOString(),
  };
}

function formatNextExpiry(value: string | null | undefined) {
  return value ? `Next expiry: ${value}` : "Next expiry: none";
}

export function DevicesPage({ accessToken, canManageDevices }: DevicesPageProps) {
  const [edgeNodes, setEdgeNodes] = useState<EdgeNode[]>([]);
  const [cameras, setCameras] = useState<Camera[]>([]);
  const [streamSessions, setStreamSessions] = useState<StreamSession[]>([]);
  const [recordingStatuses, setRecordingStatuses] = useState<CameraRecordingStatus[]>([]);
  const [recordingStatusError, setRecordingStatusError] = useState<string | null>(null);
  const [isRecordingStatusSnapshotLoading, setIsRecordingStatusSnapshotLoading] = useState(false);
  const [isLoading, setIsLoading] = useState(true);
  const [pageError, setPageError] = useState<string | null>(null);
  const [isEdgeNodeSubmitting, setIsEdgeNodeSubmitting] = useState(false);
  const [isCameraSubmitting, setIsCameraSubmitting] = useState(false);
  const [editingEdgeNodeId, setEditingEdgeNodeId] = useState<number | null>(null);
  const [editingCameraId, setEditingCameraId] = useState<number | null>(null);
  const [activeEdgeNodeActionId, setActiveEdgeNodeActionId] = useState<number | null>(null);
  const [activeCameraActionId, setActiveCameraActionId] = useState<number | null>(null);
  const [actionFeedback, setActionFeedback] = useState<string | null>(null);
  const [edgeNodeDraft, setEdgeNodeDraft] = useState<EdgeNodeCreate>(createEmptyEdgeNodeDraft);
  const [cameraDraft, setCameraDraft] = useState<CameraCreate>(createEmptyCameraDraft);
  const [selectedRecordingCameraId, setSelectedRecordingCameraId] = useState<number | null>(null);
  const [recordingQueryStart, setRecordingQueryStart] = useState("");
  const [recordingQueryEnd, setRecordingQueryEnd] = useState("");
  const [recordingSegments, setRecordingSegments] = useState<RecordingSegment[]>([]);
  const [recordingGaps, setRecordingGaps] = useState<RecordingGap[]>([]);
  const [recordingQueryError, setRecordingQueryError] = useState<string | null>(null);
  const [recordingQueryLatestError, setRecordingQueryLatestError] = useState<string | null>(null);
  const [isRecordingQueryLoading, setIsRecordingQueryLoading] = useState(false);
  const [demoDatasetDiagnostics, setDemoDatasetDiagnostics] = useState<DemoDatasetDiagnostics | null>(null);
  const selectedRecordingCameraIdRef = useRef<number | null>(null);
  const autoLoadedRecordingKeyRef = useRef<string | null>(null);
  const recordingStatusRequestIdRef = useRef(0);
  const recordingQueryRequestIdRef = useRef(0);
  const controlsDisabled = isLoading;
  const mutationControlsDisabled = controlsDisabled || !canManageDevices;
  selectedRecordingCameraIdRef.current = selectedRecordingCameraId;

  function invalidateRecordingQueryRequests() {
    recordingQueryRequestIdRef.current += 1;
    setIsRecordingQueryLoading(false);
  }

  function resetRecordingQueryState() {
    invalidateRecordingQueryRequests();
    setRecordingSegments([]);
    setRecordingGaps([]);
    setRecordingQueryError(null);
    setRecordingQueryLatestError(null);
  }

  function syncRecordingSelection(nextCameras: Camera[]) {
    if (nextCameras.length === 0) {
      autoLoadedRecordingKeyRef.current = null;
      selectedRecordingCameraIdRef.current = null;
      setSelectedRecordingCameraId(null);
      setRecordingQueryStart("");
      setRecordingQueryEnd("");
      resetRecordingQueryState();
      return;
    }

    const currentSelectedCameraId = selectedRecordingCameraIdRef.current;
    const nextSelectedCameraId = resolveSelectedCameraId(currentSelectedCameraId, nextCameras);

    if (nextSelectedCameraId !== currentSelectedCameraId) {
      autoLoadedRecordingKeyRef.current = null;
      resetRecordingQueryState();
    }

    selectedRecordingCameraIdRef.current = nextSelectedCameraId;
    setSelectedRecordingCameraId(nextSelectedCameraId);
  }

  async function loadRecordingStatusSnapshot(nextCameras: Camera[]) {
    const requestId = recordingStatusRequestIdRef.current + 1;
    recordingStatusRequestIdRef.current = requestId;

    if (nextCameras.length === 0) {
      if (recordingStatusRequestIdRef.current === requestId) {
        setRecordingStatuses([]);
        setRecordingStatusError(null);
        setIsRecordingStatusSnapshotLoading(false);
      }
      return;
    }

    setIsRecordingStatusSnapshotLoading(true);

    try {
      const nextRecordingStatuses = await listRecordingStatuses(
        nextCameras.map((camera) => camera.id),
        accessToken,
      );
      if (recordingStatusRequestIdRef.current !== requestId) {
        return;
      }
      setRecordingStatuses(nextRecordingStatuses);
      setRecordingStatusError(null);
    } catch (error) {
      if (recordingStatusRequestIdRef.current !== requestId) {
        return;
      }
      setRecordingStatusError(formatErrorMessage(error));
    } finally {
      if (recordingStatusRequestIdRef.current === requestId) {
        setIsRecordingStatusSnapshotLoading(false);
      }
    }
  }

  async function loadRecordingQuery(
    cameraId: number,
    start: string,
    end: string,
  ) {
    const requestId = recordingQueryRequestIdRef.current + 1;
    recordingQueryRequestIdRef.current = requestId;
    setIsRecordingQueryLoading(true);
    setRecordingQueryError(null);

    try {
      const result = await queryRecordingSegments(cameraId, start, end, accessToken);
      if (recordingQueryRequestIdRef.current !== requestId) {
        return;
      }
      setRecordingSegments(result.segments);
      setRecordingGaps(result.gaps);
      setRecordingQueryLatestError(result.status.latest_error);
    } catch (error) {
      if (recordingQueryRequestIdRef.current !== requestId) {
        return;
      }
      setRecordingSegments([]);
      setRecordingGaps([]);
      setRecordingQueryError(formatErrorMessage(error));
      setRecordingQueryLatestError(null);
    } finally {
      if (recordingQueryRequestIdRef.current === requestId) {
        setIsRecordingQueryLoading(false);
      }
    }
  }

  async function loadSnapshot() {
    setPageError(null);
    setRecordingStatusError(null);

    try {
      const [nextEdgeNodes, nextCameras, nextStreamSessions] = await Promise.all([
        listEdgeNodes({ accessToken }),
        listCameras({ accessToken }),
        listStreamSessions({ accessToken }),
      ]);
      setEdgeNodes(nextEdgeNodes.sort(compareByName));
      setCameras(nextCameras.sort(compareByName));
      setStreamSessions(nextStreamSessions);
      syncRecordingSelection(nextCameras);
      void loadRecordingStatusSnapshot(nextCameras);
    } catch (error) {
      setPageError(formatErrorMessage(error));
    } finally {
      setIsLoading(false);
    }
  }

  async function refreshRuntimeSnapshot() {
    try {
      const [nextCameras, nextStreamSessions] = await Promise.all([
        listCameras({ accessToken }),
        listStreamSessions({ accessToken }),
      ]);
      setCameras(nextCameras.sort(compareByName));
      setStreamSessions(nextStreamSessions);
      syncRecordingSelection(nextCameras);
      void loadRecordingStatusSnapshot(nextCameras);
      setPageError(null);
    } catch (error) {
      setPageError(formatErrorMessage(error));
    }
  }

  useEffect(() => {
    setIsLoading(true);
    void loadSnapshot();
  }, [accessToken]);

  useEffect(() => {
    let isCurrent = true;
    setDemoDatasetDiagnostics(null);

    async function loadDemoDatasetDiagnostics() {
      try {
        const nextDiagnostics = await getDemoDatasetDiagnostics(accessToken);
        if (!isCurrent) {
          return;
        }
        setDemoDatasetDiagnostics(nextDiagnostics);
      } catch {
        if (!isCurrent) {
          return;
        }
        setDemoDatasetDiagnostics(null);
      }
    }

    void loadDemoDatasetDiagnostics();

    return () => {
      isCurrent = false;
    };
  }, [accessToken]);

  useEffect(() => {
    if (isLoading) {
      return undefined;
    }

    const intervalId = window.setInterval(() => {
      void refreshRuntimeSnapshot();
    }, RUNTIME_REFRESH_INTERVAL_MS);

    return () => {
      window.clearInterval(intervalId);
    };
  }, [accessToken, isLoading]);

  const edgeNodeNameById = useMemo(
    () =>
      new Map(
        edgeNodes.map((edgeNode) => [edgeNode.id, edgeNode.name] as const),
      ),
    [edgeNodes],
  );

  const currentSessionByCameraId = useMemo(() => {
    const entries = new Map<number, StreamSession>();

    for (const session of streamSessions) {
      const currentSession = entries.get(session.camera_id);
      if (
        currentSession === undefined ||
        getSessionRecencyScore(session) > getSessionRecencyScore(currentSession)
      ) {
        entries.set(session.camera_id, session);
      }
    }

    return entries;
  }, [streamSessions]);

  const recordingStatusByCameraId = useMemo(
    () =>
      new Map(
        recordingStatuses.map((recordingStatus) => [recordingStatus.camera_id, recordingStatus] as const),
      ),
    [recordingStatuses],
  );

  const runningSessions = streamSessions.filter((session) => session.stopped_at === null);
  const healthySessions = runningSessions.filter(
    (session) => session.health_state === "healthy",
  );
  const degradedSessions = runningSessions.filter(
    (session) => session.health_state !== "healthy",
  );
  const selectedRecordingCamera =
    selectedRecordingCameraId === null
      ? undefined
      : cameras.find((camera) => camera.id === selectedRecordingCameraId);
  const selectedRecordingStatus =
    selectedRecordingCameraId === null
      ? undefined
      : recordingStatusByCameraId.get(selectedRecordingCameraId);

  useEffect(() => {
    if (isLoading || selectedRecordingCameraId === null) {
      if (selectedRecordingCameraId === null) {
        autoLoadedRecordingKeyRef.current = null;
      }
      return;
    }

    if (isRecordingStatusSnapshotLoading) {
      return;
    }

    const autoLoadKey = `${accessToken}:${selectedRecordingCameraId}`;
    if (autoLoadedRecordingKeyRef.current === autoLoadKey) {
      return;
    }

    autoLoadedRecordingKeyRef.current = autoLoadKey;
    const recentRange = createRecentRecordingQueryRange(selectedRecordingStatus?.last_finalized_at);
    setRecordingQueryStart(recentRange.start);
    setRecordingQueryEnd(recentRange.end);
    void loadRecordingQuery(selectedRecordingCameraId, recentRange.start, recentRange.end);
  }, [
    accessToken,
    isLoading,
    isRecordingStatusSnapshotLoading,
    selectedRecordingCameraId,
    selectedRecordingStatus?.last_finalized_at,
  ]);

  function resetEdgeNodeDraft() {
    setEditingEdgeNodeId(null);
    setEdgeNodeDraft(createEmptyEdgeNodeDraft());
  }

  function resetCameraDraft() {
    setEditingCameraId(null);
    setCameraDraft(createEmptyCameraDraft());
  }

  function beginEdgeNodeEdit(edgeNode: EdgeNode) {
    setEditingEdgeNodeId(edgeNode.id);
    setActionFeedback(null);
    setEdgeNodeDraft({
      slug: edgeNode.slug,
      name: edgeNode.name,
      node_type: edgeNode.node_type,
      description: edgeNode.description ?? "",
    });
  }

  function beginCameraEdit(camera: Camera) {
    setEditingCameraId(camera.id);
    setActionFeedback(null);
    setCameraDraft({
      slug: camera.slug,
      name: camera.name,
      edge_node_id: camera.edge_node_id,
      source_type: camera.source_type,
      source_uri: camera.source_uri,
      config: camera.config,
    });
  }

  async function handleSubmitEdgeNode() {
    setIsEdgeNodeSubmitting(true);
    setActionFeedback(null);

    const payload: EdgeNodeUpdate = {
      name: edgeNodeDraft.name,
      node_type: edgeNodeDraft.node_type,
      description: normalizeOptionalText(edgeNodeDraft.description),
    };

    try {
      if (editingEdgeNodeId === null) {
        const createdEdgeNode = await createEdgeNode(
          {
            ...edgeNodeDraft,
            description: normalizeOptionalText(edgeNodeDraft.description) ?? undefined,
          },
          { accessToken },
        );
        setEdgeNodes((current) => [...current, createdEdgeNode].sort(compareByName));
        resetEdgeNodeDraft();
        setActionFeedback(`Created edge node ${createdEdgeNode.name}.`);
      } else {
        const updatedEdgeNode = await updateEdgeNode(editingEdgeNodeId, payload, {
          accessToken,
        });
        setEdgeNodes((current) =>
          current
            .map((edgeNode) =>
              edgeNode.id === editingEdgeNodeId ? updatedEdgeNode : edgeNode,
            )
            .sort(compareByName),
        );
        resetEdgeNodeDraft();
        setActionFeedback(`Updated edge node ${updatedEdgeNode.name}.`);
      }
    } catch (error) {
      setActionFeedback(formatErrorMessage(error));
    } finally {
      setIsEdgeNodeSubmitting(false);
    }
  }

  async function handleDeleteEdgeNode(edgeNode: EdgeNode) {
    setActiveEdgeNodeActionId(edgeNode.id);
    setActionFeedback(null);

    try {
      await deleteEdgeNode(edgeNode.id, { accessToken });
      setEdgeNodes((current) => current.filter((item) => item.id !== edgeNode.id));
      setCameras((current) =>
        current.map((camera) =>
          camera.edge_node_id === edgeNode.id ? { ...camera, edge_node_id: null } : camera,
        ),
      );
      setCameraDraft((current) =>
        current.edge_node_id === edgeNode.id ? { ...current, edge_node_id: null } : current,
      );
      if (editingEdgeNodeId === edgeNode.id) {
        resetEdgeNodeDraft();
      }
      setActionFeedback(`Deleted edge node ${edgeNode.name}.`);
    } catch (error) {
      setActionFeedback(formatErrorMessage(error));
    } finally {
      setActiveEdgeNodeActionId(null);
    }
  }

  async function handleSubmitCamera() {
    setIsCameraSubmitting(true);
    setActionFeedback(null);

    const payload: CameraUpdate = {
      name: cameraDraft.name,
      edge_node_id: cameraDraft.edge_node_id,
      source_type: cameraDraft.source_type,
      source_uri: cameraDraft.source_uri,
      config: cameraDraft.config ?? null,
    };

    try {
      if (editingCameraId === null) {
        const createdCamera = await createCamera(cameraDraft, { accessToken });
        setCameras((current) => [...current, createdCamera].sort(compareByName));
        setSelectedRecordingCameraId((current) => current ?? createdCamera.id);
        resetCameraDraft();
        setActionFeedback(`Created camera ${createdCamera.name}.`);
      } else {
        const updatedCamera = await updateCamera(editingCameraId, payload, {
          accessToken,
        });
        setCameras((current) =>
          current
            .map((camera) => (camera.id === editingCameraId ? updatedCamera : camera))
            .sort(compareByName),
        );
        resetCameraDraft();
        setActionFeedback(`Updated camera ${updatedCamera.name}.`);
      }
    } catch (error) {
      setActionFeedback(formatErrorMessage(error));
    } finally {
      setIsCameraSubmitting(false);
    }
  }

  async function handleDeleteCamera(camera: Camera) {
    setActiveCameraActionId(camera.id);
    setActionFeedback(null);

    try {
      const remainingCameras = cameras.filter((item) => item.id !== camera.id);
      await deleteCamera(camera.id, { accessToken });
      setCameras(remainingCameras);
      setStreamSessions((current) =>
        current.filter((session) => session.camera_id !== camera.id),
      );
      setRecordingStatuses((current) =>
        current.filter((recordingStatus) => recordingStatus.camera_id !== camera.id),
      );
      setSelectedRecordingCameraId((current) =>
        current === camera.id ? remainingCameras[0]?.id ?? null : current,
      );
      if (selectedRecordingCameraId === camera.id) {
        resetRecordingQueryState();
      }
      if (editingCameraId === camera.id) {
        resetCameraDraft();
      }
      setActionFeedback(`Deleted camera ${camera.name}.`);
    } catch (error) {
      setActionFeedback(formatErrorMessage(error));
    } finally {
      setActiveCameraActionId(null);
    }
  }

  async function handleStartSession(camera: Camera) {
    setActiveCameraActionId(camera.id);
    setActionFeedback(null);

    try {
      const nextSession = await startCameraSession(camera.id, { accessToken });
      setCameras((current) =>
        current.map((item) =>
          item.id === camera.id
            ? {
                ...item,
                status: nextSession.status,
                last_error: nextSession.last_error,
              }
            : item,
        ),
      );
      setStreamSessions((current) => upsertStreamSession(current, nextSession));
      setActionFeedback(`Started session for ${camera.name}.`);
    } catch (error) {
      setActionFeedback(formatErrorMessage(error));
    } finally {
      setActiveCameraActionId(null);
    }
  }

  async function handleStopSession(camera: Camera) {
    setActiveCameraActionId(camera.id);
    setActionFeedback(null);

    try {
      const nextSession = await stopCameraSession(camera.id, { accessToken });
      setCameras((current) =>
        current.map((item) =>
          item.id === camera.id
            ? {
                ...item,
                status: nextSession.status,
                last_error: nextSession.last_error,
              }
            : item,
        ),
      );
      setStreamSessions((current) => upsertStreamSession(current, nextSession));
      setActionFeedback(`Stopped session for ${camera.name}.`);
    } catch (error) {
      setActionFeedback(formatErrorMessage(error));
    } finally {
      setActiveCameraActionId(null);
    }
  }

  async function handleRecordingQuery() {
    if (
      selectedRecordingCameraId === null ||
      recordingQueryStart.trim().length === 0 ||
      recordingQueryEnd.trim().length === 0
    ) {
      return;
    }

    await loadRecordingQuery(
      selectedRecordingCameraId,
      recordingQueryStart.trim(),
      recordingQueryEnd.trim(),
    );
  }

  return (
    <section className="page devices-page">
      <div className="page__lead">
        <div>
          <p className="page__eyebrow">Phase 3</p>
          <h2 className="page__title">Device Management</h2>
          <p className="page__description">Phase 3 device operations</p>
        </div>
        <code className="page__route">/devices</code>
      </div>

      <div className="devices-summary" aria-label="Device summary">
        <div className="devices-summary__item">
          <span className="devices-summary__label">Edge nodes</span>
          <strong className="devices-summary__value">{edgeNodes.length}</strong>
        </div>
        <div className="devices-summary__item">
          <span className="devices-summary__label">Cameras</span>
          <strong className="devices-summary__value">{cameras.length}</strong>
        </div>
        <div className="devices-summary__item">
          <span className="devices-summary__label">Running streams</span>
          <strong className="devices-summary__value">{runningSessions.length}</strong>
        </div>
        <div className="devices-summary__item">
          <span className="devices-summary__label">Healthy streams</span>
          <strong className="devices-summary__value">{healthySessions.length}</strong>
        </div>
        <div className="devices-summary__item">
          <span className="devices-summary__label">Needs attention</span>
          <strong className="devices-summary__value">{degradedSessions.length}</strong>
        </div>
      </div>

      {pageError ? <p className="devices-feedback devices-feedback--error">{pageError}</p> : null}
      {actionFeedback ? (
        <p className="devices-feedback devices-feedback--info">{actionFeedback}</p>
      ) : null}
      {!canManageDevices ? (
        <p className="devices-feedback devices-feedback--info">
          Read-only access
        </p>
      ) : null}

      <div className="devices-layout">
        <section className="devices-panel">
          <div className="devices-panel__heading">
            <div>
              <p className="devices-panel__eyebrow">Registry</p>
              <h3>Edge nodes</h3>
            </div>
            <span className="devices-panel__meta">Define ingest locations</span>
          </div>

          <div className="devices-form">
            <label className="devices-field">
              <span>Edge node slug</span>
              <input
                className="devices-input"
                disabled={
                  mutationControlsDisabled || isEdgeNodeSubmitting || editingEdgeNodeId !== null
                }
                value={edgeNodeDraft.slug}
                onChange={(event) =>
                  setEdgeNodeDraft((current) => ({
                    ...current,
                    slug: event.target.value,
                  }))
                }
              />
            </label>
            <label className="devices-field">
              <span>Edge node name</span>
              <input
                className="devices-input"
                disabled={mutationControlsDisabled || isEdgeNodeSubmitting}
                value={edgeNodeDraft.name}
                onChange={(event) =>
                  setEdgeNodeDraft((current) => ({
                    ...current,
                    name: event.target.value,
                  }))
                }
              />
            </label>
            <label className="devices-field">
              <span>Node type</span>
              <select
                className="devices-input"
                disabled={mutationControlsDisabled || isEdgeNodeSubmitting}
                value={edgeNodeDraft.node_type}
                onChange={(event) =>
                  setEdgeNodeDraft((current) => ({
                    ...current,
                    node_type: event.target.value as EdgeNodeType,
                  }))
                }
              >
                {Object.entries(EDGE_NODE_TYPE_LABELS).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <label className="devices-field">
              <span>Edge node description</span>
              <input
                className="devices-input"
                disabled={mutationControlsDisabled || isEdgeNodeSubmitting}
                value={edgeNodeDraft.description ?? ""}
                onChange={(event) =>
                  setEdgeNodeDraft((current) => ({
                    ...current,
                    description: event.target.value,
                  }))
                }
              />
            </label>
            <div className="devices-actions">
              <button
                className="session-button"
                type="button"
                disabled={
                  controlsDisabled ||
                  !canManageDevices ||
                  isEdgeNodeSubmitting ||
                  edgeNodeDraft.slug.trim().length === 0 ||
                  edgeNodeDraft.name.trim().length === 0
                }
                onClick={() => {
                  void handleSubmitEdgeNode();
                }}
              >
                {isEdgeNodeSubmitting
                  ? editingEdgeNodeId === null
                    ? "Creating edge node..."
                    : "Saving edge node..."
                  : editingEdgeNodeId === null
                    ? "Create edge node"
                    : "Save edge node"}
              </button>
              {editingEdgeNodeId !== null ? (
                <button
                  className="session-button session-button--secondary"
                  type="button"
                  disabled={mutationControlsDisabled || isEdgeNodeSubmitting}
                  onClick={resetEdgeNodeDraft}
                >
                  Cancel edge node edit
                </button>
              ) : null}
            </div>
          </div>

          <ul className="devices-list">
            {edgeNodes.map((edgeNode) => {
              const isRowActionPending = activeEdgeNodeActionId === edgeNode.id;

              return (
                <li key={edgeNode.id} className="devices-list__item">
                  <div>
                    <strong>{edgeNode.name}</strong>
                    <p className="devices-list__meta">
                      {EDGE_NODE_TYPE_LABELS[edgeNode.node_type]}
                    </p>
                    {edgeNode.description ? (
                      <p className="devices-list__meta">{edgeNode.description}</p>
                    ) : null}
                  </div>
                  <div className="devices-actions">
                    <span className="devices-chip devices-chip--neutral">{edgeNode.slug}</span>
                    <button
                      className="session-button session-button--secondary"
                      type="button"
                      disabled={mutationControlsDisabled || isRowActionPending}
                      onClick={() => {
                        beginEdgeNodeEdit(edgeNode);
                      }}
                    >
                      {`Edit edge node ${edgeNode.name}`}
                    </button>
                    <button
                      className="session-button session-button--secondary"
                      type="button"
                      disabled={mutationControlsDisabled || isRowActionPending}
                      onClick={() => {
                        void handleDeleteEdgeNode(edgeNode);
                      }}
                    >
                      {`Delete edge node ${edgeNode.name}`}
                    </button>
                  </div>
                </li>
              );
            })}
            {!isLoading && edgeNodes.length === 0 ? (
              <li className="devices-list__empty">No edge nodes configured yet.</li>
            ) : null}
          </ul>
        </section>

        <section className="devices-panel">
          <div className="devices-panel__heading">
            <div>
              <p className="devices-panel__eyebrow">Ingestion</p>
              <h3>Cameras</h3>
            </div>
            <span className="devices-panel__meta">Map sources to sessions</span>
          </div>

          <div className="devices-form">
            <label className="devices-field">
              <span>Camera slug</span>
              <input
                className="devices-input"
                disabled={mutationControlsDisabled || isCameraSubmitting || editingCameraId !== null}
                value={cameraDraft.slug}
                onChange={(event) =>
                  setCameraDraft((current) => ({
                    ...current,
                    slug: event.target.value,
                  }))
                }
              />
            </label>
            <label className="devices-field">
              <span>Camera name</span>
              <input
                className="devices-input"
                disabled={mutationControlsDisabled || isCameraSubmitting}
                value={cameraDraft.name}
                onChange={(event) =>
                  setCameraDraft((current) => ({
                    ...current,
                    name: event.target.value,
                  }))
                }
              />
            </label>
            <label className="devices-field">
              <span>Assigned edge node</span>
              <select
                className="devices-input"
                disabled={mutationControlsDisabled || isCameraSubmitting}
                value={cameraDraft.edge_node_id === null ? "" : String(cameraDraft.edge_node_id)}
                onChange={(event) =>
                  setCameraDraft((current) => ({
                    ...current,
                    edge_node_id:
                      event.target.value === "" ? null : Number(event.target.value),
                  }))
                }
              >
                <option value="">Unassigned</option>
                {edgeNodes.map((edgeNode) => (
                  <option key={edgeNode.id} value={edgeNode.id}>
                    {edgeNode.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="devices-field">
              <span>Source type</span>
              <select
                className="devices-input"
                disabled={mutationControlsDisabled || isCameraSubmitting}
                value={cameraDraft.source_type}
                onChange={(event) =>
                  setCameraDraft((current) => ({
                    ...current,
                    source_type: event.target.value as SourceType,
                  }))
                }
              >
                {Object.entries(SOURCE_TYPE_LABELS).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <label className="devices-field">
              <span>Source URI</span>
              <input
                className="devices-input"
                disabled={mutationControlsDisabled || isCameraSubmitting}
                value={cameraDraft.source_uri}
                onChange={(event) =>
                  setCameraDraft((current) => ({
                    ...current,
                    source_uri: event.target.value,
                  }))
                }
              />
            </label>
            <div className="devices-actions">
              <button
                className="session-button"
                type="button"
                disabled={
                  controlsDisabled ||
                  !canManageDevices ||
                  isCameraSubmitting ||
                  cameraDraft.slug.trim().length === 0 ||
                  cameraDraft.name.trim().length === 0 ||
                  cameraDraft.source_uri.trim().length === 0
                }
                onClick={() => {
                  void handleSubmitCamera();
                }}
              >
                {isCameraSubmitting
                  ? editingCameraId === null
                    ? "Creating camera..."
                    : "Saving camera..."
                  : editingCameraId === null
                    ? "Create camera"
                    : "Save camera"}
              </button>
              {editingCameraId !== null ? (
                <button
                  className="session-button session-button--secondary"
                  type="button"
                  disabled={mutationControlsDisabled || isCameraSubmitting}
                  onClick={resetCameraDraft}
                >
                  Cancel camera edit
                </button>
              ) : null}
            </div>
          </div>

          <ul className="devices-list">
            {cameras.map((camera) => {
              const currentSession = currentSessionByCameraId.get(camera.id);
              const operationalSession =
                currentSession?.stopped_at === null ? currentSession : undefined;
              const sessionStatus = operationalSession?.status ?? camera.status;
              const healthState = operationalSession?.health_state ?? camera.status;
              const reconnectAttempts = operationalSession?.reconnect_attempts ?? 0;
              const runtimeSource = resolveRuntimeSource(operationalSession, camera.source_uri);
              const lastHeartbeat = formatHeartbeat(operationalSession?.last_heartbeat_at);
              const analysisState = formatAnalysisStateLabel(
                currentSession?.analysis_state,
              );
              const analysisOrigin = formatOptionalStatusText(
                currentSession?.analysis_origin,
              );
              const activeResultVersionId = formatOptionalNumericValue(
                currentSession?.active_result_version_id,
              );
              const activeAnalysisJobId = formatOptionalNumericValue(
                currentSession?.active_analysis_job_id,
              );
              const analysisFailureStage = formatOptionalStatusText(
                currentSession?.analysis_failure_stage,
              );
              const analysisFailureReason = formatOptionalStatusText(
                currentSession?.analysis_failure_reason,
              );
              const demoDatasetChannel = findDemoDatasetChannel(
                demoDatasetDiagnostics,
                camera.slug,
              );
              const replaySourceLabel =
                demoDatasetChannel === null || demoDatasetDiagnostics === null
                  ? null
                  : `Replay dataset ${demoDatasetDiagnostics.dataset_slug}`;
              const edgeNodeName =
                camera.edge_node_id === null
                  ? "Unassigned"
                  : (edgeNodeNameById.get(camera.edge_node_id) ?? `Node ${camera.edge_node_id}`);
              const isRunning = sessionStatus === "running" || sessionStatus === "degraded";
              const isActionPending = activeCameraActionId === camera.id;

              return (
                <li key={camera.id} className="devices-camera">
                  <div className="devices-camera__topline">
                    <div>
                      <strong>{camera.name}</strong>
                      <p className="devices-list__meta">{edgeNodeName}</p>
                    </div>
                    <div className="devices-camera__chips">
                      <span className="devices-chip devices-chip--neutral">{camera.source_type}</span>
                      <span
                        className={
                          isRunning
                            ? "devices-chip devices-chip--active"
                            : "devices-chip devices-chip--neutral"
                        }
                      >
                        {sessionStatus}
                      </span>
                    </div>
                  </div>
                  <dl className="devices-camera__details">
                    <div>
                      <dt>Configured source</dt>
                      <dd>{camera.source_uri}</dd>
                    </div>
                    <div>
                      <dt>Runtime source</dt>
                      <dd>{runtimeSource}</dd>
                    </div>
                    {replaySourceLabel === null ? null : (
                      <div>
                        <dt>Replay source</dt>
                        <dd>{replaySourceLabel}</dd>
                      </div>
                    )}
                    {demoDatasetChannel === null ? null : (
                      <div>
                        <dt>Replay result</dt>
                        <dd>
                          {demoDatasetChannel.result_jsonl_exists
                            ? "JSONL available"
                            : "JSONL missing"}
                        </dd>
                      </div>
                    )}
                    <div>
                      <dt>Health</dt>
                      <dd>{healthState}</dd>
                    </div>
                    <div>
                      <dt>Reconnects</dt>
                      <dd>{reconnectAttempts}</dd>
                    </div>
                    <div>
                      <dt>Last heartbeat</dt>
                      <dd>{lastHeartbeat}</dd>
                    </div>
                    <div>
                      <dt>Analysis</dt>
                      <dd>{analysisState}</dd>
                    </div>
                    <div>
                      <dt>Analysis origin</dt>
                      <dd>{analysisOrigin}</dd>
                    </div>
                    <div>
                      <dt>Active result version</dt>
                      <dd>{activeResultVersionId}</dd>
                    </div>
                    <div>
                      <dt>Active analysis job</dt>
                      <dd>{activeAnalysisJobId}</dd>
                    </div>
                    <div>
                      <dt>Failure stage</dt>
                      <dd>{analysisFailureStage}</dd>
                    </div>
                    <div>
                      <dt>Failure reason</dt>
                      <dd>{analysisFailureReason}</dd>
                    </div>
                  </dl>
                  {camera.last_error ? (
                    <p className="devices-list__alert">{camera.last_error}</p>
                  ) : null}
                  <div className="devices-actions">
                    <button
                      className="session-button session-button--secondary"
                      type="button"
                      disabled={mutationControlsDisabled || isActionPending || isRunning}
                      onClick={() => {
                        beginCameraEdit(camera);
                      }}
                    >
                      {`Edit camera ${camera.name}`}
                    </button>
                    <button
                      className="session-button session-button--secondary"
                      type="button"
                      disabled={mutationControlsDisabled || isActionPending || isRunning}
                      onClick={() => {
                        void handleDeleteCamera(camera);
                      }}
                    >
                      {`Delete camera ${camera.name}`}
                    </button>
                    <button
                      className="session-button"
                      type="button"
                      disabled={mutationControlsDisabled || isActionPending || isRunning}
                      onClick={() => {
                        void handleStartSession(camera);
                      }}
                    >
                      {isActionPending && !isRunning
                        ? "Starting..."
                        : `Start session for ${camera.name}`}
                    </button>
                    <button
                      className="session-button session-button--secondary"
                      type="button"
                      disabled={mutationControlsDisabled || isActionPending || !isRunning}
                      onClick={() => {
                        void handleStopSession(camera);
                      }}
                    >
                      {isActionPending && isRunning
                        ? "Stopping..."
                        : `Stop session for ${camera.name}`}
                    </button>
                  </div>
                </li>
              );
            })}
            {!isLoading && cameras.length === 0 ? (
              <li className="devices-list__empty">No cameras configured yet.</li>
            ) : null}
          </ul>
        </section>

        <section className="devices-panel" aria-labelledby="recording-health-heading">
          <div className="devices-panel__heading">
            <div>
              <p className="devices-panel__eyebrow">Recording</p>
              <h3 id="recording-health-heading">Recording health</h3>
            </div>
            <span className="devices-panel__meta">Inspect indexed coverage</span>
          </div>

          <ul className="devices-list">
            {cameras.map((camera) => {
              const recordingStatus = recordingStatusByCameraId.get(camera.id);
              const isSelected = camera.id === selectedRecordingCameraId;
              const healthState = recordingStatus?.health_state ?? "idle";
              const latestSegmentStatus = recordingStatus?.latest_segment_status;
              const healthChipClass =
                healthState === "recording"
                  ? "devices-chip devices-chip--active"
                  : "devices-chip devices-chip--neutral";
              const segmentChipClass =
                latestSegmentStatus === "finalized" &&
                recordingStatus?.latest_integrity_flag === "ok"
                  ? "devices-chip devices-chip--active"
                  : "devices-chip devices-chip--neutral";

              return (
                <li key={`recording-${camera.id}`} className="devices-list__item">
                  <div>
                    <button
                      className={
                        isSelected
                          ? "session-button"
                          : "session-button session-button--secondary"
                      }
                      type="button"
                      disabled={controlsDisabled}
                      aria-pressed={isSelected}
                      onClick={() => {
                        if (camera.id === selectedRecordingCameraId) {
                          return;
                        }
                        autoLoadedRecordingKeyRef.current = null;
                        setSelectedRecordingCameraId(camera.id);
                        resetRecordingQueryState();
                      }}
                    >
                      {camera.name}
                    </button>
                    <p className="devices-list__meta">
                      {`Retention: ${recordingStatus?.retention_days ?? 0} days`}
                    </p>
                    <p className="devices-list__meta">
                      {formatNextExpiry(recordingStatus?.next_expiry_at)}
                    </p>
                  </div>
                  <div className="devices-actions">
                    <span className={healthChipClass}>{healthState}</span>
                    {latestSegmentStatus ? (
                      <span className={segmentChipClass}>{latestSegmentStatus}</span>
                    ) : null}
                  </div>
                </li>
              );
            })}
            {!isLoading && cameras.length === 0 ? (
              <li className="devices-list__empty">No recording cameras available yet.</li>
            ) : null}
          </ul>

          <div className="devices-form">
            <label className="devices-field">
              <span>Recording query start</span>
              <input
                className="devices-input"
                disabled={
                  controlsDisabled || selectedRecordingCameraId === null || isRecordingQueryLoading
                }
                value={recordingQueryStart}
                onChange={(event) => {
                  invalidateRecordingQueryRequests();
                  setRecordingQueryError(null);
                  setRecordingQueryLatestError(null);
                  setRecordingQueryStart(event.target.value);
                }}
              />
            </label>
            <label className="devices-field">
              <span>Recording query end</span>
              <input
                className="devices-input"
                disabled={
                  controlsDisabled || selectedRecordingCameraId === null || isRecordingQueryLoading
                }
                value={recordingQueryEnd}
                onChange={(event) => {
                  invalidateRecordingQueryRequests();
                  setRecordingQueryError(null);
                  setRecordingQueryLatestError(null);
                  setRecordingQueryEnd(event.target.value);
                }}
              />
            </label>
            <div className="devices-actions">
              <button
                className="session-button"
                type="button"
                disabled={
                  controlsDisabled ||
                  selectedRecordingCameraId === null ||
                  isRecordingQueryLoading ||
                  recordingQueryStart.trim().length === 0 ||
                  recordingQueryEnd.trim().length === 0
                }
                onClick={() => {
                  void handleRecordingQuery();
                }}
              >
                {isRecordingQueryLoading ? "Running recording query..." : "Run recording query"}
              </button>
            </div>
          </div>

          {selectedRecordingCamera ? (
            <>
              <div>
                <strong>{selectedRecordingCamera.name}</strong>
                <p className="devices-list__meta">Selected camera</p>
              </div>
              <dl className="devices-camera__details">
                <div>
                  <dt>Health</dt>
                  <dd>{selectedRecordingStatus?.health_state ?? "idle"}</dd>
                </div>
                <div>
                  <dt>Writer</dt>
                  <dd>{selectedRecordingStatus?.writer_active ? "active" : "idle"}</dd>
                </div>
                <div>
                  <dt>Latest segment</dt>
                  <dd>{selectedRecordingStatus?.latest_segment_status ?? "none"}</dd>
                </div>
                <div>
                  <dt>Integrity</dt>
                  <dd>{selectedRecordingStatus?.latest_integrity_flag ?? "n/a"}</dd>
                </div>
                <div>
                  <dt>Last finalized</dt>
                  <dd>{selectedRecordingStatus?.last_finalized_at ?? "Not finalized"}</dd>
                </div>
                <div>
                  <dt>Next expiry</dt>
                  <dd>{selectedRecordingStatus?.next_expiry_at ?? "none"}</dd>
                </div>
              </dl>
            </>
          ) : null}

          {recordingStatusError ? (
            <p className="devices-list__alert">{recordingStatusError}</p>
          ) : null}
          {recordingQueryError ? (
            <p className="devices-list__alert">{recordingQueryError}</p>
          ) : null}
          {recordingQueryLatestError ? (
            <p className="devices-list__alert">{recordingQueryLatestError}</p>
          ) : null}
          {selectedRecordingStatus?.latest_error ? (
            <p className="devices-list__alert">{selectedRecordingStatus.latest_error}</p>
          ) : null}

          <div>
            <strong>Recent segments</strong>
          </div>
          <ul className="devices-list">
            {recordingSegments.map((segment) => {
              const segmentChipClass =
                segment.status === "finalized" && segment.integrity_flag === "ok"
                  ? "devices-chip devices-chip--active"
                  : "devices-chip devices-chip--neutral";

              return (
                <li key={segment.id} className="devices-camera">
                  <div className="devices-camera__topline">
                    <div>
                      <strong>{`Segment ${segment.segment_index}`}</strong>
                      <p className="devices-list__meta">{segment.local_path}</p>
                    </div>
                    <div className="devices-camera__chips">
                      <span className={segmentChipClass}>{segment.status}</span>
                      <span className="devices-chip devices-chip--neutral">
                        {segment.integrity_flag}
                      </span>
                    </div>
                  </div>
                  <dl className="devices-camera__details">
                    <div>
                      <dt>Start</dt>
                      <dd>{segment.start_timestamp}</dd>
                    </div>
                    <div>
                      <dt>End</dt>
                      <dd>{segment.end_timestamp}</dd>
                    </div>
                    <div>
                      <dt>Frames</dt>
                      <dd>{segment.frame_count}</dd>
                    </div>
                    <div>
                      <dt>Duration</dt>
                      <dd>{`${segment.duration_seconds}s`}</dd>
                    </div>
                    <div>
                      <dt>FPS</dt>
                      <dd>{segment.fps}</dd>
                    </div>
                    <div>
                      <dt>Retention</dt>
                      <dd>{segment.retention_expires_at ?? "Not scheduled"}</dd>
                    </div>
                  </dl>
                  {segment.last_error ? (
                    <p className="devices-list__alert">{segment.last_error}</p>
                  ) : null}
                </li>
              );
            })}
            {!isRecordingQueryLoading && recordingSegments.length === 0 ? (
              <li className="devices-list__empty">No indexed segments for this range.</li>
            ) : null}
          </ul>

          <div>
            <strong>Coverage gaps</strong>
          </div>
          <ul className="devices-list">
            {recordingGaps.map((gap) => (
              <li
                key={`${gap.start_timestamp}:${gap.end_timestamp}:${gap.reason}`}
                className="devices-camera"
              >
                <div className="devices-camera__topline">
                  <div>
                    <strong>{gap.reason}</strong>
                    <p className="devices-list__meta">
                      {`${gap.start_timestamp} to ${gap.end_timestamp}`}
                    </p>
                  </div>
                  <div className="devices-camera__chips">
                    <span className="devices-chip devices-chip--neutral">Gap</span>
                  </div>
                </div>
              </li>
            ))}
            {!isRecordingQueryLoading && recordingGaps.length === 0 ? (
              <li className="devices-list__empty">No explicit gaps for this range.</li>
            ) : null}
          </ul>
        </section>
      </div>
    </section>
  );
}
