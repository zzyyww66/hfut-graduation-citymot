import { useEffect, useMemo, useState } from "react";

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

type DevicesPageProps = {
  accessToken: string;
  canManageDevices: boolean;
};

const RUNTIME_REFRESH_INTERVAL_MS = 1000;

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

function upsertStreamSession(
  currentSessions: StreamSession[],
  nextSession: StreamSession,
): StreamSession[] {
  const remainingSessions = currentSessions.filter((session) => session.id !== nextSession.id);
  return [nextSession, ...remainingSessions];
}

export function DevicesPage({ accessToken, canManageDevices }: DevicesPageProps) {
  const [edgeNodes, setEdgeNodes] = useState<EdgeNode[]>([]);
  const [cameras, setCameras] = useState<Camera[]>([]);
  const [streamSessions, setStreamSessions] = useState<StreamSession[]>([]);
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
  const controlsDisabled = isLoading;
  const mutationControlsDisabled = controlsDisabled || !canManageDevices;

  async function loadSnapshot() {
    setPageError(null);

    try {
      const [nextEdgeNodes, nextCameras, nextStreamSessions] = await Promise.all([
        listEdgeNodes({ accessToken }),
        listCameras({ accessToken }),
        listStreamSessions({ accessToken }),
      ]);
      setEdgeNodes(nextEdgeNodes.sort(compareByName));
      setCameras(nextCameras.sort(compareByName));
      setStreamSessions(nextStreamSessions);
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
      if (!entries.has(session.camera_id)) {
        entries.set(session.camera_id, session);
      }
    }

    return entries;
  }, [streamSessions]);

  const runningSessions = streamSessions.filter((session) => session.stopped_at === null);
  const healthySessions = runningSessions.filter(
    (session) => session.health_state === "healthy",
  );
  const degradedSessions = runningSessions.filter(
    (session) => session.health_state !== "healthy",
  );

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
      await deleteCamera(camera.id, { accessToken });
      setCameras((current) => current.filter((item) => item.id !== camera.id));
      setStreamSessions((current) =>
        current.filter((session) => session.camera_id !== camera.id),
      );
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
      </div>
    </section>
  );
}
