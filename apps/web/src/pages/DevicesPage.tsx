import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import {
  Activity,
  Check,
  Cloud,
  Cpu,
  Grid3x3,
  Pause,
  Pencil,
  Play,
  Plus,
  RefreshCw,
  Server,
  Trash2,
  Video,
} from "lucide-react";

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
  SessionStatus,
  SourceType,
  StreamSession,
} from "../devices/types";
import type {
  CameraRecordingStatus,
  RecordingGap,
  RecordingHealthState,
  RecordingSegment,
} from "../recordings/types";
import {
  findDemoDatasetChannel,
  getDemoDatasetDiagnostics,
} from "../system/demoDatasetApi";
import type { DemoDatasetDiagnostics } from "../system/demoDatasetApi";
import {
  Alert,
  Badge,
  Button,
  Card,
  CardBody,
  Drawer,
  EmptyState,
  Field,
  HealthBar,
  HealthTrafficLight,
  IconButton,
  PageHeader,
  RelativeTime,
  Select,
  Skeleton,
  StatusDot,
  Tab,
  TabList,
  TabPanel,
  Tabs,
  TextInput,
  Tooltip,
  type StatusTone,
} from "../ui";

import styles from "./DevicesPage.module.css";

type DevicesPageProps = {
  accessToken: string;
  canManageDevices: boolean;
};

type MatrixCellTone = "healthy" | "running" | "degraded" | "error" | "stopped" | "empty";
type CoverageTone = "healthy" | "degraded" | "error" | "gap" | "empty";
type TabKey = "cameras" | "nodes";
type CoverageRange = "15m" | "1h" | "24h";
type DrawerState =
  | { mode: "closed" }
  | { mode: "camera-detail"; cameraId: number }
  | { mode: "camera-edit"; cameraId: number }
  | { mode: "camera-create" }
  | { mode: "node-edit"; nodeId: number }
  | { mode: "node-create" };

const RUNTIME_REFRESH_INTERVAL_MS = 1000;
const COVERAGE_RANGE_MS: Record<CoverageRange, number> = {
  "15m": 15 * 60 * 1000,
  "1h": 60 * 60 * 1000,
  "24h": 24 * 60 * 60 * 1000,
};
const COVERAGE_SLOT_COUNT: Record<CoverageRange, number> = {
  "15m": 9,
  "1h": 12,
  "24h": 144,
};

const SESSION_STATUS_META: Record<
  SessionStatus | "idle",
  { tone: StatusTone; label: string }
> = {
  running: { tone: "success", label: "运行" },
  starting: { tone: "warning", label: "启动" },
  degraded: { tone: "warning", label: "降级" },
  failed: { tone: "danger", label: "失败" },
  stopped: { tone: "muted", label: "停止" },
  idle: { tone: "muted", label: "空闲" },
};

const EDGE_NODE_ICON: Record<EdgeNodeType, ReactNode> = {
  simulated_edge: <Cpu size={16} strokeWidth={1.8} />,
  remote_edge: <Cloud size={16} strokeWidth={1.8} />,
  single_machine: <Server size={16} strokeWidth={1.8} />,
};

const EDGE_NODE_TYPE_LABELS: Record<EdgeNodeType, string> = {
  simulated_edge: "模拟",
  single_machine: "单机",
  remote_edge: "远程",
};

const SOURCE_TYPE_LABELS: Record<SourceType, string> = {
  file: "文件",
  simulated_edge: "模拟",
  rtsp: "RTSP",
};

const ANALYSIS_STATE_META: Record<
  StreamSession["analysis_state"],
  { tone: StatusTone; label: string }
> = {
  ready_with_overlay: { tone: "success", label: "就绪" },
  starting_analysis: { tone: "warning", label: "启动中" },
  video_only_degraded: { tone: "danger", label: "降级" },
  stopped: { tone: "muted", label: "停止" },
};

const RECORDING_HEALTH_META: Record<
  RecordingHealthState,
  { tone: StatusTone; label: string }
> = {
  recording: { tone: "success", label: "录制" },
  idle: { tone: "muted", label: "空闲" },
  degraded: { tone: "warning", label: "降级" },
  stale: { tone: "warning", label: "陈旧" },
};

// ─── Helpers ────────────────────────────────────────────────────────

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
  return error instanceof Error ? error.message : "请求失败。";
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

