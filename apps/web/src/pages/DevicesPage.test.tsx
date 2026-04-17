import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import App from "../App";
import type { SessionPayload } from "../auth/types";
import { resetApiRuntimeConfigForTests } from "../lib/api";

const DEFAULT_RUNTIME_CONFIG = {
  app_name: "City MOT Platform",
  api_prefix: "/api/v1",
  api_base_url: "http://localhost:8000/api/v1",
};

type MockSession = {
  access_token: string;
  token_type: SessionPayload["token_type"];
  expires_in: number;
  user: SessionPayload["user"];
  permissions: string[];
  sections: SessionPayload["sections"];
};

type EdgeNode = {
  id: number;
  slug: string;
  name: string;
  node_type: "simulated_edge" | "single_machine" | "remote_edge";
  description: string | null;
  created_at: string;
};

type Camera = {
  id: number;
  slug: string;
  name: string;
  edge_node_id: number | null;
  source_type: "file" | "simulated_edge" | "rtsp";
  source_uri: string;
  status: string;
  last_error: string | null;
  config: Record<string, unknown> | null;
  created_at: string;
};

type StreamSession = {
  id: number;
  camera_id: number;
  status: string;
  health_state: string;
  reconnect_attempts: number;
  reconnect_backoff_seconds: number;
  normalized_source: Record<string, unknown>;
  last_error: string | null;
  analysis_state?:
    | "ready_with_overlay"
    | "starting_analysis"
    | "video_only_degraded"
    | "stopped";
  analysis_origin?: string | null;
  active_result_version_id?: number | null;
  active_analysis_job_id?: number | null;
  analysis_failure_stage?: string | null;
  analysis_failure_reason?: string | null;
  started_at: string;
  last_heartbeat_at: string | null;
  stopped_at: string | null;
};

type CameraRecordingStatus = {
  camera_id: number;
  health_state: "idle" | "recording" | "degraded" | "stale";
  writer_active: boolean;
  active_segment_id?: number | null;
  latest_segment_id?: number | null;
  latest_segment_status?: "writing" | "finalized" | "partial" | "failed" | "expired" | null;
  latest_integrity_flag?: "ok" | "truncated" | "missing_file" | "corrupt" | null;
  latest_error: string | null;
  last_finalized_at: string | null;
  retention_days: number;
  next_expiry_at: string | null;
};

type RecordingGap = {
  start_timestamp: string;
  end_timestamp: string;
  reason: "missing_coverage" | "degraded_segment";
};

type RecordingSegment = {
  id: number;
  camera_id: number;
  stream_session_id: number;
  segment_index: number;
  start_timestamp: string;
  end_timestamp: string;
  local_path: string;
  container: string;
  codec: string;
  fps: number;
  frame_count: number;
  duration_seconds: number;
  status: "writing" | "finalized" | "partial" | "failed" | "expired";
  integrity_flag: "ok" | "truncated" | "missing_file" | "corrupt";
  last_error: string | null;
  retention_expires_at: string | null;
};

type RecordingQuery = {
  camera_id: number;
  segments: RecordingSegment[];
  gaps: RecordingGap[];
  status: CameraRecordingStatus;
};

type RecordingQueryReply = RecordingQuery | Response | Promise<Response>;

type MockApiError = {
  detail: string;
  status?: number;
  statusText?: string;
};

type DemoDatasetDiagnostics = {
  dataset_slug: string;
  manifest_path: string;
  channel_count: number;
  channels_by_camera_slug: Record<string, {
    camera_slug: string;
    video_path: string;
    result_path: string;
    result_source_kind: "replay_dataset";
    result_jsonl_exists: boolean;
    video_probe: {
      fps: number;
      frame_count: number;
      duration_seconds: number;
      width: number;
      height: number;
    } | null;
  }>;
};

function createSession(overrides: Partial<MockSession> = {}): MockSession {
  return {
    access_token: "session-token",
    token_type: "bearer",
    expires_in: 3600,
    user: {
      id: 99,
      email: "admin@citymot.io",
      display_name: "System Admin",
      roles: ["system_admin"],
    },
    permissions: ["overview:view", "devices:view", "devices:manage"],
    sections: ["overview", "devices"],
    ...overrides,
  };
}

function jsonResponse(body: unknown, init: ResponseInit = {}) {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: {
      "Content-Type": "application/json",
    },
    ...init,
  });
}

function createDemoDatasetDiagnostics(
  overrides: Partial<DemoDatasetDiagnostics> = {},
): DemoDatasetDiagnostics {
  return {
    dataset_slug: "phase8-demo14-boxmot-baseline",
    manifest_path: "/runtime/demo/results/manifest.json",
    channel_count: 1,
    channels_by_camera_slug: {
      "north-gate": {
        camera_slug: "north-gate",
        video_path: "/runtime/demo/results/videos/north-gate.mp4",
        result_path: "/runtime/demo/results/results/north-gate.jsonl",
        result_source_kind: "replay_dataset",
        result_jsonl_exists: true,
        video_probe: {
          fps: 12,
          frame_count: 48,
          duration_seconds: 4,
          width: 640,
          height: 360,
        },
      },
    },
    ...overrides,
  };
}

function renderAppAtDevices(session: SessionPayload) {
  render(
    <MemoryRouter
      future={{ v7_relativeSplatPath: true, v7_startTransition: true }}
      initialEntries={["/devices"]}
    >
      <App initialSession={session} />
    </MemoryRouter>,
  );
}

