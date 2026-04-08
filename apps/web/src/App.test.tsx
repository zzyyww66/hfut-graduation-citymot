import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import App from "./App";
import type { SessionPayload } from "./auth/types";
import { SHELL_SECTIONS } from "./layout/AppShell";
import { resetApiRuntimeConfigForTests } from "./lib/api";

const SESSION_STORAGE_KEY = "citymot.auth.session";
const DEFAULT_RUNTIME_CONFIG = {
  app_name: "City MOT Platform",
  api_prefix: "/api/v1",
  api_base_url: "http://localhost:8000/api/v1",
};
const ACTIVE_DEMO_CHANNEL_COUNT = 14;

const realtimeSocketMock = vi.hoisted(() => ({
  close: vi.fn(),
  connect: vi.fn(async () => ({
    close: realtimeSocketMock.close,
    socket: {
      addEventListener: vi.fn(),
      close: vi.fn(),
      removeEventListener: vi.fn(),
    },
    url: "ws://localhost:8000/api/v1/realtime/ws?ticket=phase6-ticket",
  })),
}));

vi.mock("./realtime/HlsVideo", () => ({
  HlsVideo: ({
    media,
    ...videoProps
  }: {
    media: { camera_id: number; profile: string } | null;
  } & Record<string, unknown>) => (
    <video
      {...videoProps}
      data-camera-id={media?.camera_id ?? "none"}
      data-profile={media?.profile ?? "none"}
    />
  ),
}));

vi.mock("./realtime/realtimeSocket", () => ({
  connectRealtimeSocket: realtimeSocketMock.connect,
}));

type MockSession = {
  access_token: string;
  token_type: SessionPayload["token_type"];
  expires_in: number;
  user: {
    id: number;
    email: string;
    display_name: string;
    roles: string[];
  };
  permissions: string[];
  sections: SessionPayload["sections"];
};