function upsertStreamSession(
  currentSessions: StreamSession[],
  nextSession: StreamSession,
): StreamSession[] {
  const remainingSessions = currentSessions.filter((session) => session.id !== nextSession.id);
  return [nextSession, ...remainingSessions];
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

function matrixCellToneFor(session: StreamSession | undefined, camera: Camera): MatrixCellTone {
  if (!session) {
    return camera.status === "running" ? "running" : "stopped";
  }
  if (session.status === "failed") return "error";
  if (session.status === "degraded") return "degraded";
  if (session.status === "running") {
    return session.health_state === "healthy" ? "healthy" : "degraded";
  }
  if (session.status === "starting") return "running";
  return "stopped";
}

function statusToneToBadgeTone(
  tone: StatusTone,
): "neutral" | "primary" | "success" | "warning" | "danger" | "info" {
  if (tone === "muted") return "neutral";
  return tone;
}

function matrixToneLabel(tone: MatrixCellTone): string {
  switch (tone) {
    case "healthy":
      return "健康";
    case "running":
      return "运行";
    case "degraded":
      return "降级";
    case "error":
      return "错误";
    case "stopped":
      return "停止";
    default:
      return "无";
  }
}

function streamSegmentTone(session: StreamSession | undefined, camera: Camera) {
  if (!session) return camera.status === "running" ? "on" : "off";
  if (session.status === "failed") return "error";
  if (session.status === "degraded" || session.status === "starting") return "warn";
  if (session.status === "running")
    return session.health_state === "healthy" ? "on" : "warn";
  return "off";
}

function recordingSegmentTone(
  recordingStatus: CameraRecordingStatus | undefined,
): "on" | "off" | "warn" | "error" {
  if (!recordingStatus) return "off";
  if (recordingStatus.health_state === "recording") return "on";
  if (recordingStatus.health_state === "degraded") return "error";
  if (recordingStatus.health_state === "stale") return "warn";
  return "off";
}

function analysisSegmentTone(
  session: StreamSession | undefined,
): "on" | "off" | "warn" | "error" {
  if (!session) return "off";
  switch (session.analysis_state) {
    case "ready_with_overlay":
      return "on";
    case "starting_analysis":
      return "warn";
    case "video_only_degraded":
      return "error";
    default:
      return "off";
  }
}

function formatCamelLabel(value: string | null | undefined) {
  if (!value) return "—";
  return value.replace(/[_-]+/g, " ");
}

// ─── Coverage helpers ───────────────────────────────────────────────

function segmentHasError(segment: RecordingSegment): boolean {
  if (segment.status === "failed") return true;
  if (segment.integrity_flag === "corrupt" || segment.integrity_flag === "missing_file") {
    return true;
  }
  return false;
}

function segmentIsDegraded(segment: RecordingSegment): boolean {
  if (segmentHasError(segment)) return false;
  return (
    segment.status === "partial" ||
    segment.integrity_flag === "truncated" ||
    segment.status === "expired"
  );
}

function buildCoverageTrack(
  segments: RecordingSegment[],
  gaps: RecordingGap[],
  rangeStartMs: number,
  rangeEndMs: number,
  slotCount: number,
): CoverageTone[] {
  const track: CoverageTone[] = Array.from({ length: slotCount }, () => "empty");
  const rangeMs = rangeEndMs - rangeStartMs;
  if (rangeMs <= 0) return track;
  const slotMs = rangeMs / slotCount;

  function fillRange(startMs: number, endMs: number, tone: CoverageTone) {
    const firstSlot = Math.max(0, Math.floor((startMs - rangeStartMs) / slotMs));
    const lastSlot = Math.min(
      slotCount - 1,
      Math.floor((endMs - rangeStartMs - 1) / slotMs),
    );
    for (let i = firstSlot; i <= lastSlot; i += 1) {
      const current = track[i];
      const nextTone = pickStrongerTone(current, tone);
      track[i] = nextTone;
    }
  }

  for (const segment of segments) {
    const start = Date.parse(segment.start_timestamp);
    const end = Date.parse(segment.end_timestamp);
    if (Number.isNaN(start) || Number.isNaN(end)) continue;
    if (end < rangeStartMs || start > rangeEndMs) continue;
    const clampedStart = Math.max(start, rangeStartMs);
    const clampedEnd = Math.min(end, rangeEndMs);
    const tone: CoverageTone = segmentHasError(segment)
      ? "error"
      : segmentIsDegraded(segment)
        ? "degraded"
        : "healthy";
    fillRange(clampedStart, clampedEnd, tone);
  }

  for (const gap of gaps) {
    const start = Date.parse(gap.start_timestamp);
    const end = Date.parse(gap.end_timestamp);
    if (Number.isNaN(start) || Number.isNaN(end)) continue;
    if (end < rangeStartMs || start > rangeEndMs) continue;
    const clampedStart = Math.max(start, rangeStartMs);
    const clampedEnd = Math.min(end, rangeEndMs);
    const tone: CoverageTone = gap.reason === "degraded_segment" ? "degraded" : "gap";
    fillRange(clampedStart, clampedEnd, tone);
  }

  return track;
}

function pickStrongerTone(current: CoverageTone, next: CoverageTone): CoverageTone {
  const order: CoverageTone[] = ["empty", "gap", "degraded", "healthy", "error"];
  return order.indexOf(next) > order.indexOf(current) ? next : current;
}

function coverageToneLabel(tone: CoverageTone): string {
  switch (tone) {
    case "healthy":
      return "健康";
    case "degraded":
      return "降级";
    case "error":
      return "错误";
    case "gap":
      return "缺失";
    default:
      return "无";
  }
}

// ─── Component ──────────────────────────────────────────────────────

export function DevicesPage({ accessToken, canManageDevices }: DevicesPageProps) {
  const [edgeNodes, setEdgeNodes] = useState<EdgeNode[]>([]);
  const [cameras, setCameras] = useState<Camera[]>([]);
  const [streamSessions, setStreamSessions] = useState<StreamSession[]>([]);
  const [recordingStatuses, setRecordingStatuses] = useState<CameraRecordingStatus[]>([]);
  const [recordingStatusError, setRecordingStatusError] = useState<string | null>(null);
  const [isRecordingStatusSnapshotLoading, setIsRecordingStatusSnapshotLoading] = useState(false);
  const [isLoading, setIsLoading] = useState(true);
  const [pageError, setPageError] = useState<string | null>(null);
  const [actionFeedback, setActionFeedback] = useState<string | null>(null);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [isEdgeNodeSubmitting, setIsEdgeNodeSubmitting] = useState(false);
  const [isCameraSubmitting, setIsCameraSubmitting] = useState(false);
  const [activeCameraActionId, setActiveCameraActionId] = useState<number | null>(null);
  const [activeEdgeNodeActionId, setActiveEdgeNodeActionId] = useState<number | null>(null);
  const [edgeNodeDraft, setEdgeNodeDraft] = useState<EdgeNodeCreate>(createEmptyEdgeNodeDraft);
  const [cameraDraft, setCameraDraft] = useState<CameraCreate>(createEmptyCameraDraft);

  const [activeTab, setActiveTab] = useState<TabKey>("cameras");
  const [drawer, setDrawer] = useState<DrawerState>({ mode: "closed" });
  const [selectedCameraIds, setSelectedCameraIds] = useState<Set<number>>(new Set());

  const [coverageRange, setCoverageRange] = useState<CoverageRange>("24h");
  const [coverageNow, setCoverageNow] = useState<number>(() => Date.now());
  const [coverageRecordsByCamera, setCoverageRecordsByCamera] = useState<
    Map<
      number,
      { segments: RecordingSegment[]; gaps: RecordingGap[]; status: CameraRecordingStatus | null }
    >
  >(new Map());
  const [focusedCoverageCameraId, setFocusedCoverageCameraId] = useState<number | null>(null);
  const [isCoverageLoading, setIsCoverageLoading] = useState(false);
  const [coverageError, setCoverageError] = useState<string | null>(null);

  const [demoDatasetDiagnostics, setDemoDatasetDiagnostics] =
    useState<DemoDatasetDiagnostics | null>(null);

  const recordingStatusRequestIdRef = useRef(0);
  const coverageRequestIdRef = useRef(0);

  const controlsDisabled = isLoading;
  const mutationDisabled = controlsDisabled || !canManageDevices;

  // ─── Data loaders ─────────────────────────────────────────────────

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
      if (recordingStatusRequestIdRef.current !== requestId) return;
      setRecordingStatuses(nextRecordingStatuses);
      setRecordingStatusError(null);
    } catch (error) {
      if (recordingStatusRequestIdRef.current !== requestId) return;
      setRecordingStatusError(formatErrorMessage(error));
    } finally {
      if (recordingStatusRequestIdRef.current === requestId) {
        setIsRecordingStatusSnapshotLoading(false);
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
      void loadRecordingStatusSnapshot(nextCameras);
      setPageError(null);
    } catch (error) {
      setPageError(formatErrorMessage(error));
    }
  }

  async function loadCoverageSegments(camerasToLoad: Camera[], rangeMs: number, nowMs: number) {
    const requestId = coverageRequestIdRef.current + 1;
    coverageRequestIdRef.current = requestId;

    if (camerasToLoad.length === 0) {
      setCoverageRecordsByCamera(new Map());
      setIsCoverageLoading(false);
      return;
    }

    const startIso = new Date(nowMs - rangeMs).toISOString();
    const endIso = new Date(nowMs).toISOString();

    setIsCoverageLoading(true);
    setCoverageError(null);

    try {
      const results = await Promise.all(
        camerasToLoad.map((camera) =>
          queryRecordingSegments(camera.id, startIso, endIso, accessToken)
            .then((result) => ({
              cameraId: camera.id,
              segments: result.segments,
              gaps: result.gaps,
              status: result.status,
            }))
            .catch(() => ({
              cameraId: camera.id,
              segments: [] as RecordingSegment[],
              gaps: [] as RecordingGap[],
              status: null as CameraRecordingStatus | null,
            })),
        ),
      );
      if (coverageRequestIdRef.current !== requestId) return;
      const nextMap = new Map<
        number,
        { segments: RecordingSegment[]; gaps: RecordingGap[]; status: CameraRecordingStatus | null }
      >();
      for (const entry of results) {
        nextMap.set(entry.cameraId, {
          segments: entry.segments,
          gaps: entry.gaps,
          status: entry.status,
        });
      }
      setCoverageRecordsByCamera(nextMap);
    } catch (error) {
      if (coverageRequestIdRef.current !== requestId) return;
      setCoverageError(formatErrorMessage(error));
    } finally {
      if (coverageRequestIdRef.current === requestId) {
        setIsCoverageLoading(false);
      }
    }
  }

  // ─── Lifecycle ────────────────────────────────────────────────────

  useEffect(() => {
    setIsLoading(true);
    void loadSnapshot();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [accessToken]);

  useEffect(() => {
    let isCurrent = true;
    setDemoDatasetDiagnostics(null);
    async function loadDemo() {
      try {
        const next = await getDemoDatasetDiagnostics(accessToken);
        if (!isCurrent) return;
        setDemoDatasetDiagnostics(next);
      } catch {
        if (!isCurrent) return;
        setDemoDatasetDiagnostics(null);
      }
    }
    void loadDemo();
    return () => {
      isCurrent = false;
    };
  }, [accessToken]);

  useEffect(() => {
    if (isLoading) return undefined;
    const intervalId = window.setInterval(() => {
      void refreshRuntimeSnapshot();
    }, RUNTIME_REFRESH_INTERVAL_MS);
    return () => {
      window.clearInterval(intervalId);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [accessToken, isLoading]);

  // Refresh coverage when cameras or range change. Avoid automatic time-anchor
  // updates while the operator is scrolled into this matrix; reflowing all rows
  // every few seconds makes the page appear to jump.
  useEffect(() => {
    if (isLoading) return;
    const rangeMs = COVERAGE_RANGE_MS[coverageRange];
    void loadCoverageSegments(cameras, rangeMs, coverageNow);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cameras.length, coverageRange, isLoading]);

  // ─── Derivations ──────────────────────────────────────────────────

  const edgeNodeById = useMemo(
    () => new Map(edgeNodes.map((node) => [node.id, node] as const)),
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
    () => new Map(recordingStatuses.map((status) => [status.camera_id, status] as const)),
    [recordingStatuses],
  );

  const camerasByEdgeNodeId = useMemo(() => {
    const map = new Map<number | null, Camera[]>();
    for (const camera of cameras) {
      const list = map.get(camera.edge_node_id) ?? [];
      list.push(camera);
      map.set(camera.edge_node_id, list);
    }
    return map;
  }, [cameras]);

  const cameraById = useMemo(
    () => new Map(cameras.map((camera) => [camera.id, camera] as const)),
    [cameras],
  );

  // ─── Handlers ─────────────────────────────────────────────────────

  function openCameraDetail(cameraId: number) {
    setDrawer({ mode: "camera-detail", cameraId });
  }

  function openCameraCreate() {
    setCameraDraft(createEmptyCameraDraft());
    setDrawer({ mode: "camera-create" });
  }

  function openCameraEdit(camera: Camera) {
    setCameraDraft({
      slug: camera.slug,
      name: camera.name,
      edge_node_id: camera.edge_node_id,
      source_type: camera.source_type,
      source_uri: camera.source_uri,
      config: camera.config,
    });
    setDrawer({ mode: "camera-edit", cameraId: camera.id });
  }

  function openNodeCreate() {
    setEdgeNodeDraft(createEmptyEdgeNodeDraft());
    setDrawer({ mode: "node-create" });
  }

  function openNodeEdit(node: EdgeNode) {
    setEdgeNodeDraft({
      slug: node.slug,
      name: node.name,
      node_type: node.node_type,
      description: node.description ?? "",
    });
    setDrawer({ mode: "node-edit", nodeId: node.id });
  }

  function closeDrawer() {
    setDrawer({ mode: "closed" });
  }

  async function handleManualRefresh() {
    setIsRefreshing(true);
    try {
      await refreshRuntimeSnapshot();
      const rangeMs = COVERAGE_RANGE_MS[coverageRange];
      setCoverageNow(Date.now());
      await loadCoverageSegments(cameras, rangeMs, Date.now());
    } finally {
      setIsRefreshing(false);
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
            ? { ...item, status: nextSession.status, last_error: nextSession.last_error }
            : item,
        ),
      );
      setStreamSessions((current) => upsertStreamSession(current, nextSession));
      setActionFeedback(`已启动 ${camera.name}`);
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
            ? { ...item, status: nextSession.status, last_error: nextSession.last_error }
            : item,
        ),
      );
      setStreamSessions((current) => upsertStreamSession(current, nextSession));
      setActionFeedback(`已停止 ${camera.name}`);
    } catch (error) {
      setActionFeedback(formatErrorMessage(error));
    } finally {
      setActiveCameraActionId(null);
    }
  }

  async function handleBulkStart() {
    const targets = cameras.filter((camera) => selectedCameraIds.has(camera.id));
    for (const camera of targets) {
      try {
        const nextSession = await startCameraSession(camera.id, { accessToken });
        setStreamSessions((current) => upsertStreamSession(current, nextSession));
      } catch (error) {
        setActionFeedback(formatErrorMessage(error));
      }
    }
    setActionFeedback(`已批量启动 ${targets.length} 个摄像头`);
  }

  async function handleBulkStop() {
    const targets = cameras.filter((camera) => selectedCameraIds.has(camera.id));
    for (const camera of targets) {
      try {
        const nextSession = await stopCameraSession(camera.id, { accessToken });
        setStreamSessions((current) => upsertStreamSession(current, nextSession));
      } catch (error) {
        setActionFeedback(formatErrorMessage(error));
      }
    }
    setActionFeedback(`已批量停止 ${targets.length} 个摄像头`);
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
      setRecordingStatuses((current) =>
        current.filter((status) => status.camera_id !== camera.id),
      );
      setActionFeedback(`已删除 ${camera.name}`);
      if (drawer.mode === "camera-detail" && drawer.cameraId === camera.id) {
        closeDrawer();
      }
      if (drawer.mode === "camera-edit" && drawer.cameraId === camera.id) {
        closeDrawer();
      }
    } catch (error) {
      setActionFeedback(formatErrorMessage(error));
    } finally {
      setActiveCameraActionId(null);
    }
  }

  async function handleSubmitCamera() {
    setIsCameraSubmitting(true);
    setActionFeedback(null);
    const editingCameraId = drawer.mode === "camera-edit" ? drawer.cameraId : null;
    const payload: CameraUpdate = {
      name: cameraDraft.name,
      edge_node_id: cameraDraft.edge_node_id,
      source_type: cameraDraft.source_type,
      source_uri: cameraDraft.source_uri,
      config: cameraDraft.config ?? null,
    };
    try {
      if (editingCameraId === null) {
        const created = await createCamera(cameraDraft, { accessToken });
        setCameras((current) => [...current, created].sort(compareByName));
        setActionFeedback(`已创建 ${created.name}`);
      } else {
        const updated = await updateCamera(editingCameraId, payload, { accessToken });
        setCameras((current) =>
          current
            .map((item) => (item.id === editingCameraId ? updated : item))
            .sort(compareByName),
        );
        setActionFeedback(`已更新 ${updated.name}`);
      }
      closeDrawer();
    } catch (error) {
      setActionFeedback(formatErrorMessage(error));
    } finally {
      setIsCameraSubmitting(false);
    }
  }

  async function handleSubmitEdgeNode() {
    setIsEdgeNodeSubmitting(true);
    setActionFeedback(null);
    const editingNodeId = drawer.mode === "node-edit" ? drawer.nodeId : null;
    const payload: EdgeNodeUpdate = {
      name: edgeNodeDraft.name,
      node_type: edgeNodeDraft.node_type,
      description: normalizeOptionalText(edgeNodeDraft.description),
    };
    try {
      if (editingNodeId === null) {
        const created = await createEdgeNode(
          {
            ...edgeNodeDraft,
            description: normalizeOptionalText(edgeNodeDraft.description) ?? undefined,
          },
          { accessToken },
        );
        setEdgeNodes((current) => [...current, created].sort(compareByName));
        setActionFeedback(`已创建节点 ${created.name}`);
      } else {
        const updated = await updateEdgeNode(editingNodeId, payload, { accessToken });
        setEdgeNodes((current) =>
          current
            .map((node) => (node.id === editingNodeId ? updated : node))
            .sort(compareByName),
        );
        setActionFeedback(`已更新节点 ${updated.name}`);
      }
      closeDrawer();
    } catch (error) {
      setActionFeedback(formatErrorMessage(error));
    } finally {
      setIsEdgeNodeSubmitting(false);
    }
  }

  async function handleDeleteEdgeNode(node: EdgeNode) {
    setActiveEdgeNodeActionId(node.id);
    setActionFeedback(null);
    try {
      await deleteEdgeNode(node.id, { accessToken });
      setEdgeNodes((current) => current.filter((item) => item.id !== node.id));
      setCameras((current) =>
        current.map((camera) =>
          camera.edge_node_id === node.id ? { ...camera, edge_node_id: null } : camera,
        ),
      );
      setActionFeedback(`已删除节点 ${node.name}`);
      if (drawer.mode === "node-edit" && drawer.nodeId === node.id) {
        closeDrawer();
      }
    } catch (error) {
      setActionFeedback(formatErrorMessage(error));
    } finally {
      setActiveEdgeNodeActionId(null);
    }
  }

  function toggleCameraSelection(cameraId: number) {
    setSelectedCameraIds((prev) => {
      const next = new Set(prev);
      if (next.has(cameraId)) {
        next.delete(cameraId);
      } else {
        next.add(cameraId);
      }
      return next;
    });
  }

  // ─── Render subsections ───────────────────────────────────────────

  const cameraCount = cameras.length;
  const nodeCount = edgeNodes.length;
  const runningCount = streamSessions.filter((s) => s.stopped_at === null).length;

  const pageActions = (
    <div className={styles.headerActions}>
      {canManageDevices ? (
        <Button
          size="sm"
          variant="ghost"
          leftIcon={<Plus size={14} strokeWidth={2} />}
          onClick={openNodeCreate}
          disabled={controlsDisabled}
        >
          新建节点
        </Button>
      ) : null}
      {canManageDevices ? (
        <Button
          size="sm"
          variant="primary"
          leftIcon={<Plus size={14} strokeWidth={2} />}
          onClick={openCameraCreate}
          disabled={controlsDisabled}
        >
          新建摄像头
        </Button>
      ) : null}
      <IconButton
        icon={<RefreshCw size={14} strokeWidth={2} />}
        label="刷新"
        onClick={handleManualRefresh}
        disabled={controlsDisabled || isRefreshing}
      />
    </div>
  );

  // ─── Matrix ────────────────────────────────────────────────────────

  const matrixSection = (
    <Card>
      <CardBody density="compact">
        <div className={styles.cardHead}>
          <div className={styles.cardHeadMeta}>
            <h2 className={styles.cardHeadTitle}>
              <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                <Grid3x3 size={14} strokeWidth={1.8} />
                节点 × 相机矩阵
              </span>
            </h2>
            <span className={styles.cardHeadHint}>
              {nodeCount} 节点 · {cameraCount} 相机 · {runningCount} 运行中
            </span>
          </div>
          <div className={styles.matrixLegend}>
            <span>
              <span className={`${styles.matrixLegendSwatch} ${styles["matrixDot--healthy"]}`} />
              健康
            </span>
            <span>
              <span className={`${styles.matrixLegendSwatch} ${styles["matrixDot--running"]}`} />
              运行
            </span>
            <span>
              <span className={`${styles.matrixLegendSwatch} ${styles["matrixDot--degraded"]}`} />
              降级
            </span>
            <span>
              <span className={`${styles.matrixLegendSwatch} ${styles["matrixDot--error"]}`} />
              错误
            </span>
            <span>
              <span className={`${styles.matrixLegendSwatch} ${styles["matrixDot--stopped"]}`} />
              停止
            </span>
          </div>
        </div>
        <div className={styles.matrixWrap}>
          {cameraCount === 0 ? (
            <EmptyState
              icon={<Grid3x3 size={28} strokeWidth={1.5} />}
              title="暂无摄像头数据"
              hint="注册摄像头后将展示节点矩阵"
            />
          ) : (
            <table className={styles.matrixTable}>
              <thead>
                <tr>
                  <th className={styles.matrixCornerCell}>摄像头 \ 节点</th>
                  {edgeNodes.map((node) => (
                    <th key={node.id} className={styles.matrixNodeHead}>
                      <span className={styles.matrixNodeHeadIcon}>
                        {EDGE_NODE_ICON[node.node_type]}
                        {node.name}
                      </span>
                    </th>
                  ))}
                  <th className={styles.matrixNodeHead}>
                    <span className={styles.matrixNodeHeadIcon}>未分配</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {cameras.map((camera) => {
                  const session = currentSessionByCameraId.get(camera.id);
                  const tone = matrixCellToneFor(session, camera);
                  return (
                    <tr key={camera.id}>
                      <th className={styles.matrixRowHead}>
                        {camera.name}
                        <span className={styles.matrixRowSlug}>{camera.slug}</span>
                      </th>
                      {edgeNodes.map((node) => {
                        const isAssigned = camera.edge_node_id === node.id;
                        const cellTone: MatrixCellTone = isAssigned ? tone : "empty";
                        return (
                          <td key={node.id} className={styles.matrixCell}>
                            <Tooltip
                              label={
                                isAssigned
                                  ? `${camera.name} · ${matrixToneLabel(cellTone)}`
                                  : "未分配到此节点"
                              }
                            >
                              <button
                                type="button"
                                className={`${styles.matrixDot} ${styles[`matrixDot--${cellTone}`]}`}
                                aria-label={`${camera.name} @ ${node.name}: ${matrixToneLabel(cellTone)}`}
                                onClick={() => {
                                  if (!isAssigned) return;
                                  openCameraDetail(camera.id);
                                }}
                                disabled={!isAssigned}
                              />
                            </Tooltip>
                          </td>
                        );
                      })}
                      <td className={styles.matrixCell}>
                        {camera.edge_node_id === null ? (
                          <Tooltip label={`${camera.name} · ${matrixToneLabel(tone)} (未分配)`}>
                            <button
                              type="button"
                              className={`${styles.matrixDot} ${styles[`matrixDot--${tone}`]}`}
                              aria-label={`${camera.name}: ${matrixToneLabel(tone)}`}
                              onClick={() => openCameraDetail(camera.id)}
                            />
                          </Tooltip>
                        ) : (
                          <span className={`${styles.matrixDot} ${styles["matrixDot--empty"]}`} />
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      </CardBody>
    </Card>
  );

  // ─── Cameras Tab Content ──────────────────────────────────────────

  const selectedCameraCount = selectedCameraIds.size;

  const camerasSection = (
    <>
      {selectedCameraCount > 0 ? (
        <div className={styles.bulkBar}>
          <span>已选择 {selectedCameraCount} 个摄像头</span>
          <div className={styles.bulkBarActions}>
            <Button
              size="sm"
              variant="ghost"
              leftIcon={<Play size={14} strokeWidth={2} />}
              onClick={handleBulkStart}
              disabled={mutationDisabled}
            >
              批量启动
            </Button>
            <Button
              size="sm"
              variant="ghost"
              leftIcon={<Pause size={14} strokeWidth={2} />}
              onClick={handleBulkStop}
              disabled={mutationDisabled}
            >
              批量停止
            </Button>
            <Button size="sm" variant="subtle" onClick={() => setSelectedCameraIds(new Set())}>
              清空
            </Button>
          </div>
        </div>
      ) : null}

      <Card>
        <CardBody>
          {isLoading && cameraCount === 0 ? (
            <div className={styles.skeletonGrid}>
              {Array.from({ length: 6 }).map((_, i) => (
                <div key={i} className={styles.skeletonCard}>
                  <Skeleton height={110} radius={6} />
                  <Skeleton height={12} width="70%" />
                  <Skeleton height={10} width="40%" />
                </div>
              ))}
            </div>
          ) : cameraCount === 0 ? (
            <EmptyState
              icon={<Video size={32} strokeWidth={1.5} />}
              title="拖拽视频文件到此注册模拟相机"
              hint="或点击右上角 `新建摄像头`"
              action={
                canManageDevices ? (
                  <Button
                    variant="primary"
                    size="sm"
                    leftIcon={<Plus size={14} strokeWidth={2} />}
                    onClick={openCameraCreate}
                  >
                    新建摄像头
                  </Button>
                ) : null
              }
            />
          ) : (
            <div className={styles.cameraGrid}>
              {cameras.map((camera) => (
                <CameraCard
                  key={camera.id}
                  camera={camera}
                  session={currentSessionByCameraId.get(camera.id)}
                  recording={recordingStatusByCameraId.get(camera.id)}
                  selected={selectedCameraIds.has(camera.id)}
                  onSelect={() => toggleCameraSelection(camera.id)}
                  onOpen={() => openCameraDetail(camera.id)}
                  onStart={() => void handleStartSession(camera)}
                  onStop={() => void handleStopSession(camera)}
                  onEdit={() => openCameraEdit(camera)}
                  onDelete={() => void handleDeleteCamera(camera)}
                  canManage={canManageDevices}
                  actionPending={activeCameraActionId === camera.id}
                />
              ))}
            </div>
          )}
        </CardBody>
      </Card>

      <RecordingCoverageCard
        cameras={cameras}
        coverageRange={coverageRange}
        onRangeChange={(next) => {
          setCoverageRange(next);
          setCoverageNow(Date.now());
        }}
        coverageNow={coverageNow}
        coverageRecordsByCamera={coverageRecordsByCamera}
        focusedCoverageCameraId={focusedCoverageCameraId}
        onFocusCamera={(id) =>
          setFocusedCoverageCameraId((current) => (current === id ? null : id))
        }
        recordingStatusByCameraId={recordingStatusByCameraId}
        isCoverageLoading={isCoverageLoading}
        coverageError={coverageError}
        recordingStatusError={recordingStatusError}
        isRecordingStatusSnapshotLoading={isRecordingStatusSnapshotLoading}
      />
    </>
  );

  // ─── Edge Nodes Tab ───────────────────────────────────────────────

  const nodesSection = (
    <Card>
      <CardBody>
        {isLoading && nodeCount === 0 ? (
          <Skeleton height={120} radius={8} />
        ) : nodeCount === 0 ? (
          <EmptyState
            icon={<Server size={28} strokeWidth={1.5} />}
            title="暂无边缘节点"
            hint="创建节点以承载摄像头"
            action={
              canManageDevices ? (
                <Button
                  variant="primary"
                  size="sm"
                  leftIcon={<Plus size={14} strokeWidth={2} />}
                  onClick={openNodeCreate}
                >
                  新建节点
                </Button>
              ) : null
            }
          />
        ) : (
          <div className={styles.nodeList}>
            {edgeNodes.map((node) => {
              const attached = camerasByEdgeNodeId.get(node.id) ?? [];
              const segments = computeNodeHealthSegments(
                attached,
                currentSessionByCameraId,
              );
              const pending = activeEdgeNodeActionId === node.id;
              return (
                <div key={node.id} className={styles.nodeCard}>
                  <div className={styles.nodeHead}>
                    <div className={styles.nodeHeadMeta}>
                      <div className={styles.nodeIcon}>{EDGE_NODE_ICON[node.node_type]}</div>
                      <div style={{ minWidth: 0 }}>
                        <div className={styles.nodeName}>{node.name}</div>
                        <div className={styles.nodeSlug}>{node.slug}</div>
                        <Badge tone="neutral" variant="soft">
                          {EDGE_NODE_TYPE_LABELS[node.node_type]}
                        </Badge>
                      </div>
                    </div>
                    {canManageDevices ? (
                      <div className={styles.footActions}>
                        <IconButton
                          icon={<Pencil size={14} strokeWidth={1.8} />}
                          label="编辑节点"
                          size="sm"
                          onClick={() => openNodeEdit(node)}
                          disabled={pending}
                        />
                        <IconButton
                          icon={<Trash2 size={14} strokeWidth={1.8} />}
                          label="删除节点"
                          size="sm"
                          variant="danger"
                          onClick={() => void handleDeleteEdgeNode(node)}
                          disabled={pending}
                        />
                      </div>
                    ) : null}
                  </div>
                  {node.description ? (
                    <p className={styles.nodeDesc}>{node.description}</p>
                  ) : null}
                  <div className={styles.nodeFoot}>
                    <span className={styles.nodeCount}>
                      <span className={styles.nodeCountValue}>{attached.length}</span>
                      摄像头
                    </span>
                    <HealthBar
                      className={styles.nodeHealthBar}
                      segments={segments}
                      total={Math.max(attached.length, 1)}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </CardBody>
    </Card>
  );

  // ─── Main render ──────────────────────────────────────────────────

  return (
    <section className={styles.page}>
      <PageHeader
        eyebrow="Devices"
        title="设备管理"
        description="边缘节点 · 摄像头 · 录制"
        actions={pageActions}
      />

      <div className={styles.feedbackRow}>
        {pageError ? (
          <Alert tone="danger" title="加载失败">
            {pageError}
          </Alert>
        ) : null}
        {actionFeedback ? (
          <Alert tone="info" title="操作反馈">
            {actionFeedback}
          </Alert>
        ) : null}
        {!canManageDevices ? <Alert tone="info">只读访问</Alert> : null}
      </div>

      {matrixSection}

      <Tabs>
        <div className={styles.tabsStrip}>
          <TabList variant="line" aria-label="设备视图">
            <Tab
              active={activeTab === "cameras"}
              onSelect={() => setActiveTab("cameras")}
              variant="line"
              count={cameraCount}
              icon={<Video size={14} strokeWidth={1.8} />}
            >
              摄像头网格
            </Tab>
            <Tab
              active={activeTab === "nodes"}
              onSelect={() => setActiveTab("nodes")}
              variant="line"
              count={nodeCount}
              icon={<Server size={14} strokeWidth={1.8} />}
            >
              边缘节点
            </Tab>
          </TabList>
        </div>
        <TabPanel active={activeTab === "cameras"}>
          <div style={{ display: "grid", gap: "var(--sp-4)" }}>{camerasSection}</div>
        </TabPanel>
        <TabPanel active={activeTab === "nodes"}>{nodesSection}</TabPanel>
      </Tabs>

      <DeviceDrawer
        state={drawer}
        onClose={closeDrawer}
        cameraById={cameraById}
        edgeNodes={edgeNodes}
        edgeNodeById={edgeNodeById}
        sessionByCameraId={currentSessionByCameraId}
        recordingStatusByCameraId={recordingStatusByCameraId}
        demoDatasetDiagnostics={demoDatasetDiagnostics}
        canManage={canManageDevices}
        cameraDraft={cameraDraft}
        setCameraDraft={setCameraDraft}
        onSubmitCamera={() => void handleSubmitCamera()}
        isCameraSubmitting={isCameraSubmitting}
        onDeleteCamera={(camera) => void handleDeleteCamera(camera)}
        onStartCamera={(camera) => void handleStartSession(camera)}
        onStopCamera={(camera) => void handleStopSession(camera)}
        edgeNodeDraft={edgeNodeDraft}
        setEdgeNodeDraft={setEdgeNodeDraft}
        onSubmitEdgeNode={() => void handleSubmitEdgeNode()}
        isEdgeNodeSubmitting={isEdgeNodeSubmitting}
        onEditCamera={(camera) => openCameraEdit(camera)}
      />
    </section>
  );
}

// ─── Sub-components ───────────────────────────────────────────────────

type CameraCardProps = {
  camera: Camera;
  session: StreamSession | undefined;
  recording: CameraRecordingStatus | undefined;
  selected: boolean;
  onSelect: () => void;
  onOpen: () => void;
  onStart: () => void;
  onStop: () => void;
  onEdit: () => void;
  onDelete: () => void;
  canManage: boolean;
  actionPending: boolean;
};

function CameraCard({
  camera,
  session,
  recording,
  selected,
  onSelect,
  onOpen,
  onStart,
  onStop,
  onEdit,
  onDelete,
  canManage,
  actionPending,
}: CameraCardProps) {
  const operationalSession = session?.stopped_at === null ? session : undefined;
  const status = operationalSession?.status ?? (camera.status as SessionStatus);
  const badgeMeta = SESSION_STATUS_META[status] ?? SESSION_STATUS_META.idle;
  const isRunning = status === "running" || status === "degraded";
  const reconnectAttempts = operationalSession?.reconnect_attempts ?? 0;

  const analysisMeta = session ? ANALYSIS_STATE_META[session.analysis_state] : null;

  function handleThumbClick(event: React.MouseEvent<HTMLDivElement>) {
    if (event.shiftKey) {
      onSelect();
      return;
    }
    onOpen();
  }

  return (
    <div
      className={[styles.cameraCard, selected && styles["cameraCard--selected"]]
        .filter(Boolean)
        .join(" ")}
    >
      <div className={styles.thumb} onClick={handleThumbClick} role="button" tabIndex={0}>
        <label className={styles.thumbCheckbox} onClick={(e) => e.stopPropagation()}>
          <input
            type="checkbox"
            checked={selected}
            onChange={onSelect}
            aria-label={`选择 ${camera.name}`}
            style={{ position: "absolute", opacity: 0, pointerEvents: "none" }}
          />
          {selected ? <Check size={12} strokeWidth={2.4} /> : null}
        </label>
        <Video size={32} strokeWidth={1.3} className={styles.thumbIcon} />
        <span className={styles.thumbBadge}>
          <Badge tone={statusToneToBadgeTone(badgeMeta.tone)} variant="soft" dot>
            {badgeMeta.label}
          </Badge>
        </span>

        <div className={styles.hud}>
          <span className={styles.hudItem}>
            <Activity size={12} strokeWidth={1.8} />
            {session?.last_heartbeat_at ? (
              <RelativeTime value={session.last_heartbeat_at} />
            ) : (
              "未启动"
            )}
          </span>
          <span className={styles.hudItem}>
            重连 {reconnectAttempts}
          </span>
          {analysisMeta ? (
            <StatusDot tone={analysisMeta.tone} size="sm" label={analysisMeta.label} />
          ) : null}
        </div>
      </div>

      <div className={styles.foot}>
        <div className={styles.footMeta}>
          <div className={styles.footName}>{camera.name}</div>
          <div className={styles.footSlug}>{camera.slug}</div>
          <div style={{ marginTop: 4 }}>
            <HealthTrafficLight
              stream={streamSegmentTone(session, camera)}
              recording={recordingSegmentTone(recording)}
              analysis={analysisSegmentTone(session)}
              compact
            />
          </div>
        </div>
        <div className={styles.footActions}>
          {isRunning ? (
            <IconButton
              icon={<Pause size={14} strokeWidth={1.8} />}
              label={`停止 ${camera.name}`}
              size="sm"
              onClick={onStop}
              disabled={!canManage || actionPending}
            />
          ) : (
            <IconButton
              icon={<Play size={14} strokeWidth={1.8} />}
              label={`启动 ${camera.name}`}
              size="sm"
              variant="primary"
              onClick={onStart}
              disabled={!canManage || actionPending}
            />
          )}
          <IconButton
            icon={<Pencil size={14} strokeWidth={1.8} />}
            label={`编辑 ${camera.name}`}
            size="sm"
            onClick={onEdit}
            disabled={!canManage || isRunning || actionPending}
          />
          {canManage ? (
            <IconButton
              icon={<Trash2 size={14} strokeWidth={1.8} />}
              label={`删除 ${camera.name}`}
              size="sm"
              variant="danger"
              onClick={onDelete}
              disabled={isRunning || actionPending}
            />
          ) : null}
        </div>
      </div>
    </div>
  );
}

function computeNodeHealthSegments(
  attached: Camera[],
  sessionByCameraId: Map<number, StreamSession>,
): Array<{ key: string; value: number; tone: "ok" | "warn" | "err" | "idle"; label?: string }> {
  let ok = 0;
  let warn = 0;
  let err = 0;
  let idle = 0;
  for (const camera of attached) {
    const session = sessionByCameraId.get(camera.id);
    if (!session) {
      idle += 1;
      continue;
    }
    if (session.status === "running" && session.health_state === "healthy") ok += 1;
    else if (session.status === "failed") err += 1;
    else if (session.status === "degraded" || session.status === "starting") warn += 1;
    else idle += 1;
  }
  return [
    { key: "ok", value: ok, tone: "ok", label: "健康" },
    { key: "warn", value: warn, tone: "warn", label: "告警" },
    { key: "err", value: err, tone: "err", label: "错误" },
    { key: "idle", value: idle, tone: "idle", label: "空闲" },
  ];
}

// ─── Recording coverage card ────────────────────────────────────────

type RecordingCoverageCardProps = {
  cameras: Camera[];
  coverageRange: CoverageRange;
  onRangeChange: (next: CoverageRange) => void;
  coverageNow: number;
  coverageRecordsByCamera: Map<
    number,
    { segments: RecordingSegment[]; gaps: RecordingGap[]; status: CameraRecordingStatus | null }
  >;
  focusedCoverageCameraId: number | null;
  onFocusCamera: (cameraId: number) => void;
  recordingStatusByCameraId: Map<number, CameraRecordingStatus>;
  isCoverageLoading: boolean;
  coverageError: string | null;
  recordingStatusError: string | null;
  isRecordingStatusSnapshotLoading: boolean;
};

function RecordingCoverageCard({
  cameras,
  coverageRange,
  onRangeChange,
  coverageNow,
  coverageRecordsByCamera,
  focusedCoverageCameraId,
  onFocusCamera,
  recordingStatusByCameraId,
  isCoverageLoading,
  coverageError,
  recordingStatusError,
  isRecordingStatusSnapshotLoading,
}: RecordingCoverageCardProps) {
  const rangeMs = COVERAGE_RANGE_MS[coverageRange];
  const slotCount = COVERAGE_SLOT_COUNT[coverageRange];
  const rangeStart = coverageNow - rangeMs;
  const rangeEnd = coverageNow;
  const rangeMinutes = Math.round(rangeMs / 60000);

  const focusedRecord =
    focusedCoverageCameraId !== null
      ? coverageRecordsByCamera.get(focusedCoverageCameraId)
      : undefined;
  const focusedCamera =
    focusedCoverageCameraId !== null
      ? cameras.find((c) => c.id === focusedCoverageCameraId)
      : undefined;

  return (
    <Card>
      <CardBody>
        <div className={styles.coverageHead}>
          <div>
            <h2 className={styles.cardHeadTitle}>录制覆盖</h2>
            <div className={styles.cardHeadHint}>
              每格 {Math.round(rangeMs / slotCount / 60000)} 分钟 · 共 {rangeMinutes} 分钟。绿色表示可回放，灰色为缺口，黄色/红色表示异常片段。
            </div>
          </div>
          <div className={styles.presets}>
            {(["15m", "1h", "24h"] as CoverageRange[]).map((key) => (
              <button
                key={key}
                type="button"
                onClick={() => onRangeChange(key)}
                className={[
                  styles.preset,
                  key === coverageRange && styles.presetActive,
                ]
                  .filter(Boolean)
                  .join(" ")}
              >
                {key}
              </button>
            ))}
          </div>
        </div>

        {recordingStatusError ? (
          <Alert tone="warning" title="录制状态错误">
            {recordingStatusError}
          </Alert>
        ) : null}
        {coverageError ? (
          <Alert tone="warning" title="覆盖查询错误">
            {coverageError}
          </Alert>
        ) : null}

        {cameras.length === 0 ? (
          <EmptyState
            icon={<Video size={28} strokeWidth={1.5} />}
            title="暂无录制摄像头"
          />
        ) : (
          <div className={styles.coverageWrap}>
            {isCoverageLoading || isRecordingStatusSnapshotLoading ? (
              <Skeleton height={20 * Math.min(cameras.length, 6)} radius={4} />
            ) : (
              <table className={styles.coverageTable}>
                <tbody>
                  {cameras.map((camera) => {
                    const record = coverageRecordsByCamera.get(camera.id);
                    const status = recordingStatusByCameraId.get(camera.id);
                    const healthMeta = status
                      ? RECORDING_HEALTH_META[status.health_state]
                      : RECORDING_HEALTH_META.idle;
                    const track = record
                      ? buildCoverageTrack(
                          record.segments,
                          record.gaps,
                          rangeStart,
                          rangeEnd,
                          slotCount,
                        )
                      : Array.from({ length: slotCount }, () => "empty" as CoverageTone);
                    const segmentCount = record?.segments.length ?? 0;
                    return (
                      <tr key={camera.id}>
                        <td className={styles.coverageNameCell}>
                          <button
                            type="button"
                            className={styles.coverageNameBtn}
                            aria-pressed={focusedCoverageCameraId === camera.id}
                            onClick={() => onFocusCamera(camera.id)}
                          >
                            <StatusDot tone={healthMeta.tone} size="sm" />{" "}
                            <span
                              style={{
                                fontWeight:
                                  focusedCoverageCameraId === camera.id
                                    ? "var(--fw-semibold)"
                                    : "var(--fw-regular)",
                              }}
                            >
                              {camera.name}
                            </span>
                          </button>
                          <div
                            style={{
                              fontFamily: "var(--font-mono)",
                              fontSize: 10,
                              color: "var(--c-text-4)",
                              marginTop: 2,
                            }}
                          >
                            {camera.slug}
                          </div>
                        </td>
                        <td>
                          <div
                            className={styles.coverageRowTrack}
                            aria-label={`${camera.name} coverage track`}
                          >
                            {track.map((tone, index) => {
                              const slotStart = new Date(
                                rangeStart + (index * rangeMs) / slotCount,
                              ).toISOString();
                              return (
                                <Tooltip
                                  key={index}
                                  label={`${slotStart.slice(11, 16)} · ${coverageToneLabel(tone)}`}
                                >
                                  <span
                                    className={`${styles.coverageCell} ${styles[`coverageCell--${tone}`]}`}
                                  />
                                </Tooltip>
                              );
                            })}
                          </div>
                        </td>
                        <td className={styles.coverageRowStats}>
                          <span style={{ marginRight: 8 }}>{segmentCount} 段</span>
                          <Badge tone={statusToneToBadgeTone(healthMeta.tone)} variant="soft">
                            {healthMeta.label}
                          </Badge>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>
        )}

        {focusedCamera && focusedRecord ? (
          <div className={styles.coverageTimeline}>
            <h3 className={styles.subTitle}>
              最近 {rangeMinutes} 分钟片段 · {focusedCamera.name}
            </h3>
            {focusedRecord.segments.length === 0 && focusedRecord.gaps.length === 0 ? (
              <span className={styles.mutedHint}>该范围内无片段</span>
            ) : (
              <>
                {focusedRecord.segments.map((segment) => {
                  const tone: CoverageTone = segmentHasError(segment)
                    ? "error"
                    : segmentIsDegraded(segment)
                      ? "degraded"
                      : "healthy";
                  return (
                    <div key={`seg-${segment.id}`} className={styles.coverageTimelineRow}>
                      <span className={styles.coverageTimelineRange}>
                        {segment.start_timestamp.slice(11, 19)}
                      </span>
                      <span className={styles.coverageTimelinePath} title={segment.local_path}>
                        {segment.local_path}
                      </span>
                      <span className={styles.coverageTimelineMeta}>
                        <Badge tone={toneToBadgeTone(tone)} variant="soft">
                          {segment.status}
                        </Badge>
                        <span style={{ marginLeft: 8 }}>{segment.duration_seconds}s</span>
                      </span>
                    </div>
                  );
                })}
                {focusedRecord.gaps.map((gap, index) => (
                  <div key={`gap-${index}`} className={styles.coverageTimelineRow}>
                    <span className={styles.coverageTimelineRange}>
                      {gap.start_timestamp.slice(11, 19)}
                    </span>
                    <span className={styles.coverageTimelinePath}>
                      {formatCamelLabel(gap.reason)}
                    </span>
                    <span className={styles.coverageTimelineMeta}>
                      <Badge
                        tone={gap.reason === "degraded_segment" ? "warning" : "neutral"}
                        variant="soft"
                      >
                        缺失
                      </Badge>
                    </span>
                  </div>
                ))}
              </>
            )}
          </div>
        ) : null}
      </CardBody>
    </Card>
  );
}

function toneToBadgeTone(
  tone: CoverageTone,
): "success" | "warning" | "danger" | "neutral" {
  switch (tone) {
    case "healthy":
      return "success";
    case "degraded":
      return "warning";
    case "error":
      return "danger";
    default:
      return "neutral";
  }
}

// ─── Drawer ──────────────────────────────────────────────────────────

type DeviceDrawerProps = {
  state: DrawerState;
  onClose: () => void;
  cameraById: Map<number, Camera>;
  edgeNodes: EdgeNode[];
  edgeNodeById: Map<number, EdgeNode>;
  sessionByCameraId: Map<number, StreamSession>;
  recordingStatusByCameraId: Map<number, CameraRecordingStatus>;
  demoDatasetDiagnostics: DemoDatasetDiagnostics | null;
  canManage: boolean;
  cameraDraft: CameraCreate;
  setCameraDraft: React.Dispatch<React.SetStateAction<CameraCreate>>;
  onSubmitCamera: () => void;
  isCameraSubmitting: boolean;
  onDeleteCamera: (camera: Camera) => void;
  onStartCamera: (camera: Camera) => void;
  onStopCamera: (camera: Camera) => void;
  edgeNodeDraft: EdgeNodeCreate;
  setEdgeNodeDraft: React.Dispatch<React.SetStateAction<EdgeNodeCreate>>;
  onSubmitEdgeNode: () => void;
  isEdgeNodeSubmitting: boolean;
  onEditCamera: (camera: Camera) => void;
};

function DeviceDrawer(props: DeviceDrawerProps) {
  const { state, onClose } = props;
  const open = state.mode !== "closed";

  let title: ReactNode = null;
  let body: ReactNode = null;

  if (state.mode === "camera-detail") {
    const camera = props.cameraById.get(state.cameraId);
    if (camera) {
      title = (
        <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
          <Video size={16} strokeWidth={1.8} />
          {camera.name}
        </span>
      );
      body = (
        <CameraDetailBody
          camera={camera}
          session={props.sessionByCameraId.get(camera.id)}
          recording={props.recordingStatusByCameraId.get(camera.id)}
          edgeNode={camera.edge_node_id !== null ? props.edgeNodeById.get(camera.edge_node_id) ?? null : null}
          demoDataset={props.demoDatasetDiagnostics}
          canManage={props.canManage}
          onClose={onClose}
          onStart={() => props.onStartCamera(camera)}
          onStop={() => props.onStopCamera(camera)}
          onEdit={() => props.onEditCamera(camera)}
          onDelete={() => props.onDeleteCamera(camera)}
        />
      );
    }
  }

  if (state.mode === "camera-edit" || state.mode === "camera-create") {
    const mode: "create" | "edit" = state.mode === "camera-create" ? "create" : "edit";
    title = mode === "create" ? "新建摄像头" : "编辑摄像头";
    body = (
      <CameraFormBody
        mode={mode}
        draft={props.cameraDraft}
        setDraft={props.setCameraDraft}
        edgeNodes={props.edgeNodes}
        onSubmit={props.onSubmitCamera}
        submitting={props.isCameraSubmitting}
        onCancel={onClose}
      />
    );
  }

  if (state.mode === "node-edit" || state.mode === "node-create") {
    const mode: "create" | "edit" = state.mode === "node-create" ? "create" : "edit";
    title = mode === "create" ? "新建边缘节点" : "编辑边缘节点";
    body = (
      <EdgeNodeFormBody
        mode={mode}
        draft={props.edgeNodeDraft}
        setDraft={props.setEdgeNodeDraft}
        onSubmit={props.onSubmitEdgeNode}
        submitting={props.isEdgeNodeSubmitting}
        onCancel={onClose}
      />
    );
  }

  return (
    <Drawer open={open} onClose={onClose} title={title} width={520}>
      {body}
    </Drawer>
  );
}

type CameraDetailBodyProps = {
  camera: Camera;
  session: StreamSession | undefined;
  recording: CameraRecordingStatus | undefined;
  edgeNode: EdgeNode | null;
  demoDataset: DemoDatasetDiagnostics | null;
  canManage: boolean;
  onClose: () => void;
  onStart: () => void;
  onStop: () => void;
  onEdit: () => void;
  onDelete: () => void;
};

function CameraDetailBody({
  camera,
  session,
  recording,
  edgeNode,
  demoDataset,
  canManage,
  onStart,
  onStop,
  onEdit,
  onDelete,
}: CameraDetailBodyProps) {
  const operationalSession = session?.stopped_at === null ? session : undefined;
  const runtimeSource = resolveRuntimeSource(operationalSession, camera.source_uri);
  const analysisMeta = session ? ANALYSIS_STATE_META[session.analysis_state] : null;
  const demoChannel = findDemoDatasetChannel(demoDataset, camera.slug);
  const status = (operationalSession?.status ?? camera.status) as SessionStatus;
  const isRunning = status === "running" || status === "degraded";
  const badgeMeta = SESSION_STATUS_META[status] ?? SESSION_STATUS_META.idle;

  return (
    <div>
      <div className={styles.drawerSection}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
          <Badge tone={statusToneToBadgeTone(badgeMeta.tone)} variant="soft" dot>
            {badgeMeta.label}
          </Badge>
          <span className={styles.footSlug}>{camera.slug}</span>
        </div>
        <div style={{ marginTop: 8 }}>
          <HealthTrafficLight
            stream={streamSegmentTone(session, camera)}
            recording={recordingSegmentTone(recording)}
            analysis={analysisSegmentTone(session)}
          />
        </div>
      </div>

      <div className={styles.drawerSection}>
        <h3 className={styles.drawerSectionTitle}>数据源</h3>
        <div className={styles.drawerRow}>
          <span className={styles.drawerRowLabel}>类型</span>
          <span className={styles.drawerRowValue}>
            <Badge tone="neutral" variant="soft">
              {SOURCE_TYPE_LABELS[camera.source_type]}
            </Badge>
          </span>
        </div>
        <div className={styles.drawerRow}>
          <span className={styles.drawerRowLabel}>配置 URI</span>
          <span className={styles.drawerMono}>{camera.source_uri}</span>
        </div>
        <div className={styles.drawerRow}>
          <span className={styles.drawerRowLabel}>运行时 URI</span>
          <span className={styles.drawerMono}>{runtimeSource}</span>
        </div>
        {demoChannel && demoDataset ? (
          <div className={styles.drawerRow}>
            <span className={styles.drawerRowLabel}>回放数据集</span>
            <span className={styles.drawerMono}>{demoDataset.dataset_slug}</span>
          </div>
        ) : null}
        <div className={styles.drawerRow}>
          <span className={styles.drawerRowLabel}>边缘节点</span>
          <span className={styles.drawerRowValue}>
            {edgeNode ? (
              <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                {EDGE_NODE_ICON[edgeNode.node_type]}
                {edgeNode.name}
              </span>
            ) : (
              <span className={styles.mutedHint}>未分配</span>
            )}
          </span>
        </div>
      </div>

      <div className={styles.drawerSection}>
        <h3 className={styles.drawerSectionTitle}>健康</h3>
        <div className={styles.drawerRow}>
          <span className={styles.drawerRowLabel}>最近心跳</span>
          <span className={styles.drawerRowValue}>
            {operationalSession?.last_heartbeat_at ? (
              <RelativeTime value={operationalSession.last_heartbeat_at} withAbsolute />
            ) : (
              <span className={styles.mutedHint}>未启动</span>
            )}
          </span>
        </div>
        <div className={styles.drawerRow}>
          <span className={styles.drawerRowLabel}>重连次数</span>
          <span className={styles.drawerRowValue}>
            {operationalSession?.reconnect_attempts ?? 0}
          </span>
        </div>
        <div className={styles.drawerRow}>
          <span className={styles.drawerRowLabel}>健康状态</span>
          <span className={styles.drawerRowValue}>
            <Badge
              tone={operationalSession?.health_state === "healthy" ? "success" : "warning"}
              variant="soft"
            >
              {operationalSession?.health_state ?? "未知"}
            </Badge>
          </span>
        </div>
      </div>

      <div className={styles.drawerSection}>
        <h3 className={styles.drawerSectionTitle}>分析</h3>
        <div className={styles.drawerRow}>
          <span className={styles.drawerRowLabel}>状态</span>
          <span className={styles.drawerRowValue}>
            {analysisMeta ? (
              <StatusDot tone={analysisMeta.tone} size="sm" label={analysisMeta.label} />
            ) : (
              <span className={styles.mutedHint}>无</span>
            )}
          </span>
        </div>
        <div className={styles.drawerRow}>
          <span className={styles.drawerRowLabel}>来源</span>
          <span className={styles.drawerRowValue}>
            {session?.analysis_origin ? (
              <Badge tone="info" variant="soft">
                {formatCamelLabel(session.analysis_origin)}
              </Badge>
            ) : (
              <span className={styles.mutedHint}>—</span>
            )}
          </span>
        </div>
        <div className={styles.drawerRow}>
          <span className={styles.drawerRowLabel}>结果版本</span>
          <span className={styles.drawerRowValue}>
            {session?.active_result_version_id ?? <span className={styles.mutedHint}>—</span>}
          </span>
        </div>
        <div className={styles.drawerRow}>
          <span className={styles.drawerRowLabel}>活跃 Job</span>
          <span className={styles.drawerRowValue}>
            {session?.active_analysis_job_id ? (
              <Link to={`/history/jobs/${session.active_analysis_job_id}`}>
                #{session.active_analysis_job_id}
              </Link>
            ) : (
              <span className={styles.mutedHint}>—</span>
            )}
          </span>
        </div>
      </div>

      {(session?.analysis_failure_stage ?? session?.analysis_failure_reason ?? camera.last_error) ? (
        <div className={styles.drawerSection}>
          <h3 className={styles.drawerSectionTitle}>错误</h3>
          {session?.analysis_failure_stage ? (
            <div className={styles.drawerRow}>
              <span className={styles.drawerRowLabel}>失败阶段</span>
              <span className={styles.drawerRowValue}>
                <Badge tone="danger" variant="soft">
                  {formatCamelLabel(session.analysis_failure_stage)}
                </Badge>
              </span>
            </div>
          ) : null}
          {session?.analysis_failure_reason ? (
            <details className={styles.drawerAccordion}>
              <summary className={styles.drawerAccordionSummary}>查看失败原因</summary>
              <div className={styles.drawerAccordionBody}>
                {session.analysis_failure_reason}
              </div>
            </details>
          ) : null}
          {camera.last_error ? (
            <details className={styles.drawerAccordion}>
              <summary className={styles.drawerAccordionSummary}>摄像头最近错误</summary>
              <div className={styles.drawerAccordionBody}>{camera.last_error}</div>
            </details>
          ) : null}
        </div>
      ) : null}

      <div className={styles.drawerSection}>
        <h3 className={styles.drawerSectionTitle}>回放资产</h3>
        {demoChannel ? (
          <>
            <div className={styles.drawerRow}>
              <span className={styles.drawerRowLabel}>JSONL</span>
              <span className={styles.drawerRowValue}>
                {demoChannel.result_jsonl_exists ? (
                  <Badge tone="success" variant="soft">
                    可用
                  </Badge>
                ) : (
                  <Badge tone="warning" variant="soft">
                    缺失
                  </Badge>
                )}
              </span>
            </div>
            <div className={styles.drawerRow}>
              <span className={styles.drawerRowLabel}>视频</span>
              <span className={styles.drawerMono}>{demoChannel.video_path}</span>
            </div>
          </>
        ) : (
          <div className={styles.drawerRow}>
            <span className={styles.drawerRowLabel}>保留期</span>
            <span className={styles.drawerRowValue}>
              {recording?.retention_days ?? 0} 天
              {recording?.next_expiry_at ? (
                <span
                  className={styles.mutedHint}
                  style={{ marginLeft: 8, fontFamily: "var(--font-mono)" }}
                >
                  下次过期 {recording.next_expiry_at}
                </span>
              ) : null}
            </span>
          </div>
        )}
      </div>

      <div className={styles.drawerSection}>
        <h3 className={styles.drawerSectionTitle}>操作</h3>
        <div className={styles.drawerActions}>
          {isRunning ? (
            <IconButton
              icon={<Pause size={14} strokeWidth={1.8} />}
              label={`停止 ${camera.name}`}
              onClick={onStop}
              disabled={!canManage}
            />
          ) : (
            <IconButton
              icon={<Play size={14} strokeWidth={1.8} />}
              label={`启动 ${camera.name}`}
              variant="primary"
              onClick={onStart}
              disabled={!canManage}
            />
          )}
          <IconButton
            icon={<Pencil size={14} strokeWidth={1.8} />}
            label="编辑摄像头"
            onClick={onEdit}
            disabled={!canManage || isRunning}
          />
          {canManage ? (
            <IconButton
              icon={<Trash2 size={14} strokeWidth={1.8} />}
              label="删除摄像头"
              variant="danger"
              onClick={onDelete}
              disabled={isRunning}
            />
          ) : null}
        </div>
      </div>
    </div>
  );
}

type CameraFormBodyProps = {
  mode: "create" | "edit";
  draft: CameraCreate;
  setDraft: React.Dispatch<React.SetStateAction<CameraCreate>>;
  edgeNodes: EdgeNode[];
  onSubmit: () => void;
  submitting: boolean;
  onCancel: () => void;
};

function CameraFormBody({
  mode,
  draft,
  setDraft,
  edgeNodes,
  onSubmit,
  submitting,
  onCancel,
}: CameraFormBodyProps) {
  const slugDisabled = mode === "edit";
  const submitDisabled =
    submitting ||
    draft.slug.trim().length === 0 ||
    draft.name.trim().length === 0 ||
    draft.source_uri.trim().length === 0;

  return (
    <div className={styles.formGrid}>
      <Field label="摄像头标识">
        <TextInput
          disabled={slugDisabled || submitting}
          value={draft.slug}
          onChange={(event) =>
            setDraft((current) => ({ ...current, slug: event.target.value }))
          }
        />
      </Field>
      <Field label="摄像头名称">
        <TextInput
          disabled={submitting}
          value={draft.name}
          onChange={(event) =>
            setDraft((current) => ({ ...current, name: event.target.value }))
          }
        />
      </Field>
      <Field label="边缘节点">
        <Select
          disabled={submitting}
          value={draft.edge_node_id === null ? "" : String(draft.edge_node_id)}
          onChange={(event) =>
            setDraft((current) => ({
              ...current,
              edge_node_id:
                event.target.value === "" ? null : Number(event.target.value),
            }))
          }
        >
          <option value="">未分配</option>
          {edgeNodes.map((node) => (
            <option key={node.id} value={node.id}>
              {node.name}
            </option>
          ))}
        </Select>
      </Field>
      <Field
        label="数据源类型"
        hint="文件：本地视频；模拟：演示数据通道；RTSP：真实网络摄像头地址。"
      >
        <Select
          disabled={submitting}
          value={draft.source_type}
          onChange={(event) =>
            setDraft((current) => ({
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
        </Select>
      </Field>
      <Field
        label="数据源 URI"
        hint="文件填写视频路径；模拟填写演示标识；RTSP 填写 rtsp:// 开头的摄像头地址。"
      >
        <TextInput
          disabled={submitting}
          value={draft.source_uri}
          onChange={(event) =>
            setDraft((current) => ({ ...current, source_uri: event.target.value }))
          }
        />
      </Field>
      <div className={styles.drawerActions}>
        <Button variant="primary" onClick={onSubmit} disabled={submitDisabled} loading={submitting}>
          {mode === "create" ? "创建" : "保存"}
        </Button>
        <Button variant="subtle" onClick={onCancel} disabled={submitting}>
          取消
        </Button>
      </div>
    </div>
  );
}

type EdgeNodeFormBodyProps = {
  mode: "create" | "edit";
  draft: EdgeNodeCreate;
  setDraft: React.Dispatch<React.SetStateAction<EdgeNodeCreate>>;
  onSubmit: () => void;
  submitting: boolean;
  onCancel: () => void;
};

function EdgeNodeFormBody({
  mode,
  draft,
  setDraft,
  onSubmit,
  submitting,
  onCancel,
}: EdgeNodeFormBodyProps) {
  const slugDisabled = mode === "edit";
  const submitDisabled =
    submitting || draft.slug.trim().length === 0 || draft.name.trim().length === 0;

  return (
    <div className={styles.formGrid}>
      <Field label="节点标识">
        <TextInput
          disabled={slugDisabled || submitting}
          value={draft.slug}
          onChange={(event) =>
            setDraft((current) => ({ ...current, slug: event.target.value }))
          }
        />
      </Field>
      <Field label="节点名称">
        <TextInput
          disabled={submitting}
          value={draft.name}
          onChange={(event) =>
            setDraft((current) => ({ ...current, name: event.target.value }))
          }
        />
      </Field>
      <Field
        label="节点类型"
        hint="单机：本机采集分析；远程：其他机器上的边缘节点；模拟：演示数据回放节点。"
      >
        <Select
          disabled={submitting}
          value={draft.node_type}
          onChange={(event) =>
            setDraft((current) => ({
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
        </Select>
      </Field>
      <Field label="节点描述">
        <TextInput
          disabled={submitting}
          value={draft.description ?? ""}
          onChange={(event) =>
            setDraft((current) => ({ ...current, description: event.target.value }))
          }
        />
      </Field>
      <div className={styles.drawerActions}>
        <Button variant="primary" onClick={onSubmit} disabled={submitDisabled} loading={submitting}>
          {mode === "create" ? "创建" : "保存"}
        </Button>
        <Button variant="subtle" onClick={onCancel} disabled={submitting}>
          取消
        </Button>
      </div>
    </div>
  );
}