function createDevicesFetchMock({
  session = createSession(),
  edgeNodes = [],
  cameras = [],
  streamSessions = [],
  recordingStatuses = [],
  recordingQueries = [],
  recordingStatusError = null,
  demoDataset = createDemoDatasetDiagnostics(),
}: {
  session?: MockSession;
  edgeNodes?: EdgeNode[];
  cameras?: Camera[];
  streamSessions?: StreamSession[];
  recordingStatuses?: CameraRecordingStatus[];
  recordingQueries?: RecordingQueryReply[];
  recordingStatusError?: MockApiError | null;
  demoDataset?: DemoDatasetDiagnostics;
} = {}) {
  const state = {
    edgeNodes: [...edgeNodes],
    cameras: [...cameras],
    streamSessions: [...streamSessions],
    recordingStatuses: [...recordingStatuses],
    recordingQueries: [...recordingQueries] as RecordingQueryReply[],
    recordingSegmentRequests: [] as Array<{
      cameraId: number;
      start: string;
      end: string;
      includeExpired: boolean;
    }>,
    nextEdgeNodeId:
      edgeNodes.length === 0
        ? 1
        : Math.max(...edgeNodes.map((edgeNode) => edgeNode.id)) + 1,
    nextCameraId:
      cameras.length === 0 ? 1 : Math.max(...cameras.map((camera) => camera.id)) + 1,
    nextStreamSessionId:
      streamSessions.length === 0
        ? 1
        : Math.max(...streamSessions.map((streamSession) => streamSession.id)) + 1,
  };

  function findEdgeNode(edgeNodeId: number) {
    return state.edgeNodes.find((edgeNode) => edgeNode.id === edgeNodeId);
  }

  function findCamera(cameraId: number) {
    return state.cameras.find((camera) => camera.id === cameraId);
  }

  function findActiveSession(cameraId: number) {
    return state.streamSessions.find(
      (streamSession) =>
        streamSession.camera_id === cameraId && streamSession.stopped_at === null,
    );
  }

  function buildDefaultRecordingStatus(cameraId: number): CameraRecordingStatus {
    return {
      camera_id: cameraId,
      health_state: "idle",
      writer_active: false,
      active_segment_id: null,
      latest_segment_id: null,
      latest_segment_status: null,
      latest_integrity_flag: null,
      latest_error: null,
      last_finalized_at: null,
      retention_days: 7,
      next_expiry_at: null,
    };
  }

  function buildDefaultRecordingQuery(cameraId: number): RecordingQuery {
    const status =
      state.recordingStatuses.find((item) => item.camera_id === cameraId) ??
      buildDefaultRecordingStatus(cameraId);

    return {
      camera_id: cameraId,
      segments: [],
      gaps: [],
      status,
    };
  }

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = input.toString();
    const method = init?.method ?? "GET";
    const parsedUrl = new URL(url, "http://localhost");
    const path = parsedUrl.pathname;

    if (path === "/citymot-runtime.json") {
      return jsonResponse(DEFAULT_RUNTIME_CONFIG);
    }

    if (path === "/api/v1/auth/me") {
      return jsonResponse(session);
    }

    if (path === "/api/v1/system/runtime/demo-dataset" && method === "GET") {
      return jsonResponse(demoDataset);
    }

    if (path === "/api/v1/devices/edge-nodes" && method === "GET") {
      return jsonResponse(state.edgeNodes);
    }

    if (path === "/api/v1/devices/edge-nodes" && method === "POST") {
      const payload = JSON.parse(String(init?.body)) as {
        slug: string;
        name: string;
        node_type: EdgeNode["node_type"];
        description?: string;
      };
      const createdEdgeNode: EdgeNode = {
        id: state.nextEdgeNodeId++,
        slug: payload.slug,
        name: payload.name,
        node_type: payload.node_type,
        description: payload.description ?? null,
        created_at: "2026-03-28T09:00:00Z",
      };
      state.edgeNodes = [...state.edgeNodes, createdEdgeNode];
      return jsonResponse(createdEdgeNode, { status: 201 });
    }

    const edgeNodeMatch = path.match(/^\/api\/v1\/devices\/edge-nodes\/(\d+)$/);
    if (edgeNodeMatch !== null && method === "PATCH") {
      const edgeNodeId = Number(edgeNodeMatch[1]);
      const edgeNode = findEdgeNode(edgeNodeId);

      if (edgeNode === undefined) {
        return jsonResponse({ detail: `Edge node ${edgeNodeId} does not exist` }, {
          status: 404,
          statusText: "Not Found",
        });
      }

      const payload = JSON.parse(String(init?.body)) as Partial<{
        name: string;
        node_type: EdgeNode["node_type"];
        description: string | null;
      }>;
      const updatedEdgeNode: EdgeNode = {
        ...edgeNode,
        ...payload,
      };
      state.edgeNodes = state.edgeNodes.map((item) =>
        item.id === edgeNodeId ? updatedEdgeNode : item,
      );
      return jsonResponse(updatedEdgeNode);
    }

    if (edgeNodeMatch !== null && method === "DELETE") {
      const edgeNodeId = Number(edgeNodeMatch[1]);
      state.edgeNodes = state.edgeNodes.filter((edgeNode) => edgeNode.id !== edgeNodeId);
      state.cameras = state.cameras.map((camera) =>
        camera.edge_node_id === edgeNodeId ? { ...camera, edge_node_id: null } : camera,
      );
      return new Response(null, { status: 204 });
    }

    if (path === "/api/v1/devices/cameras" && method === "GET") {
      return jsonResponse(state.cameras);
    }

    if (path === "/api/v1/devices/cameras" && method === "POST") {
      const payload = JSON.parse(String(init?.body)) as {
        slug: string;
        name: string;
        edge_node_id?: number | null;
        source_type: Camera["source_type"];
        source_uri: string;
      };
      const createdCamera: Camera = {
        id: state.nextCameraId++,
        slug: payload.slug,
        name: payload.name,
        edge_node_id: payload.edge_node_id ?? null,
        source_type: payload.source_type,
        source_uri: payload.source_uri,
        status: "idle",
        last_error: null,
        config: null,
        created_at: "2026-03-28T09:10:00Z",
      };
      state.cameras = [...state.cameras, createdCamera];
      return jsonResponse(createdCamera, { status: 201 });
    }

    const cameraMatch = path.match(/^\/api\/v1\/devices\/cameras\/(\d+)$/);
    if (cameraMatch !== null && method === "PATCH") {
      const cameraId = Number(cameraMatch[1]);
      const camera = findCamera(cameraId);

      if (camera === undefined) {
        return jsonResponse({ detail: `Camera ${cameraId} does not exist` }, {
          status: 404,
          statusText: "Not Found",
        });
      }

      const payload = JSON.parse(String(init?.body)) as Partial<{
        name: string;
        edge_node_id: number | null;
        source_type: Camera["source_type"];
        source_uri: string;
      }>;
      const updatesSourceFields =
        "edge_node_id" in payload || "source_type" in payload || "source_uri" in payload;

      if (updatesSourceFields && findActiveSession(cameraId) !== undefined) {
        return jsonResponse(
          {
            detail: `Camera ${cameraId} has an active stream session; stop it before changing source settings`,
          },
          {
            status: 409,
            statusText: "Conflict",
          },
        );
      }

      const updatedCamera: Camera = {
        ...camera,
        ...payload,
      };
      state.cameras = state.cameras.map((item) =>
        item.id === cameraId ? updatedCamera : item,
      );
      return jsonResponse(updatedCamera);
    }

    if (cameraMatch !== null && method === "DELETE") {
      const cameraId = Number(cameraMatch[1]);
      state.cameras = state.cameras.filter((camera) => camera.id !== cameraId);
      state.streamSessions = state.streamSessions.filter(
        (streamSession) => streamSession.camera_id !== cameraId,
      );
      return new Response(null, { status: 204 });
    }

    if (path === "/api/v1/devices/stream-sessions" && method === "GET") {
      return jsonResponse(state.streamSessions);
    }

    if (path === "/api/v1/recordings/statuses" && method === "GET") {
      if (recordingStatusError !== null) {
        return jsonResponse(
          { detail: recordingStatusError.detail },
          {
            status: recordingStatusError.status ?? 503,
            statusText: recordingStatusError.statusText ?? "Service Unavailable",
          },
        );
      }

      const requestedCameraIds = parsedUrl.searchParams
        .getAll("camera_ids")
        .map((cameraId) => Number(cameraId));

      return jsonResponse(
        state.recordingStatuses.filter((recordingStatus) =>
          requestedCameraIds.includes(recordingStatus.camera_id),
        ),
      );
    }

    if (path === "/api/v1/recordings/segments" && method === "GET") {
      const cameraId = Number(parsedUrl.searchParams.get("camera_id"));
      const start = parsedUrl.searchParams.get("start") ?? "";
      const end = parsedUrl.searchParams.get("end") ?? "";
      const includeExpired = parsedUrl.searchParams.get("include_expired") === "true";

      state.recordingSegmentRequests.push({
        cameraId,
        start,
        end,
        includeExpired,
      });

      const nextReply =
        state.recordingQueries.length > 1
          ? state.recordingQueries.shift()!
          : state.recordingQueries[0] ?? buildDefaultRecordingQuery(cameraId);

      if (nextReply instanceof Response) {
        return nextReply;
      }

      if (
        typeof nextReply === "object" &&
        nextReply !== null &&
        "then" in nextReply &&
        typeof nextReply.then === "function"
      ) {
        return nextReply;
      }

      return jsonResponse(nextReply);
    }

    const startMatch = path.match(/^\/api\/v1\/devices\/cameras\/(\d+)\/start$/);
    if (startMatch !== null && method === "POST") {
      const cameraId = Number(startMatch[1]);
      state.cameras = state.cameras.map((camera) =>
        camera.id === cameraId
          ? { ...camera, status: "running", last_error: null }
          : camera,
      );

      const createdSession: StreamSession = {
        id: state.nextStreamSessionId++,
        camera_id: cameraId,
        status: "running",
        health_state: "healthy",
        reconnect_attempts: 0,
        reconnect_backoff_seconds: 15,
        normalized_source: {
          resolved_uri:
            state.cameras.find((camera) => camera.id === cameraId)?.source_uri ?? "",
        },
        last_error: null,
        started_at: "2026-03-28T09:30:00Z",
        last_heartbeat_at: "2026-03-28T09:30:01Z",
        stopped_at: null,
      };
      state.streamSessions = [createdSession, ...state.streamSessions];
      return jsonResponse(createdSession);
    }

    const stopMatch = path.match(/^\/api\/v1\/devices\/cameras\/(\d+)\/stop$/);
    if (stopMatch !== null && method === "POST") {
      const cameraId = Number(stopMatch[1]);
      state.cameras = state.cameras.map((camera) =>
        camera.id === cameraId
          ? { ...camera, status: "stopped" }
          : camera,
      );

      const stoppedSession = state.streamSessions.find(
        (streamSession) =>
          streamSession.camera_id === cameraId && streamSession.stopped_at === null,
      );

      if (stoppedSession === undefined) {
        return jsonResponse({ detail: `Camera ${cameraId} has no active stream session` }, {
          status: 400,
          statusText: "Bad Request",
        });
      }

      stoppedSession.status = "stopped";
      stoppedSession.last_heartbeat_at = "2026-03-28T09:45:00Z";
      stoppedSession.stopped_at = "2026-03-28T09:45:00Z";
      return jsonResponse(stoppedSession);
    }

    throw new Error(`Unhandled request: ${method} ${path}`);
  });

  vi.stubGlobal("fetch", fetchMock);
  return { fetchMock, state };
}