function createSession(overrides: Partial<MockSession> = {}): MockSession {
  return {
    access_token: "session-token",
    token_type: "bearer",
    expires_in: 3600,
    user: {
      id: 7,
      email: "operator@citymot.io",
      display_name: "River Operator",
      roles: ["operator"],
    },
    permissions: ["overview:view", "devices:view", "devices:manage"],
    sections: ["overview", "devices"] as SessionPayload["sections"],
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

function createRealtimeDashboard(focusCameraId: number) {
  const channels = Array.from({ length: ACTIVE_DEMO_CHANNEL_COUNT }, (_, index) => {
    const cameraId = 44 + index;

    return {
      camera_id: cameraId,
      camera_slug: `channel-${index + 1}`,
      display_name: `Channel ${String(index + 1).padStart(2, "0")}`,
      active_stream_session_id: 700 + cameraId,
      stream_status: cameraId === 44 ? "running" : "degraded",
      recording_health: cameraId % 3 === 0 ? "warning" : "healthy",
      result_freshness: cameraId === 44 ? "fresh-300ms" : "fresh-900ms",
      alert_count: cameraId === 44 ? 2 : 0,
      latest_error: cameraId === 44 ? null : "Segment writer behind target",
      history_handoff_url: `/history?camera_id=${cameraId}`,
      focused: cameraId === focusCameraId,
    };
  });

  return {
    channels,
    events: [
      {
        event_id: "evt-44",
        camera_id: 44,
        event_type: "intrusion_detected",
        source_kind: "result",
        severity: "critical",
        occurred_at: "2026-03-29T09:22:03Z",
        title: "North gate intrusion",
        detail: "Focus recommendation escalated for Channel 01.",
        focus_recommended: true,
        focus_reason: "result:intrusion_detected",
      },
    ],
    focus: {
      auto_follow_enabled: true,
      camera_id: focusCameraId,
      cooldown_active: false,
      last_switch_reason: "result:intrusion_detected",
      locked_camera_id: null,
      mode: "auto_follow",
      return_camera_id: null,
    },
    media: [
      ...channels.map((channel) => ({
        camera_id: channel.camera_id,
        profile: "tile" as const,
        playlist_url: `https://media.example.com/${channel.camera_slug}/tile.m3u8`,
        expires_at: "2026-03-29T09:30:00Z",
        latency_class: "subsecond",
        status: "ready",
      })),
      {
        camera_id: focusCameraId,
        profile: "primary" as const,
        playlist_url: "https://media.example.com/channel-01/primary.m3u8",
        expires_at: "2026-03-29T09:30:00Z",
        latency_class: "subsecond",
        status: "ready",
      },
    ],
    dropped_message_count: 0,
    projection_revision: 1,
    publication_policy: "full_grid" as const,
    server_time: "2026-03-29T09:22:03Z",
    ws_ticket: "phase6-ticket",
  };
}

function createHistoryWorkspace() {
  return {
    selection: {
      anchor_at: "2026-03-30T08:00:12Z",
      window_start: "2026-03-30T08:00:00Z",
      window_end: "2026-03-30T08:00:30Z",
      primary_camera_id: 101,
      camera_ids: [101],
      result_version_id: null,
    },
    available_cameras: [
      {
        camera_id: 101,
        camera_slug: "camera-101",
        display_name: "Camera 101",
      },
    ],
    available_result_versions: [],
    selected_result_version: null,
    recent_analysis_jobs: [],
    primary_channel: {
      camera_id: 101,
      camera_slug: "camera-101",
      display_name: "Camera 101",
      channel_state: "ready",
      recording_state: "ready",
      overlay_state: "ready",
      anchor_label: "Ready",
      focused: true,
      media: {
        camera_id: 101,
        profile: "primary",
        playlist_url: "/api/v1/history/media/cameras/101/primary/index.m3u8?ticket=phase7",
        expires_at: "2026-03-30T08:05:00Z",
        status: "ready",
      },
    },
    secondary_channels: [],
    detail_summary: {
      anchor_at: "2026-03-30T08:00:12Z",
      window_start: "2026-03-30T08:00:00Z",
      window_end: "2026-03-30T08:00:30Z",
      primary_camera_id: 101,
      primary_camera_name: "Camera 101",
      result_version_id: null,
      result_version_slug: null,
      active_monitoring_result_origin: null,
      alignment_warning_count_total: 0,
      notes: [],
    },
    timelines: [
      {
        camera_id: 101,
        anchor_at: "2026-03-30T08:00:12Z",
        alignment_warning_count_total: 0,
        items: [],
      },
    ],
    overlays: [
      {
        camera_id: 101,
        result_version_id: null,
        result_version_slug: null,
        dataset_slug: "phase7-demo",
        alignment_warning_count_total: 0,
        frames: [],
      },
    ],
    media: [
      {
        camera_id: 101,
        profile: "primary",
        playlist_url: "/api/v1/history/media/cameras/101/primary/index.m3u8?ticket=phase7",
        expires_at: "2026-03-30T08:05:00Z",
        status: "ready",
      },
    ],
    export_capabilities: {
      snapshot: true,
      clip: true,
    },
    analysis_job_capabilities: {
      create: true,
      poll: true,
    },
    track_search_capabilities: {
      detail: true,
      search: true,
    },
    server_time: "2026-03-30T08:00:12Z",
  };
}

function createHistoryAnalysisJob() {
  return {
    id: 41,
    job_type: "offline_reanalysis",
    status: "failed",
    primary_camera_id: 101,
    camera_ids: [101],
    anchor_at: "2026-03-30T08:00:12Z",
    window_start: "2026-03-30T08:00:00Z",
    window_end: "2026-03-30T08:00:30Z",
    progress_percent: 55,
    failure_reason: "Worker heartbeat expired",
    failure_stage: "worker_lease",
    requested_note: "phase8 retry",
    base_result_version_id: 1,
    target_result_version: {
      id: 2,
      slug: "offline-phase8-v1",
      source_type: "offline_reanalysis",
      display_name: "Offline Phase8 V1",
    },
    created_at: "2026-03-30T08:00:12Z",
    started_at: "2026-03-30T08:00:12Z",
    finished_at: "2026-03-30T08:00:18Z",
    runs: [
      {
        id: 5,
        attempt_number: 1,
        worker_id: "phase8-runtime-worker",
        status: "failed",
        heartbeat_at: "2026-03-30T08:00:18Z",
        failure_reason: "Worker heartbeat expired",
        failure_stage: "worker_lease",
        started_at: "2026-03-30T08:00:12Z",
        finished_at: "2026-03-30T08:00:18Z",
      },
    ],
  };
}

function createHistoryTrackDetail() {
  return {
    track_key: "2:101:1:17",
    camera_id: 101,
    camera_display_name: "Camera 101",
    stream_session_id: 1,
    track_id: 17,
    result_version_id: 2,
    result_version_slug: "offline-phase8-v1",
    start_timestamp: "2026-03-30T08:00:12Z",
    end_timestamp: "2026-03-30T08:00:18Z",
    duration_seconds: 6,
    observation_count: 3,
    state_summary: "tracked",
    trajectory_summary: {
      dominant_state: "tracked",
      start_anchor: [20, 25] as [number, number],
      end_anchor: [24, 29] as [number, number],
    },
    representative_frames: [
      {
        frame_index: 0,
        absolute_timestamp: "2026-03-30T08:00:12Z",
        bbox: [10, 10, 30, 40] as [number, number, number, number],
        score: 0.92,
        alignment_status: "aligned" as const,
        preview_image_url: "/api/v1/history/tracks/2:101:1:17/representative-frames/0/preview",
      },
    ],
    history_handoff: {
      camera_id: 101,
      anchor_at: "2026-03-30T08:00:14Z",
      anchor_state: "clamped" as const,
      result_version_id: 2,
      track_key: "2:101:1:17",
    },
  };
}

function mockFetch(
  handler: (input: RequestInfo | URL, init?: RequestInit) => Response | Promise<Response>,
) {
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    if (input.toString() === "/citymot-runtime.json") {
      return jsonResponse(DEFAULT_RUNTIME_CONFIG);
    }

    return handler(input, init);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function countRequests(fetchMock: ReturnType<typeof vi.fn>, pathFragment: string) {
  return fetchMock.mock.calls.filter(([input]) => input.toString().includes(pathFragment)).length;
}

function renderApp(
  initialEntries: string[],
  options: { initialSession?: SessionPayload | null } = {},
) {
  render(
    <MemoryRouter
      future={{ v7_relativeSplatPath: true, v7_startTransition: true }}
      initialEntries={initialEntries}
    >
      <App initialSession={options.initialSession} />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  window.localStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
  resetApiRuntimeConfigForTests();
  realtimeSocketMock.close.mockClear();
  realtimeSocketMock.connect.mockClear();
});

describe("frontend auth shell", () => {
  test("redirects unauthenticated shell routes to the login page", async () => {
    renderApp(["/system"], { initialSession: null });

    expect(
      await screen.findByRole("heading", { level: 1, name: /sign in/i }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText(/email/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/password/i)).toBeInTheDocument();
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
  });

  test("shows only monitoring operator sections in the shell navigation", async () => {
    const session = createSession({
      permissions: ["overview:view", "realtime:view", "history:view"],
      sections: ["overview", "realtime", "history"],
      user: {
        id: 2,
        email: "operator@citymot.io",
        display_name: "Monitoring Operator",
        roles: ["monitoring_operator"],
      },
    });

    const fetchMock = mockFetch((input) => {
      const url = input.toString();

      if (url.includes("/auth/me")) {
        return jsonResponse(session);
      }

      if (url.includes("/realtime/dashboard")) {
        return jsonResponse(createRealtimeDashboard(44));
      }

      if (url.includes("/realtime/cameras/44/overlay")) {
        expect(url).toContain("start=");
        expect(url).toContain("end=");
        return jsonResponse({
          camera_id: 44,
          result_version_id: 1,
          result_version_slug: "realtime",
          dataset_slug: "phase8-demo14-boxmot-baseline",
          alignment_warning_count_total: 0,
          frames: [
            {
              id: 701,
              absolute_timestamp: "2026-03-29T09:22:03Z",
              alignment_status: "aligned",
              detections: [],
              tracks: [
                {
                  track_id: 701,
                  bbox: [8, 16, 120, 250],
                  score: 0.91,
                  class_id: 0,
                },
              ],
            },
          ],
        });
      }

      throw new Error(`Unhandled request: ${url}`);
    });

    renderApp(["/realtime"], { initialSession: session });

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Realtime Control Tower",
      }),
    ).toBeInTheDocument();
    expect(
      await screen.findByRole("heading", {
        level: 2,
        name: /control tower dashboard/i,
      }),
    ).toBeInTheDocument();
    expect(
      await screen.findByRole("heading", {
        level: 4,
        name: "Selected channel detail",
      }),
    ).toBeInTheDocument();

    const navigation = screen.getByRole("navigation");

    expect(within(navigation).getByText("Overview")).toBeInTheDocument();
    expect(within(navigation).getByText("Realtime Control Tower")).toBeInTheDocument();
    expect(within(navigation).getByText("Historical Analysis")).toBeInTheDocument();
    expect(within(navigation).queryByText("Algorithm Lab")).not.toBeInTheDocument();
    expect(
      within(navigation).queryByText("Device & Rule Management"),
    ).not.toBeInTheDocument();
    expect(within(navigation).queryByText("System Management")).not.toBeInTheDocument();
    expect(screen.getByText("monitoring_operator")).toBeInTheDocument();
    await waitFor(() => {
      expect(countRequests(fetchMock, "/auth/me")).toBe(1);
      expect(countRequests(fetchMock, "/realtime/dashboard")).toBe(1);
      expect(countRequests(fetchMock, "/realtime/cameras/44/overlay")).toBeGreaterThan(0);
    });
  });

  test("shows only analyst sections in the shell navigation", async () => {
    const session = createSession({
      permissions: [
        "overview:view",
        "history:view",
        "algorithm_lab:view",
        "analysis_jobs:manage",
      ],
      sections: ["overview", "history", "algorithm-lab"],
      user: {
        id: 3,
        email: "analyst@citymot.io",
        display_name: "Research Analyst",
        roles: ["analyst"],
      },
    });

    const fetchMock = mockFetch(() => jsonResponse(session));

    renderApp(["/algorithm-lab"], { initialSession: session });

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Algorithm Lab",
      }),
    ).toBeInTheDocument();

    const navigation = screen.getByRole("navigation");

    expect(within(navigation).getByText("Overview")).toBeInTheDocument();
    expect(within(navigation).getByText("Historical Analysis")).toBeInTheDocument();
    expect(within(navigation).getByText("Algorithm Lab")).toBeInTheDocument();
    expect(within(navigation).queryByText("Realtime Control Tower")).not.toBeInTheDocument();
    expect(
      within(navigation).queryByText("Device & Rule Management"),
    ).not.toBeInTheDocument();
    expect(within(navigation).queryByText("System Management")).not.toBeInTheDocument();
    expect(screen.getByText("analyst")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  test("renders the history workspace route for authorized users", async () => {
    const session = createSession({
      permissions: ["overview:view", "history:view"],
      sections: ["overview", "history"],
      user: {
        id: 8,
        email: "history@citymot.io",
        display_name: "History Analyst",
        roles: ["monitoring_operator"],
      },
    });

    const fetchMock = mockFetch((input) => {
      const url = input.toString();

      if (url.includes("/history/workspace")) {
        return jsonResponse(createHistoryWorkspace());
      }

      throw new Error(`Unhandled request: ${url}`);
    });

    renderApp(
      ["/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z"],
      { initialSession: session },
    );

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Historical Analysis",
      }),
    ).toBeInTheDocument();
    expect(await screen.findByTestId("history-anchor")).toHaveTextContent(
      "2026-03-30T08:00:12Z",
    );
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining(
        "/history/workspace?anchor_at=2026-03-30T08%3A00%3A12Z&camera_ids=101",
      ),
      expect.any(Object),
    );
  });

  test("defines Phase 8 shell copy for the history workspace", () => {
    expect(SHELL_SECTIONS).toContainEqual(
      expect.objectContaining({
        key: "history",
        navPhase: "Phase 8",
        phaseTag: "Phase 8 history analysis workspace",
        description: expect.stringContaining("offline re-analysis"),
      }),
    );

    const historySection = SHELL_SECTIONS.find((section) => section.key === "history");

    expect(historySection?.description).toContain("result-version switching");
    expect(historySection?.description).toContain("track search");
    expect(historySection?.description).toContain("replay handoff");
    expect(historySection?.futurePhases).toEqual(["Event-query handoff in Phase 9"]);
  });

  test("resolves the protected history job detail route for authorized users", async () => {
    const session = createSession({
      permissions: ["overview:view", "history:view"],
      sections: ["overview", "history"],
    });

    const fetchMock = mockFetch((input) => {
      const url = input.toString();

      if (url.includes("/auth/me")) {
        return jsonResponse(session);
      }

      if (url.includes("/history/analysis-jobs/41")) {
        return jsonResponse(createHistoryAnalysisJob());
      }

      throw new Error(`Unhandled request: ${url}`);
    });

    renderApp(["/history/jobs/41"], { initialSession: session });

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Historical Analysis",
      }),
    ).toBeInTheDocument();
    expect(
      await screen.findByRole("heading", { name: /Analysis job 41/i }),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(countRequests(fetchMock, "/history/analysis-jobs/41")).toBe(1);
    });
  });

  test("resolves the protected history track detail route for authorized users", async () => {
    const session = createSession({
      permissions: ["overview:view", "history:view"],
      sections: ["overview", "history"],
    });

    const fetchMock = mockFetch((input) => {
      const url = input.toString();

      if (url.includes("/auth/me")) {
        return jsonResponse(session);
      }

      if (url.includes("/history/tracks/2%3A101%3A1%3A17")) {
        return jsonResponse(createHistoryTrackDetail());
      }

      throw new Error(`Unhandled request: ${url}`);
    });

    renderApp(["/history/tracks/2:101:1:17"], { initialSession: session });

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Historical Analysis",
      }),
    ).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Track 17" })).toBeInTheDocument();
    await waitFor(() => {
      expect(countRequests(fetchMock, "/history/tracks/2%3A101%3A1%3A17")).toBe(1);
    });
  });

  test("restores an authenticated session and filters navigation to allowed sections", async () => {
    const session = createSession();

    const fetchMock = mockFetch((input, init) => {
      const url = input.toString();

      if (url.includes("/auth/me")) {
        expect(init?.headers).toMatchObject({
          Authorization: `Bearer ${session.access_token}`,
        });
        return jsonResponse(session);
      }

      if (url.includes("/devices/edge-nodes")) {
        return jsonResponse([]);
      }

      if (url.includes("/devices/cameras")) {
        return jsonResponse([]);
      }

      if (url.includes("/devices/stream-sessions")) {
        return jsonResponse([]);
      }

      if (url.includes("/system/runtime/demo-dataset")) {
        return jsonResponse({
          channel_count: 0,
          channels_by_camera_slug: {},
          dataset_slug: "phase8-demo14-boxmot-baseline",
          manifest_path: "/runtime/demo/results/manifest.json",
        });
      }

      throw new Error(`Unhandled request: ${url}`);
    });

    renderApp(["/devices"], { initialSession: session });

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Device Management",
      }),
    ).toBeInTheDocument();
    expect(screen.getByText("Phase 3 device operations")).toBeInTheDocument();
    expect(
      screen.queryByText(/intentionally a placeholder in Phase 1/i),
    ).not.toBeInTheDocument();

    const navigation = screen.getByRole("navigation");

    expect(within(navigation).getByText("Overview")).toBeInTheDocument();
    expect(within(navigation).getByText("Device Management")).toBeInTheDocument();
    expect(
      within(navigation).queryByText("Realtime Control Tower"),
    ).not.toBeInTheDocument();
    expect(
      within(navigation).queryByText("Historical Analysis"),
    ).not.toBeInTheDocument();
    expect(
      within(navigation).queryByText("Algorithm Lab"),
    ).not.toBeInTheDocument();
    expect(
      within(navigation).queryByText("System Management"),
    ).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(6);
  });

  test("falls back to the first allowed section when an authenticated user opens a blocked route", async () => {
    const session = createSession();

    const fetchMock = mockFetch((input) => {
      const url = input.toString();

      if (url.includes("/auth/me")) {
        return jsonResponse(session);
      }

      if (url.includes("/devices/edge-nodes")) {
        return jsonResponse([]);
      }

      if (url.includes("/devices/cameras")) {
        return jsonResponse([]);
      }

      if (url.includes("/devices/stream-sessions")) {
        return jsonResponse([]);
      }

      if (url.includes("/system/runtime/demo-dataset")) {
        return jsonResponse({
          channel_count: 0,
          channels_by_camera_slug: {},
          dataset_slug: "phase8-demo14-boxmot-baseline",
          manifest_path: "/runtime/demo/results/manifest.json",
        });
      }

      throw new Error(`Unhandled request: ${url}`);
    });

    renderApp(["/system"], { initialSession: session });

    expect(
      await screen.findByRole("heading", { level: 1, name: "Device Management" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Phase 3 device operations")).toBeInTheDocument();
    expect(countRequests(fetchMock, "/devices/cameras")).toBeGreaterThan(0);
  });

  test("routes authenticated users at root to the first functional section instead of placeholder overview", async () => {
    const session = createSession();

    const fetchMock = mockFetch((input) => {
      const url = input.toString();

      if (url.includes("/auth/me")) {
        return jsonResponse(session);
      }

      if (url.includes("/devices/edge-nodes")) {
        return jsonResponse([]);
      }

      if (url.includes("/devices/cameras")) {
        return jsonResponse([]);
      }

      if (url.includes("/devices/stream-sessions")) {
        return jsonResponse([]);
      }

      if (url.includes("/system/runtime/demo-dataset")) {
        return jsonResponse({
          channel_count: 0,
          channels_by_camera_slug: {},
          dataset_slug: "phase8-demo14-boxmot-baseline",
          manifest_path: "/runtime/demo/results/manifest.json",
        });
      }

      throw new Error(`Unhandled request: ${url}`);
    });

    renderApp(["/"], { initialSession: session });

    expect(
      await screen.findByRole("heading", { level: 1, name: "Device Management" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Phase 3 device operations")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(6);
  });

  test("routes authenticated users without shell sections into the protected no-access state", async () => {
    const session = createSession({
      permissions: [],
      sections: [],
    });

    const fetchMock = mockFetch(() => jsonResponse(session));

    renderApp(["/login"], { initialSession: session });

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "No shell sections assigned",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/does not currently map to any frontend section/i),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { level: 1, name: /sign in/i }),
    ).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  test("preserves the cached session when auth restore fails transiently", async () => {
    const session = createSession();

    window.localStorage.setItem(SESSION_STORAGE_KEY, JSON.stringify(session));

    const fetchMock = mockFetch((input) => {
      const url = input.toString();

      if (url.includes("/auth/me")) {
        return jsonResponse(
          { detail: "Service unavailable" },
          { status: 503, statusText: "Service Unavailable" },
        );
      }

      if (url.includes("/devices/edge-nodes")) {
        return jsonResponse([]);
      }

      if (url.includes("/devices/cameras")) {
        return jsonResponse([]);
      }

      if (url.includes("/devices/stream-sessions")) {
        return jsonResponse([]);
      }

      if (url.includes("/system/runtime/demo-dataset")) {
        return jsonResponse({
          channel_count: 0,
          channels_by_camera_slug: {},
          dataset_slug: "phase8-demo14-boxmot-baseline",
          manifest_path: "/runtime/demo/results/manifest.json",
        });
      }

      throw new Error(`Unhandled request: ${url}`);
    });

    renderApp(["/devices"]);

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Device Management",
      }),
    ).toBeInTheDocument();
    expect(screen.getByText("Phase 3 device operations")).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { level: 1, name: /sign in/i }),
    ).not.toBeInTheDocument();
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledTimes(6);
    });
    expect(JSON.parse(window.localStorage.getItem(SESSION_STORAGE_KEY) ?? "null")).toEqual(
      session,
    );
  });

  test("clears the cached session when auth restore returns an invalid payload", async () => {
    const session = createSession();

    window.localStorage.setItem(SESSION_STORAGE_KEY, JSON.stringify(session));

    const fetchMock = mockFetch(() => jsonResponse({ access_token: "broken" }));

    renderApp(["/devices"]);

    expect(
      await screen.findByRole("heading", { level: 1, name: /sign in/i }),
    ).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(window.localStorage.getItem(SESSION_STORAGE_KEY)).toBeNull();
  });

  test("logs in against the auth API and supports logout", async () => {
    const session = createSession({
      permissions: ["system:view"],
      sections: ["system"],
      user: {
        id: 1,
        email: "admin@citymot.io",
        display_name: "Admin User",
        roles: ["admin"],
      },
    });

    const fetchMock = mockFetch((input, init) => {
      expect(input.toString()).toContain("/auth/login");
      expect(init?.method).toBe("POST");
      return jsonResponse(session);
    });

    renderApp(["/login"]);

    fireEvent.change(screen.getByLabelText(/email/i), {
      target: { value: "admin@citymot.io" },
    });
    fireEvent.change(screen.getByLabelText(/password/i), {
      target: { value: "super-secret-pass" },
    });
    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));

    expect(
      await screen.findByRole("heading", { level: 1, name: "System Management" }),
    ).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(2);

    await waitFor(() => {
      expect(window.localStorage.getItem(SESSION_STORAGE_KEY)).toContain(
        '"sections":["system"]',
      );
    });

    fireEvent.click(screen.getByRole("button", { name: /log out/i }));

    expect(
      await screen.findByRole("heading", { level: 1, name: /sign in/i }),
    ).toBeInTheDocument();
    expect(window.localStorage.getItem(SESSION_STORAGE_KEY)).toBeNull();
  });
});