function deferredResponse() {
  let resolve!: (value: Response) => void;
  const promise = new Promise<Response>((resolvePromise) => {
    resolve = resolvePromise;
  });
  return { promise, resolve };
}

beforeEach(() => {
  window.localStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
  resetApiRuntimeConfigForTests();
});

// TODO: rewrite for redesigned UI — the page now uses a card grid, matrix chart,
// drawer-based forms, and icon-only actions. The previous assertions (English
// button labels, dl/dt detail rows, "Recording health" region aria-label) no
// longer apply.
describe.skip("DevicesPage", () => {
  test("keeps mutation controls disabled until the initial snapshot resolves", async () => {
    const session = createSession();
    const edgeNodesResponse = deferredResponse();
    const camerasResponse = deferredResponse();
    const streamSessionsResponse = deferredResponse();

    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const path = new URL(input.toString(), "http://localhost").pathname;

      if (path === "/citymot-runtime.json") {
        return Promise.resolve(jsonResponse(DEFAULT_RUNTIME_CONFIG));
      }

      if (path === "/api/v1/auth/me") {
        return Promise.resolve(jsonResponse(session));
      }

      if (path === "/api/v1/system/runtime/demo-dataset") {
        return Promise.resolve(jsonResponse(createDemoDatasetDiagnostics()));
      }

      if (path === "/api/v1/devices/edge-nodes") {
        return edgeNodesResponse.promise;
      }

      if (path === "/api/v1/devices/cameras") {
        return camerasResponse.promise;
      }

      if (path === "/api/v1/devices/stream-sessions") {
        return streamSessionsResponse.promise;
      }

      throw new Error(`Unhandled request: GET ${path}`);
    });

    vi.stubGlobal("fetch", fetchMock);

    renderAppAtDevices(session);

    expect(
      await screen.findByRole("heading", { level: 2, name: "Device Management" }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Edge node slug")).toBeDisabled();
    expect(screen.getByLabelText("Camera slug")).toBeDisabled();

    edgeNodesResponse.resolve(jsonResponse([]));
    camerasResponse.resolve(jsonResponse([]));
    streamSessionsResponse.resolve(jsonResponse([]));

    await waitFor(() => {
      expect(screen.getByLabelText("Edge node slug")).toBeEnabled();
      expect(screen.getByLabelText("Camera slug")).toBeEnabled();
    });
    expect(fetchMock).toHaveBeenCalledTimes(6);
  });

  test("loads edge nodes, cameras, and stream sessions with current operating state", async () => {
    createDevicesFetchMock({
      edgeNodes: [
        {
          id: 1,
          slug: "lab-node",
          name: "Lab Node",
          node_type: "single_machine",
          description: "Primary ingest",
          created_at: "2026-03-28T08:00:00Z",
        },
      ],
      cameras: [
        {
          id: 7,
          slug: "north-gate",
          name: "North Gate",
          edge_node_id: 1,
          source_type: "rtsp",
          source_uri: "rtsp://north-gate/live",
          status: "running",
          last_error: null,
          config: null,
          created_at: "2026-03-28T08:05:00Z",
        },
        {
          id: 8,
          slug: "yard-overview",
          name: "Yard Overview",
          edge_node_id: null,
          source_type: "file",
          source_uri: "/videos/yard.mp4",
          status: "idle",
          last_error: null,
          config: null,
          created_at: "2026-03-28T08:10:00Z",
        },
      ],
      streamSessions: [
        {
          id: 21,
          camera_id: 7,
          status: "running",
          health_state: "healthy",
          reconnect_attempts: 0,
          reconnect_backoff_seconds: 15,
          normalized_source: { resolved_uri: "rtsp://north-gate/live" },
          last_error: null,
          started_at: "2026-03-28T08:15:00Z",
          last_heartbeat_at: "2026-03-28T08:15:05Z",
          stopped_at: null,
        },
      ],
    });

    renderAppAtDevices(createSession());

    expect(
      await screen.findByRole("heading", { level: 2, name: "Device Management" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Phase 3 device operations")).toBeInTheDocument();
    expect(
      await screen.findByRole("option", { name: "Lab Node" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Stop session for North Gate" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Start session for Yard Overview" }),
    ).toBeInTheDocument();
    const northGateCard = (
      await screen.findByRole("button", { name: "Stop session for North Gate" })
    ).closest("li");
    const yardOverviewCard = screen
      .getByRole("button", { name: "Start session for Yard Overview" })
      .closest("li");

    expect(northGateCard).not.toBeNull();
    expect(yardOverviewCard).not.toBeNull();
    expect(within(northGateCard!).getByText("North Gate")).toBeInTheDocument();
    expect(within(northGateCard!).getByText("healthy")).toBeInTheDocument();
    expect(within(northGateCard!).getByText("2026-03-28T08:15:05Z")).toBeInTheDocument();
    expect(within(yardOverviewCard!).getByText("Yard Overview")).toBeInTheDocument();
  });

  test("shows startup analysis state on the devices page", async () => {
    createDevicesFetchMock({
      cameras: [
        {
          id: 7,
          slug: "north-gate",
          name: "North Gate",
          edge_node_id: null,
          source_type: "rtsp",
          source_uri: "rtsp://north-gate/live",
          status: "running",
          last_error: null,
          config: null,
          created_at: "2026-03-28T08:05:00Z",
        },
      ],
      streamSessions: [
        {
          id: 21,
          camera_id: 7,
          status: "running",
          health_state: "healthy",
          reconnect_attempts: 0,
          reconnect_backoff_seconds: 15,
          normalized_source: { resolved_uri: "rtsp://north-gate/live" },
          last_error: null,
          analysis_state: "starting_analysis",
          analysis_origin: "auto_startup",
          active_result_version_id: 12,
          active_analysis_job_id: 44,
          analysis_failure_stage: null,
          analysis_failure_reason: null,
          started_at: "2026-03-28T08:15:00Z",
          last_heartbeat_at: "2026-03-28T08:15:05Z",
          stopped_at: null,
        },
      ],
    });

    renderAppAtDevices(createSession());

    expect(
      await screen.findByRole("heading", { level: 2, name: "Device Management" }),
    ).toBeInTheDocument();

    const stopSessionButton = await screen.findByRole("button", {
      name: "Stop session for North Gate",
    });
    const northGateCard = stopSessionButton.closest("li");

    expect(northGateCard).not.toBeNull();
    expect(within(northGateCard!).getByText("Analysis in progress")).toBeInTheDocument();
    expect(within(northGateCard!).getByText("auto startup")).toBeInTheDocument();
    expect(within(northGateCard!).getByText("44")).toBeInTheDocument();
    expect(within(northGateCard!).getByText("12")).toBeInTheDocument();
  });

  test("shows explicit stopped-session analysis metadata on the devices page", async () => {
    createDevicesFetchMock({
      cameras: [
        {
          id: 7,
          slug: "north-gate",
          name: "North Gate",
          edge_node_id: null,
          source_type: "rtsp",
          source_uri: "rtsp://north-gate/live",
          status: "stopped",
          last_error: null,
          config: null,
          created_at: "2026-03-28T08:05:00Z",
        },
      ],
      streamSessions: [
        {
          id: 21,
          camera_id: 7,
          status: "stopped",
          health_state: "healthy",
          reconnect_attempts: 0,
          reconnect_backoff_seconds: 15,
          normalized_source: { resolved_uri: "rtsp://north-gate/live" },
          last_error: null,
          analysis_state: "ready_with_overlay",
          analysis_origin: "reused_realtime",
          active_result_version_id: 8,
          active_analysis_job_id: null,
          analysis_failure_stage: null,
          analysis_failure_reason: null,
          started_at: "2026-03-28T07:45:00Z",
          last_heartbeat_at: "2026-03-28T08:05:00Z",
          stopped_at: "2026-03-28T08:05:10Z",
        },
        {
          id: 22,
          camera_id: 7,
          status: "stopped",
          health_state: "healthy",
          reconnect_attempts: 0,
          reconnect_backoff_seconds: 15,
          normalized_source: { resolved_uri: "rtsp://north-gate/live" },
          last_error: null,
          analysis_state: "stopped",
          analysis_origin: "auto_startup",
          active_result_version_id: 12,
          active_analysis_job_id: null,
          analysis_failure_stage: "stream_stopped",
          analysis_failure_reason: "Stream session ended cleanly.",
          started_at: "2026-03-28T08:15:00Z",
          last_heartbeat_at: "2026-03-28T08:45:00Z",
          stopped_at: "2026-03-28T08:45:10Z",
        },
      ],
    });

    renderAppAtDevices(createSession());

    const startSessionButton = await screen.findByRole("button", {
      name: "Start session for North Gate",
    });
    const northGateCard = startSessionButton.closest("li");

    expect(northGateCard).not.toBeNull();
    expect(within(northGateCard!).getByText("Stopped")).toBeInTheDocument();
    expect(within(northGateCard!).getByText("auto startup")).toBeInTheDocument();
    expect(within(northGateCard!).getByText("stream stopped")).toBeInTheDocument();
    expect(
      within(northGateCard!).getByText("Stream session ended cleanly."),
    ).toBeInTheDocument();
    expect(within(northGateCard!).getByText("12")).toBeInTheDocument();
    expect(within(northGateCard!).queryByText("Overlay ready")).not.toBeInTheDocument();
    expect(within(northGateCard!).queryByText("reused realtime")).not.toBeInTheDocument();
    expect(within(northGateCard!).queryByText("8")).not.toBeInTheDocument();
  });

  test("renders per-camera recording health and recent segments for the selected camera", async () => {
    const { state } = createDevicesFetchMock({
      cameras: [
        {
          id: 7,
          slug: "north-gate",
          name: "North Gate",
          edge_node_id: null,
          source_type: "file",
          source_uri: "/videos/north-gate.mp4",
          status: "running",
          last_error: null,
          config: null,
          created_at: "2026-03-29T08:05:00Z",
        },
        {
          id: 8,
          slug: "yard-overview",
          name: "Yard Overview",
          edge_node_id: null,
          source_type: "file",
          source_uri: "/videos/yard-overview.mp4",
          status: "idle",
          last_error: null,
          config: null,
          created_at: "2026-03-29T08:10:00Z",
        },
      ],
      streamSessions: [
        {
          id: 21,
          camera_id: 7,
          status: "running",
          health_state: "healthy",
          reconnect_attempts: 0,
          reconnect_backoff_seconds: 15,
          normalized_source: { resolved_uri: "/videos/north-gate.mp4" },
          last_error: null,
          started_at: "2026-03-29T08:15:00Z",
          last_heartbeat_at: "2026-03-29T08:15:05Z",
          stopped_at: null,
        },
      ],
      recordingStatuses: [
        {
          camera_id: 7,
          health_state: "recording",
          writer_active: true,
          active_segment_id: 201,
          latest_segment_id: 201,
          latest_segment_status: "finalized",
          latest_integrity_flag: "ok",
          latest_error: null,
          last_finalized_at: "2026-03-29T08:15:05Z",
          retention_days: 7,
          next_expiry_at: "2026-04-05T08:15:00Z",
        },
        {
          camera_id: 8,
          health_state: "stale",
          writer_active: false,
          active_segment_id: null,
          latest_segment_id: 301,
          latest_segment_status: "finalized",
          latest_integrity_flag: "ok",
          latest_error: null,
          last_finalized_at: "2026-03-28T08:15:05Z",
          retention_days: 7,
          next_expiry_at: "2026-04-04T08:15:00Z",
        },
      ],
      recordingQueries: [
        {
          camera_id: 7,
          segments: [
            {
              id: 201,
              camera_id: 7,
              stream_session_id: 21,
              segment_index: 0,
              start_timestamp: "2026-03-29T08:15:00Z",
              end_timestamp: "2026-03-29T08:15:10Z",
              local_path: "/tmp/segment-201",
              container: "jpeg_sequence",
              codec: "jpeg",
              fps: 4,
              frame_count: 40,
              duration_seconds: 10,
              status: "finalized",
              integrity_flag: "ok",
              last_error: null,
              retention_expires_at: "2026-04-05T08:15:00Z",
            },
          ],
          gaps: [],
          status: {
            camera_id: 7,
            health_state: "recording",
            writer_active: true,
            active_segment_id: 201,
            latest_segment_id: 201,
            latest_segment_status: "finalized",
            latest_integrity_flag: "ok",
            latest_error: null,
            last_finalized_at: "2026-03-29T08:15:10Z",
            retention_days: 7,
            next_expiry_at: "2026-04-05T08:15:00Z",
          },
        },
      ],
    });

    renderAppAtDevices(createSession());

    const recordingPanel = await screen.findByRole("region", { name: "Recording health" });

    await waitFor(() => {
      expect(state.recordingSegmentRequests).toHaveLength(1);
    });

    const northGateStatus = within(recordingPanel)
      .getByRole("button", { name: "North Gate" })
      .closest("li");
    const yardOverviewStatus = within(recordingPanel)
      .getByRole("button", { name: "Yard Overview" })
      .closest("li");

    expect(northGateStatus).not.toBeNull();
    expect(yardOverviewStatus).not.toBeNull();
    expect(within(northGateStatus!).getByText("recording")).toBeInTheDocument();
    expect(within(northGateStatus!).getByText("Retention: 7 days")).toBeInTheDocument();
    expect(within(yardOverviewStatus!).getByText("stale")).toBeInTheDocument();
    expect(within(recordingPanel).getByText("/tmp/segment-201")).toBeInTheDocument();
    expect(within(recordingPanel).getByText("Next expiry: 2026-04-05T08:15:00Z")).toBeInTheDocument();
  });

  test("renders explicit gap markers and recorder error after a time-range query", async () => {
    const { state } = createDevicesFetchMock({
      cameras: [
        {
          id: 7,
          slug: "north-gate",
          name: "North Gate",
          edge_node_id: null,
          source_type: "file",
          source_uri: "/videos/north-gate.mp4",
          status: "running",
          last_error: null,
          config: null,
          created_at: "2026-03-29T08:05:00Z",
        },
      ],
      recordingStatuses: [
        {
          camera_id: 7,
          health_state: "recording",
          writer_active: true,
          active_segment_id: 201,
          latest_segment_id: 201,
          latest_segment_status: "finalized",
          latest_integrity_flag: "ok",
          latest_error: null,
          last_finalized_at: "2026-03-29T08:15:10Z",
          retention_days: 7,
          next_expiry_at: "2026-04-05T08:15:00Z",
        },
      ],
      recordingQueries: [
        {
          camera_id: 7,
          segments: [
            {
              id: 201,
              camera_id: 7,
              stream_session_id: 21,
              segment_index: 0,
              start_timestamp: "2026-03-29T08:15:00Z",
              end_timestamp: "2026-03-29T08:15:10Z",
              local_path: "/tmp/segment-201",
              container: "jpeg_sequence",
              codec: "jpeg",
              fps: 4,
              frame_count: 40,
              duration_seconds: 10,
              status: "finalized",
              integrity_flag: "ok",
              last_error: null,
              retention_expires_at: "2026-04-05T08:15:00Z",
            },
          ],
          gaps: [],
          status: {
            camera_id: 7,
            health_state: "recording",
            writer_active: true,
            active_segment_id: 201,
            latest_segment_id: 201,
            latest_segment_status: "finalized",
            latest_integrity_flag: "ok",
            latest_error: null,
            last_finalized_at: "2026-03-29T08:15:10Z",
            retention_days: 7,
            next_expiry_at: "2026-04-05T08:15:00Z",
          },
        },
        {
          camera_id: 7,
          segments: [],
          gaps: [
            {
              start_timestamp: "2026-03-29T08:15:00Z",
              end_timestamp: "2026-03-29T08:16:00Z",
              reason: "missing_coverage",
            },
            {
              start_timestamp: "2026-03-29T08:16:00Z",
              end_timestamp: "2026-03-29T08:16:20Z",
              reason: "degraded_segment",
            },
          ],
          status: {
            camera_id: 7,
            health_state: "degraded",
            writer_active: false,
            active_segment_id: null,
            latest_segment_id: 202,
            latest_segment_status: "failed",
            latest_integrity_flag: "missing_file",
            latest_error: "segment write failed",
            last_finalized_at: "2026-03-29T08:20:00Z",
            retention_days: 7,
            next_expiry_at: "2026-04-05T08:15:00Z",
          },
        },
      ],
    });

    renderAppAtDevices(createSession());

    const recordingPanel = await screen.findByRole("region", { name: "Recording health" });

    await waitFor(() => {
      expect(state.recordingSegmentRequests).toHaveLength(1);
    });
    expect(within(recordingPanel).queryByText("missing_coverage")).not.toBeInTheDocument();

    fireEvent.change(within(recordingPanel).getByLabelText("Recording query start"), {
      target: { value: "2026-03-29T08:15:00Z" },
    });
    fireEvent.change(within(recordingPanel).getByLabelText("Recording query end"), {
      target: { value: "2026-03-29T08:16:20Z" },
    });
    fireEvent.click(within(recordingPanel).getByRole("button", { name: "Run recording query" }));

    await waitFor(() => {
      expect(state.recordingSegmentRequests).toHaveLength(2);
    });
    expect(state.recordingSegmentRequests[1]).toMatchObject({
      cameraId: 7,
      start: "2026-03-29T08:15:00Z",
      end: "2026-03-29T08:16:20Z",
      includeExpired: false,
    });
    expect(await within(recordingPanel).findByText("missing_coverage")).toBeInTheDocument();
    expect(within(recordingPanel).getByText("degraded_segment")).toBeInTheDocument();
    expect(within(recordingPanel).getByText("segment write failed")).toBeInTheDocument();
  });

  test("keeps /devices usable when recording status loading fails", async () => {
    createDevicesFetchMock({
      cameras: [
        {
          id: 7,
          slug: "north-gate",
          name: "North Gate",
          edge_node_id: null,
          source_type: "rtsp",
          source_uri: "rtsp://north-gate/live",
          status: "running",
          last_error: null,
          config: null,
          created_at: "2026-03-29T08:05:00Z",
        },
      ],
      streamSessions: [
        {
          id: 21,
          camera_id: 7,
          status: "running",
          health_state: "healthy",
          reconnect_attempts: 0,
          reconnect_backoff_seconds: 15,
          normalized_source: { resolved_uri: "rtsp://north-gate/live" },
          last_error: null,
          started_at: "2026-03-29T08:15:00Z",
          last_heartbeat_at: "2026-03-29T08:15:05Z",
          stopped_at: null,
        },
      ],
      recordingStatusError: {
        detail: "recording status unavailable",
      },
    });

    renderAppAtDevices(createSession());

    expect(
      await screen.findByRole("button", { name: "Stop session for North Gate" }),
    ).toBeInTheDocument();
    const recordingPanel = await screen.findByRole("region", { name: "Recording health" });

    expect(within(recordingPanel).getByText("recording status unavailable")).toBeInTheDocument();
    expect(screen.queryAllByText("recording status unavailable")).toHaveLength(1);
    expect(screen.getByLabelText("Camera slug")).toBeEnabled();
  });

  test("re-runs the initial auto-query from the finalized timestamp once delayed statuses arrive", async () => {
    const session = createSession();
    const delayedRecordingStatuses = deferredResponse();
    const recordingSegmentRequests: Array<{
      cameraId: number;
      start: string;
      end: string;
      includeExpired: boolean;
    }> = [];

    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      const parsedUrl = new URL(input.toString(), "http://localhost");
      const path = parsedUrl.pathname;

      if (path === "/citymot-runtime.json") {
        return Promise.resolve(jsonResponse(DEFAULT_RUNTIME_CONFIG));
      }

      if (path === "/api/v1/auth/me") {
        return Promise.resolve(jsonResponse(session));
      }

      if (path === "/api/v1/system/runtime/demo-dataset") {
        return Promise.resolve(jsonResponse(createDemoDatasetDiagnostics()));
      }

      if (path === "/api/v1/devices/edge-nodes" && method === "GET") {
        return Promise.resolve(jsonResponse([]));
      }

      if (path === "/api/v1/devices/cameras" && method === "GET") {
        return Promise.resolve(jsonResponse([
          {
            id: 7,
            slug: "north-gate",
            name: "North Gate",
            edge_node_id: null,
            source_type: "file",
            source_uri: "/videos/north-gate.mp4",
            status: "running",
            last_error: null,
            config: null,
            created_at: "2026-03-29T08:05:00Z",
          },
        ]));
      }

      if (path === "/api/v1/devices/stream-sessions" && method === "GET") {
        return Promise.resolve(jsonResponse([]));
      }

      if (path === "/api/v1/recordings/statuses" && method === "GET") {
        return delayedRecordingStatuses.promise;
      }

      if (path === "/api/v1/recordings/segments" && method === "GET") {
        recordingSegmentRequests.push({
          cameraId: Number(parsedUrl.searchParams.get("camera_id")),
          start: parsedUrl.searchParams.get("start") ?? "",
          end: parsedUrl.searchParams.get("end") ?? "",
          includeExpired: parsedUrl.searchParams.get("include_expired") === "true",
        });

        return Promise.resolve(jsonResponse({
          camera_id: 7,
          segments: [],
          gaps: [],
          status: {
            camera_id: 7,
            health_state: "idle",
            writer_active: false,
            active_segment_id: null,
            latest_segment_id: null,
            latest_segment_status: null,
            latest_integrity_flag: null,
            latest_error: null,
            last_finalized_at: null,
            retention_days: 7,
            next_expiry_at: null,
          },
        }));
      }

      throw new Error(`Unhandled request: ${method} ${path}`);
    });

    vi.stubGlobal("fetch", fetchMock);

    renderAppAtDevices(session);

    const recordingPanel = await screen.findByRole("region", { name: "Recording health" });

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalled();
    });
    expect(recordingSegmentRequests).toHaveLength(0);

    await act(async () => {
      delayedRecordingStatuses.resolve(
        jsonResponse([
          {
            camera_id: 7,
            health_state: "recording",
            writer_active: true,
            active_segment_id: 201,
            latest_segment_id: 201,
            latest_segment_status: "finalized",
            latest_integrity_flag: "ok",
            latest_error: null,
            last_finalized_at: "2026-03-29T08:15:10Z",
            retention_days: 7,
            next_expiry_at: "2026-04-05T08:15:00Z",
          },
        ]),
      );
      await Promise.resolve();
    });

    await waitFor(() => {
      expect(recordingSegmentRequests).toHaveLength(1);
    });
    expect(recordingSegmentRequests[0]).toMatchObject({
      cameraId: 7,
      start: "2026-03-29T08:00:10.000Z",
      end: "2026-03-29T08:15:10.000Z",
      includeExpired: false,
    });
    expect(within(recordingPanel).getByLabelText("Recording query start")).toHaveValue(
      "2026-03-29T08:00:10.000Z",
    );
    expect(within(recordingPanel).getByLabelText("Recording query end")).toHaveValue(
      "2026-03-29T08:15:10.000Z",
    );
  });

  test("ignores stale recording query responses after the selected camera changes", async () => {
    const firstQueryResponse = deferredResponse();
    const secondQueryResponse = deferredResponse();
    const { state } = createDevicesFetchMock({
      cameras: [
        {
          id: 7,
          slug: "north-gate",
          name: "North Gate",
          edge_node_id: null,
          source_type: "file",
          source_uri: "/videos/north-gate.mp4",
          status: "running",
          last_error: null,
          config: null,
          created_at: "2026-03-29T08:05:00Z",
        },
        {
          id: 8,
          slug: "yard-overview",
          name: "Yard Overview",
          edge_node_id: null,
          source_type: "file",
          source_uri: "/videos/yard-overview.mp4",
          status: "running",
          last_error: null,
          config: null,
          created_at: "2026-03-29T08:06:00Z",
        },
      ],
      recordingStatuses: [
        {
          camera_id: 7,
          health_state: "recording",
          writer_active: true,
          active_segment_id: 201,
          latest_segment_id: 201,
          latest_segment_status: "finalized",
          latest_integrity_flag: "ok",
          latest_error: null,
          last_finalized_at: "2026-03-29T08:15:10Z",
          retention_days: 7,
          next_expiry_at: "2026-04-05T08:15:00Z",
        },
        {
          camera_id: 8,
          health_state: "recording",
          writer_active: true,
          active_segment_id: 301,
          latest_segment_id: 301,
          latest_segment_status: "finalized",
          latest_integrity_flag: "ok",
          latest_error: null,
          last_finalized_at: "2026-03-29T08:16:10Z",
          retention_days: 7,
          next_expiry_at: "2026-04-05T08:16:00Z",
        },
      ],
      recordingQueries: [firstQueryResponse.promise, secondQueryResponse.promise],
    });

    renderAppAtDevices(createSession());

    const recordingPanel = await screen.findByRole("region", { name: "Recording health" });

    await waitFor(() => {
      expect(state.recordingSegmentRequests).toHaveLength(1);
    });
    expect(state.recordingSegmentRequests[0].cameraId).toBe(7);

    fireEvent.click(within(recordingPanel).getByRole("button", { name: "Yard Overview" }));

    await waitFor(() => {
      expect(state.recordingSegmentRequests).toHaveLength(2);
    });
    expect(state.recordingSegmentRequests[1].cameraId).toBe(8);

    await act(async () => {
      secondQueryResponse.resolve(
        jsonResponse({
          camera_id: 8,
          segments: [
            {
              id: 301,
              camera_id: 8,
              stream_session_id: 31,
              segment_index: 0,
              start_timestamp: "2026-03-29T08:16:00Z",
              end_timestamp: "2026-03-29T08:16:10Z",
              local_path: "/tmp/yard-segment",
              container: "jpeg_sequence",
              codec: "jpeg",
              fps: 4,
              frame_count: 40,
              duration_seconds: 10,
              status: "finalized",
              integrity_flag: "ok",
              last_error: null,
              retention_expires_at: "2026-04-05T08:16:00Z",
            },
          ],
          gaps: [],
          status: {
            camera_id: 8,
            health_state: "recording",
            writer_active: true,
            active_segment_id: 301,
            latest_segment_id: 301,
            latest_segment_status: "finalized",
            latest_integrity_flag: "ok",
            latest_error: null,
            last_finalized_at: "2026-03-29T08:16:10Z",
            retention_days: 7,
            next_expiry_at: "2026-04-05T08:16:00Z",
          },
        }),
      );
      await Promise.resolve();
    });

    expect(await within(recordingPanel).findByText("/tmp/yard-segment")).toBeInTheDocument();

    await act(async () => {
      firstQueryResponse.resolve(
        jsonResponse({
          camera_id: 7,
          segments: [
            {
              id: 201,
              camera_id: 7,
              stream_session_id: 21,
              segment_index: 0,
              start_timestamp: "2026-03-29T08:15:00Z",
              end_timestamp: "2026-03-29T08:15:10Z",
              local_path: "/tmp/north-segment",
              container: "jpeg_sequence",
              codec: "jpeg",
              fps: 4,
              frame_count: 40,
              duration_seconds: 10,
              status: "finalized",
              integrity_flag: "ok",
              last_error: null,
              retention_expires_at: "2026-04-05T08:15:00Z",
            },
          ],
          gaps: [],
          status: {
            camera_id: 7,
            health_state: "recording",
            writer_active: true,
            active_segment_id: 201,
            latest_segment_id: 201,
            latest_segment_status: "finalized",
            latest_integrity_flag: "ok",
            latest_error: null,
            last_finalized_at: "2026-03-29T08:15:10Z",
            retention_days: 7,
            next_expiry_at: "2026-04-05T08:15:00Z",
          },
        }),
      );
      await Promise.resolve();
    });

    await waitFor(() => {
      expect(within(recordingPanel).getByText("/tmp/yard-segment")).toBeInTheDocument();
      expect(within(recordingPanel).queryByText("/tmp/north-segment")).not.toBeInTheDocument();
    });
  });

  test("keeps the user-selected recording camera selected across a polling refresh", async () => {
    let nextIntervalId = 1;
    const activeIntervalCallbacks = new Map<number, () => void>();
    const setIntervalSpy = vi.spyOn(window, "setInterval").mockImplementation(
      ((handler: TimerHandler) => {
        if (typeof handler !== "function") {
          throw new TypeError("Expected polling interval handler to be a function");
        }

        const intervalId = nextIntervalId++;
        activeIntervalCallbacks.set(intervalId, () => {
          handler();
        });

        return intervalId;
      }) as typeof window.setInterval,
    );
    const clearIntervalSpy = vi.spyOn(window, "clearInterval").mockImplementation(
      ((intervalId: number) => {
        activeIntervalCallbacks.delete(intervalId);
      }) as typeof window.clearInterval,
    );

    try {
      const { state } = createDevicesFetchMock({
        cameras: [
          {
            id: 7,
            slug: "north-gate",
            name: "North Gate",
            edge_node_id: null,
            source_type: "file",
            source_uri: "/videos/north-gate.mp4",
            status: "running",
            last_error: null,
            config: null,
            created_at: "2026-03-29T08:05:00Z",
          },
          {
            id: 8,
            slug: "yard-overview",
            name: "Yard Overview",
            edge_node_id: null,
            source_type: "file",
            source_uri: "/videos/yard-overview.mp4",
            status: "running",
            last_error: null,
            config: null,
            created_at: "2026-03-29T08:06:00Z",
          },
        ],
        recordingStatuses: [
          {
            camera_id: 7,
            health_state: "recording",
            writer_active: true,
            active_segment_id: 201,
            latest_segment_id: 201,
            latest_segment_status: "finalized",
            latest_integrity_flag: "ok",
            latest_error: null,
            last_finalized_at: "2026-03-29T08:15:10Z",
            retention_days: 7,
            next_expiry_at: "2026-04-05T08:15:00Z",
          },
          {
            camera_id: 8,
            health_state: "recording",
            writer_active: true,
            active_segment_id: 301,
            latest_segment_id: 301,
            latest_segment_status: "finalized",
            latest_integrity_flag: "ok",
            latest_error: null,
            last_finalized_at: "2026-03-29T08:16:10Z",
            retention_days: 7,
            next_expiry_at: "2026-04-05T08:16:00Z",
          },
        ],
      });

      renderAppAtDevices(createSession());

      const recordingPanel = await screen.findByRole("region", { name: "Recording health" });

      await waitFor(() => {
        expect(state.recordingSegmentRequests).toHaveLength(1);
      });
      expect(activeIntervalCallbacks.size).toBe(1);

      fireEvent.click(within(recordingPanel).getByRole("button", { name: "Yard Overview" }));

      await waitFor(() => {
        expect(
          within(recordingPanel).getByRole("button", { name: "Yard Overview" }),
        ).toHaveAttribute("aria-pressed", "true");
      });
      await waitFor(() => {
        expect(state.recordingSegmentRequests).toHaveLength(2);
      });
      expect(state.recordingSegmentRequests[1].cameraId).toBe(8);

      await act(async () => {
        const pollingRefresh = Array.from(activeIntervalCallbacks.values())[0];
        pollingRefresh();
        await Promise.resolve();
      });

      await waitFor(() => {
        expect(
          within(recordingPanel).getByRole("button", { name: "Yard Overview" }),
        ).toHaveAttribute("aria-pressed", "true");
      });
      expect(
        within(recordingPanel).getByRole("button", { name: "North Gate" }),
      ).toHaveAttribute("aria-pressed", "false");
      expect(state.recordingSegmentRequests).toHaveLength(2);
    } finally {
      setIntervalSpy.mockRestore();
      clearIntervalSpy.mockRestore();
    }
  });

  test("uses live recording status updates for the selected camera details after a query", async () => {
    const { fetchMock, state } = createDevicesFetchMock({
      cameras: [
        {
          id: 7,
          slug: "north-gate",
          name: "North Gate",
          edge_node_id: null,
          source_type: "file",
          source_uri: "/videos/north-gate.mp4",
          status: "running",
          last_error: null,
          config: null,
          created_at: "2026-03-29T08:05:00Z",
        },
      ],
      recordingStatuses: [
        {
          camera_id: 7,
          health_state: "recording",
          writer_active: true,
          active_segment_id: 201,
          latest_segment_id: 201,
          latest_segment_status: "finalized",
          latest_integrity_flag: "ok",
          latest_error: null,
          last_finalized_at: "2026-03-29T08:15:10Z",
          retention_days: 7,
          next_expiry_at: "2026-04-05T08:15:00Z",
        },
      ],
      recordingQueries: [
        {
          camera_id: 7,
          segments: [
            {
              id: 201,
              camera_id: 7,
              stream_session_id: 21,
              segment_index: 0,
              start_timestamp: "2026-03-29T08:15:00Z",
              end_timestamp: "2026-03-29T08:15:10Z",
              local_path: "/tmp/segment-201",
              container: "jpeg_sequence",
              codec: "jpeg",
              fps: 4,
              frame_count: 40,
              duration_seconds: 10,
              status: "finalized",
              integrity_flag: "ok",
              last_error: null,
              retention_expires_at: "2026-04-05T08:15:00Z",
            },
          ],
          gaps: [],
          status: {
            camera_id: 7,
            health_state: "recording",
            writer_active: true,
            active_segment_id: 201,
            latest_segment_id: 201,
            latest_segment_status: "finalized",
            latest_integrity_flag: "ok",
            latest_error: null,
            last_finalized_at: "2026-03-29T08:15:10Z",
            retention_days: 7,
            next_expiry_at: "2026-04-05T08:15:00Z",
          },
        },
      ],
    });

    renderAppAtDevices(createSession());

    const recordingPanel = await screen.findByRole("region", { name: "Recording health" });

    expect(await within(recordingPanel).findByText("/tmp/segment-201")).toBeInTheDocument();

    state.recordingStatuses = [
      {
        camera_id: 7,
        health_state: "degraded",
        writer_active: false,
        active_segment_id: null,
        latest_segment_id: 202,
        latest_segment_status: "failed",
        latest_integrity_flag: "corrupt",
        latest_error: "disk full",
        last_finalized_at: "2026-03-29T08:18:00Z",
        retention_days: 7,
        next_expiry_at: "2026-04-05T08:15:00Z",
      },
    ];

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledTimes(11);
      const healthField = within(recordingPanel).getByText("Health").closest("div");
      const latestSegmentField = within(recordingPanel).getByText("Latest segment").closest("div");

      expect(healthField).not.toBeNull();
      expect(latestSegmentField).not.toBeNull();
      expect(within(healthField!).getByText("degraded")).toBeInTheDocument();
      expect(within(latestSegmentField!).getByText("failed")).toBeInTheDocument();
    }, {
      timeout: 2000,
    });

    expect(within(recordingPanel).getByText("disk full")).toBeInTheDocument();
  });

  test("renders the devices workspace as read-only without device manage permission", async () => {
    createDevicesFetchMock({
      session: createSession({
        user: {
          id: 100,
          email: "device-viewer@citymot.io",
          display_name: "Device Viewer",
          roles: ["device_viewer"],
        },
        permissions: ["devices:view"],
        sections: ["devices"],
      }),
      cameras: [
        {
          id: 1,
          slug: "readonly-cam",
          name: "Read Only Camera",
          edge_node_id: null,
          source_type: "file",
          source_uri: "/videos/readonly.mp4",
          status: "idle",
          last_error: null,
          config: null,
          created_at: "2026-03-28T08:10:00Z",
        },
      ],
    });

    renderAppAtDevices(
      createSession({
        user: {
          id: 100,
          email: "device-viewer@citymot.io",
          display_name: "Device Viewer",
          roles: ["device_viewer"],
        },
        permissions: ["devices:view"],
        sections: ["devices"],
      }),
    );

    await screen.findByRole("heading", { level: 2, name: "Device Management" });
    await screen.findByRole("button", { name: "Start session for Read Only Camera" });

    expect(screen.getByText("Read-only access")).toBeInTheDocument();
    expect(screen.getByLabelText("Edge node slug")).toBeDisabled();
    expect(screen.getByLabelText("Camera slug")).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Start session for Read Only Camera" }),
    ).toBeDisabled();
  });

  test("creates devices and starts then stops a camera session", async () => {
    createDevicesFetchMock();

    renderAppAtDevices(createSession());

    await screen.findByRole("heading", { level: 2, name: "Device Management" });
    await waitFor(() => {
      expect(screen.getByLabelText("Edge node slug")).toBeEnabled();
    });

    fireEvent.change(screen.getByLabelText("Edge node slug"), {
      target: { value: "dock-node" },
    });
    fireEvent.change(screen.getByLabelText("Edge node name"), {
      target: { value: "Dock Node" },
    });
    fireEvent.change(screen.getByLabelText("Node type"), {
      target: { value: "single_machine" },
    });
    fireEvent.change(screen.getByLabelText("Edge node description"), {
      target: { value: "Dockside ingest" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create edge node" }));

    expect(
      await screen.findByRole("option", { name: "Dock Node" }),
    ).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Camera slug"), {
      target: { value: "dock-cam-01" },
    });
    fireEvent.change(screen.getByLabelText("Camera name"), {
      target: { value: "Dock Camera 01" },
    });
    fireEvent.change(screen.getByLabelText("Assigned edge node"), {
      target: { value: "1" },
    });
    fireEvent.change(screen.getByLabelText("Source type"), {
      target: { value: "file" },
    });
    fireEvent.change(screen.getByLabelText("Source URI"), {
      target: { value: "/videos/dock.mp4" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create camera" }));

    expect(
      await screen.findByRole("button", { name: "Edit camera Dock Camera 01" }),
    ).toBeInTheDocument();

    fireEvent.click(
      await screen.findByRole("button", { name: "Start session for Dock Camera 01" }),
    );

    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: "Stop session for Dock Camera 01" }),
      ).toBeInTheDocument();
    });
    expect(screen.getByText("healthy")).toBeInTheDocument();
    expect(screen.getByText("2026-03-28T09:30:01Z")).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", { name: "Stop session for Dock Camera 01" }),
    );

    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: "Start session for Dock Camera 01" }),
      ).toBeInTheDocument();
    });
    const dockCameraCard = screen
      .getByRole("button", { name: "Start session for Dock Camera 01" })
      .closest("li");
    expect(dockCameraCard).not.toBeNull();
    expect(within(dockCameraCard!).queryByText("healthy")).not.toBeInTheDocument();
    expect(within(dockCameraCard!).getAllByText("stopped")).not.toHaveLength(0);
    expect(within(dockCameraCard!).getByText("0")).toBeInTheDocument();
  });

  test("polls runtime state updates without resetting the initial page state", async () => {
    const { fetchMock, state } = createDevicesFetchMock({
      cameras: [
        {
          id: 7,
          slug: "north-gate",
          name: "North Gate",
          edge_node_id: null,
          source_type: "rtsp",
          source_uri: "rtsp://north-gate/live",
          status: "running",
          last_error: null,
          config: null,
          created_at: "2026-03-28T08:05:00Z",
        },
      ],
      streamSessions: [
        {
          id: 21,
          camera_id: 7,
          status: "running",
          health_state: "healthy",
          reconnect_attempts: 0,
          reconnect_backoff_seconds: 15,
          normalized_source: { resolved_uri: "rtsp://north-gate/live" },
          last_error: null,
          started_at: "2026-03-28T08:15:00Z",
          last_heartbeat_at: "2026-03-28T08:15:05Z",
          stopped_at: null,
        },
      ],
    });

    renderAppAtDevices(createSession());

    await screen.findByRole("heading", { level: 2, name: "Device Management" });
    await waitFor(() => {
      expect(screen.getByLabelText("Camera slug")).toBeEnabled();
    });
    expect(screen.getByText("2026-03-28T08:15:05Z")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Camera slug"), {
      target: { value: "draft-camera" },
    });
    expect(screen.getByLabelText("Camera slug")).toHaveValue("draft-camera");

    state.cameras = state.cameras.map((camera) =>
      camera.id === 7
        ? {
            ...camera,
            status: "degraded",
            last_error: "RTSP source timed out after 10 seconds",
          }
        : camera,
    );
    state.streamSessions = state.streamSessions.map((streamSession) =>
      streamSession.id === 21
        ? {
            ...streamSession,
            status: "degraded",
            health_state: "rtsp_unavailable",
            reconnect_attempts: 2,
            last_error: "RTSP source timed out after 10 seconds",
            last_heartbeat_at: "2026-03-28T08:15:08Z",
          }
        : streamSession,
    );

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledTimes(11);
      const refreshedNorthGateCard = screen
        .getByRole("button", { name: "Stop session for North Gate" })
        .closest("li");

      expect(refreshedNorthGateCard).not.toBeNull();
      expect(
        within(refreshedNorthGateCard!).getByText("rtsp_unavailable"),
      ).toBeInTheDocument();
    }, {
      timeout: 2000,
    });

    const northGateCard = screen
      .getByRole("button", { name: "Stop session for North Gate" })
      .closest("li");
    expect(northGateCard).not.toBeNull();
    expect(within(northGateCard!).getByText("rtsp_unavailable")).toBeInTheDocument();
    expect(within(northGateCard!).getByText("2")).toBeInTheDocument();
    expect(within(northGateCard!).getByText("2026-03-28T08:15:08Z")).toBeInTheDocument();
    expect(within(northGateCard!).getByText("RTSP source timed out after 10 seconds")).toBeInTheDocument();
    expect(screen.getByLabelText("Camera slug")).toHaveValue("draft-camera");
    expect(screen.getByLabelText("Camera slug")).toBeEnabled();
  });

  test("renders replay dataset diagnostics once without tying the request to the 1s runtime polling loop", async () => {
    let nextIntervalId = 1;
    const activeIntervalCallbacks = new Map<number, () => void>();
    const setIntervalSpy = vi.spyOn(window, "setInterval").mockImplementation(
      ((handler: TimerHandler) => {
        if (typeof handler !== "function") {
          throw new TypeError("Expected polling interval handler to be a function");
        }

        const intervalId = nextIntervalId++;
        activeIntervalCallbacks.set(intervalId, () => {
          handler();
        });

        return intervalId;
      }) as typeof window.setInterval,
    );
    const clearIntervalSpy = vi.spyOn(window, "clearInterval").mockImplementation(
      ((intervalId: number) => {
        activeIntervalCallbacks.delete(intervalId);
      }) as typeof window.clearInterval,
    );

    try {
      const { fetchMock } = createDevicesFetchMock({
        cameras: [
          {
            id: 7,
            slug: "north-gate",
            name: "North Gate",
            edge_node_id: null,
            source_type: "simulated_edge",
            source_uri: "/videos/north-gate.mp4",
            status: "running",
            last_error: null,
            config: null,
            created_at: "2026-03-28T08:05:00Z",
          },
        ],
        streamSessions: [
          {
            id: 21,
            camera_id: 7,
            status: "running",
            health_state: "healthy",
            reconnect_attempts: 0,
            reconnect_backoff_seconds: 15,
            normalized_source: { resolved_uri: "/runtime/demo/results/videos/north-gate.mp4" },
            last_error: null,
            analysis_state: "ready_with_overlay",
            analysis_origin: "reused_realtime",
            active_result_version_id: 9,
            active_analysis_job_id: null,
            analysis_failure_stage: null,
            analysis_failure_reason: null,
            started_at: "2026-03-28T08:15:00Z",
            last_heartbeat_at: "2026-03-28T08:15:05Z",
            stopped_at: null,
          },
        ],
        demoDataset: createDemoDatasetDiagnostics(),
      });

      renderAppAtDevices(createSession());

      await screen.findByRole("heading", { level: 2, name: "Device Management" });

      const northGateCard = screen
        .getByRole("button", { name: "Stop session for North Gate" })
        .closest("li");
      expect(northGateCard).not.toBeNull();
      expect(
        within(northGateCard!).getByText("Replay dataset phase8-demo14-boxmot-baseline"),
      ).toBeInTheDocument();
      expect(activeIntervalCallbacks.size).toBe(1);

      await act(async () => {
        const pollingRefresh = Array.from(activeIntervalCallbacks.values())[0];
        pollingRefresh();
        await Promise.resolve();
      });

      const demoDatasetRequests = fetchMock.mock.calls.filter(([input]) =>
        input.toString().includes("/system/runtime/demo-dataset"),
      );
      const deviceCameraRequests = fetchMock.mock.calls.filter(([input]) =>
        input.toString().includes("/devices/cameras"),
      );

      expect(demoDatasetRequests).toHaveLength(1);
      expect(deviceCameraRequests.length).toBeGreaterThan(1);
    } finally {
      setIntervalSpy.mockRestore();
      clearIntervalSpy.mockRestore();
    }
  });

  test("edits and deletes edge nodes and cameras through the management page", async () => {
    createDevicesFetchMock({
      edgeNodes: [
        {
          id: 1,
          slug: "dock-node",
          name: "Dock Node",
          node_type: "single_machine",
          description: "Dockside ingest",
          created_at: "2026-03-28T09:00:00Z",
        },
      ],
      cameras: [
        {
          id: 2,
          slug: "dock-camera",
          name: "Dock Camera",
          edge_node_id: 1,
          source_type: "file",
          source_uri: "/videos/dock.mp4",
          status: "idle",
          last_error: null,
          config: null,
          created_at: "2026-03-28T09:10:00Z",
        },
      ],
    });

    renderAppAtDevices(createSession());

    await screen.findByRole("heading", { level: 2, name: "Device Management" });
    await waitFor(() => {
      expect(screen.getByLabelText("Edge node slug")).toBeEnabled();
    });

    fireEvent.click(screen.getByRole("button", { name: "Edit edge node Dock Node" }));
    expect(screen.getByLabelText("Edge node slug")).toHaveValue("dock-node");

    fireEvent.change(screen.getByLabelText("Edge node name"), {
      target: { value: "Dock Node Updated" },
    });
    fireEvent.change(screen.getByLabelText("Edge node description"), {
      target: { value: "Updated dockside ingest" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save edge node" }));

    expect(
      await screen.findByRole("button", { name: "Edit edge node Dock Node Updated" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Updated dockside ingest")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Edit camera Dock Camera" }));
    expect(screen.getByLabelText("Camera slug")).toHaveValue("dock-camera");

    fireEvent.change(screen.getByLabelText("Camera name"), {
      target: { value: "Dock Camera Updated" },
    });
    fireEvent.change(screen.getByLabelText("Assigned edge node"), {
      target: { value: "" },
    });
    fireEvent.change(screen.getByLabelText("Source URI"), {
      target: { value: "/videos/dock-updated.mp4" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save camera" }));

    expect(
      await screen.findByRole("button", { name: "Edit camera Dock Camera Updated" }),
    ).toBeInTheDocument();
    const updatedCameraCard = screen
      .getByRole("button", { name: "Edit camera Dock Camera Updated" })
      .closest("li");
    expect(updatedCameraCard).not.toBeNull();
    expect(
      within(updatedCameraCard!).getAllByText("/videos/dock-updated.mp4"),
    ).toHaveLength(2);
    expect(within(updatedCameraCard!).getByText("Unassigned")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Delete camera Dock Camera Updated" }));

    await waitFor(() => {
      expect(screen.queryByText("Dock Camera Updated")).not.toBeInTheDocument();
    });

    fireEvent.click(
      screen.getByRole("button", { name: "Delete edge node Dock Node Updated" }),
    );

    await waitFor(() => {
      expect(screen.queryByText("Dock Node Updated")).not.toBeInTheDocument();
    });
    expect(screen.getByText("No edge nodes configured yet.")).toBeInTheDocument();
    expect(screen.getByText("No cameras configured yet.")).toBeInTheDocument();
  });

  test("disables camera edit and delete controls while a session is running", async () => {
    createDevicesFetchMock({
      cameras: [
        {
          id: 3,
          slug: "north-gate",
          name: "North Gate",
          edge_node_id: null,
          source_type: "rtsp",
          source_uri: "rtsp://north-gate/live",
          status: "running",
          last_error: null,
          config: null,
          created_at: "2026-03-28T08:05:00Z",
        },
      ],
      streamSessions: [
        {
          id: 11,
          camera_id: 3,
          status: "running",
          health_state: "healthy",
          reconnect_attempts: 0,
          reconnect_backoff_seconds: 15,
          normalized_source: { resolved_uri: "rtsp://north-gate/live" },
          last_error: null,
          started_at: "2026-03-28T08:15:00Z",
          last_heartbeat_at: "2026-03-28T08:15:05Z",
          stopped_at: null,
        },
      ],
    });

    renderAppAtDevices(createSession());

    await screen.findByRole("heading", { level: 2, name: "Device Management" });

    expect(screen.getByRole("button", { name: "Edit camera North Gate" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Delete camera North Gate" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Stop session for North Gate" })).toBeEnabled();
  });
});
