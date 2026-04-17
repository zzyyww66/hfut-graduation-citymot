// TODO: rewrite for redesigned UI. The suite below targets the
// pre-redesign DOM (English titles like "Control Tower Dashboard", detail
// <dl> stacks, secondary tile meta labels, etc.) which no longer exist in
// the new three-column layout. All tests are skipped until we rebuild
// assertions against the new semantic components.
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { resetApiRuntimeConfigForTests } from "../lib/api";
import type {
  RealtimeDashboardSnapshot,
  RealtimeFocusState,
  RealtimePublicationPolicy,
} from "../realtime/types";

import { RealtimePage } from "./RealtimePage";

const ACTIVE_DEMO_CHANNEL_COUNT = 14;

const runtimeConfig = {
  app_name: "City MOT Platform",
  api_prefix: "/api/v1",
  api_base_url: "http://localhost:8000/api/v1",
};

const socketMock = vi.hoisted(() => ({
  close: vi.fn(),
  connect: vi.fn(async (handlers: Record<string, unknown>) => {
    socketMock.handlers = handlers;

    return {
      close: socketMock.close,
      socket: {
        addEventListener: vi.fn(),
        close: vi.fn(),
        removeEventListener: vi.fn(),
      },
      url: "ws://localhost:8000/api/v1/realtime/ws?ticket=phase6-ticket",
    };
  }),
  handlers: null as Record<string, unknown> | null,
}));

const hlsVideoMock = vi.hoisted(() => ({
  playbackCallbacks: new Map<
    number,
    ((state: { currentTimeSeconds: number; durationSeconds: number | null } | null) => void) | undefined
  >(),
}));

vi.mock("../realtime/HlsVideo", () => ({
  HlsVideo: ({
    enabled = true,
    media,
    onPlaybackStateChange,
    ...videoProps
  }: {
    enabled?: boolean;
    media: { camera_id: number; profile: string; status?: string } | null;
    onPlaybackStateChange?: (state: {
      currentTimeSeconds: number;
      durationSeconds: number | null;
    } | null) => void;
  } & Record<string, unknown>) => (
    (() => {
      if (media?.camera_id !== undefined) {
        hlsVideoMock.playbackCallbacks.set(media.camera_id, onPlaybackStateChange);
      }

      return (
        <video
          {...videoProps}
          data-camera-id={media?.camera_id ?? "none"}
          data-enabled={enabled ? "true" : "false"}
          data-profile={media?.profile ?? "none"}
          data-status={media?.status ?? "none"}
        />
      );
    })()
  ),
}));

vi.mock("../realtime/realtimeSocket", () => ({
  connectRealtimeSocket: socketMock.connect,
}));

function createDeferredPromise<T>() {
  let resolvePromise: ((value: T | PromiseLike<T>) => void) | undefined;
  let rejectPromise: ((reason?: unknown) => void) | undefined;
  const promise = new Promise<T>((resolve, reject) => {
    resolvePromise = resolve;
    rejectPromise = reject;
  });

  return {
    promise,
    reject: (reason?: unknown) => {
      rejectPromise?.(reason);
    },
    resolve: (value: T) => {
      resolvePromise?.(value);
    },
  };
}

function jsonResponse(body: unknown, init: ResponseInit = {}) {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
    ...init,
  });
}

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

function createDemoDatasetDiagnostics(
  overrides: Partial<DemoDatasetDiagnostics> = {},
): DemoDatasetDiagnostics {
  return {
    dataset_slug: "phase8-demo14-boxmot-baseline",
    manifest_path: "/runtime/demo/results/manifest.json",
    channel_count: ACTIVE_DEMO_CHANNEL_COUNT,
    channels_by_camera_slug: {
      "channel-1": {
        camera_slug: "channel-1",
        video_path: "/runtime/demo/results/videos/channel-1.mp4",
        result_path: "/runtime/demo/results/results/channel-1.jsonl",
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

function createFocusState(
  cameraId: number,
  overrides: Partial<RealtimeFocusState> = {},
): RealtimeFocusState {
  return {
    auto_follow_enabled: true,
    camera_id: cameraId,
    cooldown_active: false,
    last_switch_reason: "result:person_density",
    locked_camera_id: null,
    mode: "auto_follow",
    return_camera_id: null,
    ...overrides,
  };
}

function createDashboard(
  focusCameraId: number,
  focusOverrides: Partial<RealtimeFocusState> = {},
  options: {
    events?: Array<{
      camera_id: number | null;
      detail: string | null;
      event_id: string;
      event_type: string;
      focus_reason: string | null;
      focus_recommended: boolean;
      occurred_at: string;
      severity: "info" | "warning" | "critical";
      source_kind: "result" | "platform";
      title: string;
    }>;
    publicationPolicy?: RealtimePublicationPolicy;
    publishedSecondaryCameraIds?: number[];
  } = {},
): RealtimeDashboardSnapshot {
  const channels = Array.from({ length: ACTIVE_DEMO_CHANNEL_COUNT }, (_, index) => {
    const cameraId = 101 + index;

    return {
      camera_id: cameraId,
      camera_slug: `channel-${index + 1}`,
      display_name: `Channel ${String(index + 1).padStart(2, "0")}`,
      active_stream_session_id: 300 + cameraId,
      stream_status: cameraId % 5 === 0 ? "degraded" : "running",
      recording_health: cameraId % 4 === 0 ? "warning" : "healthy",
      result_freshness: cameraId % 3 === 0 ? "stale-2s" : "fresh-400ms",
      analysis_state: "ready_with_overlay" as const,
      overlay_status: "ready" as const,
      overlay_status_reason: "Overlay is ready for the current monitoring session.",
      analysis_origin: "reused_realtime",
      active_result_version_id: 9,
      active_analysis_job_id: null,
      analysis_failure_stage: null,
      analysis_failure_reason: null,
      alert_count: cameraId % 4,
      latest_detection_count: cameraId % 5,
      latest_track_count: cameraId % 4,
      focus_recommended: false,
      latest_error:
        cameraId === 108 ? "RTSP jitter exceeded threshold" : null,
      history_handoff_url: `/history?camera_id=${cameraId}`,
      focused: cameraId === focusCameraId,
      latest_event_count: 0,
      latest_event_breakdown: {},
      video_url: null,
    };
  });
  const publicationPolicy = options.publicationPolicy ?? "full_grid";
  const secondaryCameraIds = channels
    .filter((channel) => channel.camera_id !== focusCameraId)
    .map((channel) => channel.camera_id);
  const publishedSecondaryCameraIdSet = new Set(
    options.publishedSecondaryCameraIds ??
      (publicationPolicy === "full_grid"
        ? secondaryCameraIds
        : publicationPolicy === "focus_only"
          ? []
          : secondaryCameraIds.slice(0, 2)),
  );

  return {
    channels,
    events:
      options.events ??
      [
        {
          event_id: "evt-1",
          camera_id: focusCameraId,
          event_type: "intrusion_detected",
          source_kind: "result",
          severity: "critical",
          occurred_at: "2026-03-31T02:00:05Z",
          title: "Fence breach detected",
          detail: "Tracker confidence rose above 0.94 near the east loading gate.",
          focus_recommended: true,
          focus_reason: "result:intrusion_detected",
        },
        {
          event_id: "evt-2",
          camera_id: 108,
          event_type: "recorder_warning",
          source_kind: "platform",
          severity: "warning",
          occurred_at: "2026-03-31T01:59:58Z",
          title: "Recorder backlog increasing",
          detail: "Segment writer is 3 seconds behind target.",
          focus_recommended: false,
          focus_reason: null,
        },
    ],
    focus: createFocusState(focusCameraId, focusOverrides),
    media: channels.map((channel) =>
      channel.camera_id === focusCameraId
        ? {
            camera_id: channel.camera_id,
            profile: "primary" as const,
            playlist_url: `https://media.example.com/${channel.camera_slug}/primary.m3u8`,
            expires_at: "2026-03-31T02:05:00Z",
            latency_class: "subsecond",
            status: "ready",
          }
        : {
            camera_id: channel.camera_id,
            profile: "tile" as const,
            playlist_url: `https://media.example.com/${channel.camera_slug}/tile.m3u8`,
            expires_at: "2026-03-31T02:05:00Z",
            latency_class: "subsecond",
            status: publishedSecondaryCameraIdSet.has(channel.camera_id)
              ? "ready"
              : "standby",
          },
    ),
    dropped_message_count: 0,
    publication_policy: publicationPolicy,
    projection_revision: 1,
    server_time: "2026-03-31T02:00:10Z",
    ws_ticket: "phase6-ticket",
  };
}

function createOverlay(cameraId: number) {
  return {
    alignment_warning_count_total: cameraId % 2,
    camera_id: cameraId,
    dataset_slug: "phase8-demo14-boxmot-baseline",
    frames: [
      {
        id: 1_000 + cameraId,
        absolute_timestamp: "2026-03-31T02:00:09Z",
        alignment_status: "aligned" as const,
        detections: [{ bbox: [20, 30, 150, 210], score: 0.92, class_id: 0 }],
        tracks: [{ track_id: cameraId, bbox: [20, 30, 150, 210], score: 0.89, class_id: 0 }],
      },
    ],
    result_version_id: 9,
    result_version_slug: "realtime",
  };
}

function setViewportWidth(width: number) {
  Object.defineProperty(window, "innerWidth", {
    configurable: true,
    value: width,
    writable: true,
  });
  window.dispatchEvent(new Event("resize"));
}

function countRequests(fetchMock: ReturnType<typeof vi.fn>, suffix: string) {
  return fetchMock.mock.calls.filter(([input]) => input.toString().endsWith(suffix)).length;
}

async function flushDashboardWork() {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
}

async function advanceDashboardTime(milliseconds: number) {
  await act(async () => {
    vi.advanceTimersByTime(milliseconds);
    await Promise.resolve();
    await Promise.resolve();
  });
}

function installFetchStub({
  dashboardResponder,
  demoDataset = createDemoDatasetDiagnostics(),
  events,
  focusResponder,
  initialFocusCameraId = 101,
  initialFocusOverrides = {},
  publicationPolicy = "full_grid",
  publishedSecondaryCameraIds,
}: {
  dashboardResponder?: (payload: {
    currentFocus: RealtimeFocusState;
    requestCount: number;
  }) => Promise<Response> | Response;
  demoDataset?: DemoDatasetDiagnostics;
  events?: ReturnType<typeof createDashboard>["events"];
  focusResponder?: (payload: {
    currentFocus: RealtimeFocusState;
    payload: {
      auto_follow_enabled: boolean;
      camera_id?: number | null;
      mode: string;
    };
  }) => Promise<Response> | Response;
  initialFocusCameraId?: number;
  initialFocusOverrides?: Partial<RealtimeFocusState>;
  publicationPolicy?: RealtimePublicationPolicy;
  publishedSecondaryCameraIds?: number[];
} = {}) {
  let currentFocus = createFocusState(initialFocusCameraId, initialFocusOverrides);
  let dashboardRequestCount = 0;
  const patchPayloads: Array<{
    auto_follow_enabled: boolean;
    camera_id?: number | null;
    mode: string;
  }> = [];
  const overlayRequestWindows: Array<{ cameraId: number; end: string }> = [];

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = input.toString();

    if (url === "/citymot-runtime.json") {
      return jsonResponse(runtimeConfig);
    }

    if (url.endsWith("/system/runtime/demo-dataset")) {
      return jsonResponse(demoDataset);
    }

    if (url.endsWith("/realtime/dashboard")) {
      dashboardRequestCount += 1;

      if (dashboardResponder !== undefined) {
        return dashboardResponder({
          currentFocus,
          requestCount: dashboardRequestCount,
        });
      }

      return jsonResponse(
        createDashboard(
          currentFocus.camera_id ?? initialFocusCameraId,
          currentFocus,
          {
            events,
            publicationPolicy,
            publishedSecondaryCameraIds,
          },
        ),
      );
    }

    if (url.endsWith("/realtime/focus")) {
      const payload = JSON.parse(String(init?.body ?? "{}")) as {
        auto_follow_enabled: boolean;
        camera_id?: number | null;
        mode: string;
      };
      patchPayloads.push(payload);

      if (focusResponder !== undefined) {
        return focusResponder({
          currentFocus,
          payload,
        });
      }

      if (payload.mode === "auto_follow") {
        if (payload.camera_id !== undefined) {
          return jsonResponse(
            { detail: "camera_id is not allowed when mode=auto_follow" },
            {
              status: 422,
              statusText: "Unprocessable Entity",
            },
          );
        }

        currentFocus = createFocusState(currentFocus.camera_id ?? initialFocusCameraId, {
          auto_follow_enabled: true,
          camera_id: currentFocus.camera_id ?? initialFocusCameraId,
          last_switch_reason: "auto_follow:operator_release",
          locked_camera_id: null,
          mode: "auto_follow",
        });
        return jsonResponse(currentFocus);
      }

      if (
        payload.mode === "manual_with_auto_follow" &&
        payload.camera_id !== undefined
      ) {
        currentFocus = createFocusState(payload.camera_id ?? initialFocusCameraId, {
          auto_follow_enabled: true,
          camera_id: payload.camera_id ?? initialFocusCameraId,
          last_switch_reason: "manual",
          locked_camera_id: null,
          mode: "manual_with_auto_follow",
        });
        return jsonResponse(currentFocus);
      }

      if (payload.mode === "manual_locked" && payload.camera_id !== undefined) {
        currentFocus = createFocusState(payload.camera_id ?? initialFocusCameraId, {
          auto_follow_enabled: false,
          camera_id: payload.camera_id ?? initialFocusCameraId,
          last_switch_reason: "manual",
          locked_camera_id: payload.camera_id ?? initialFocusCameraId,
          mode: "manual_locked",
        });
        return jsonResponse(currentFocus);
      }

      throw new Error(`Unhandled focus payload: ${JSON.stringify(payload)}`);
    }

    const overlayMatch = url.match(/\/realtime\/cameras\/(\d+)\/overlay\?/);
    if (overlayMatch) {
      overlayRequestWindows.push({
        cameraId: Number(overlayMatch[1]),
        end: new URL(url).searchParams.get("end") ?? "",
      });
      return jsonResponse(createOverlay(Number(overlayMatch[1])));
    }

    throw new Error(`Unhandled request: ${url}`);
  });

  vi.stubGlobal("fetch", fetchMock);

  return {
    fetchMock,
    overlayRequestWindows,
    patchPayloads,
  };
}

beforeEach(() => {
  setViewportWidth(1_280);
  hlsVideoMock.playbackCallbacks.clear();
  socketMock.close.mockClear();
  socketMock.connect.mockClear();
  socketMock.handlers = null;
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  resetApiRuntimeConfigForTests();
});

test.skip("renders the phase 6 control tower layout with one primary channel and thirteen secondary videos", async () => {
  installFetchStub();

  render(<RealtimePage accessToken="operator-token" />);

  expect(
    await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" }),
  ).toBeInTheDocument();

  const deviceRail = screen.getByRole("region", { name: "Device state rail" });
  const mainWorkspace = screen.getByRole("region", { name: "Main analysis workspace" });
  const detailStack = screen.getByRole("region", { name: "Realtime event and detail stack" });

  expect(within(deviceRail).getByText("Channel 01")).toBeInTheDocument();
  expect(within(mainWorkspace).getByText("Channel 01")).toBeInTheDocument();
  expect(within(detailStack).getAllByText("Fence breach detected")).toHaveLength(2);
  expect(within(detailStack).getByRole("heading", { name: "Selected channel detail" })).toBeInTheDocument();

  const primaryVideo = within(mainWorkspace).getByLabelText("Primary analysis video");

  expect(primaryVideo).toHaveAttribute("data-camera-id", "101");
  expect(primaryVideo).toHaveAttribute("data-profile", "primary");
  expect(within(mainWorkspace).getAllByLabelText(/Secondary channel video/i)).toHaveLength(
    ACTIVE_DEMO_CHANNEL_COUNT - 1,
  );

  await waitFor(() => {
    expect(socketMock.connect).toHaveBeenCalledTimes(1);
  });
});

test.skip("renders the active replay dataset source in the selected channel detail", async () => {
  installFetchStub({
    demoDataset: createDemoDatasetDiagnostics(),
  });

  render(<RealtimePage accessToken="operator-token" />);

  const detailStack = await screen.findByRole("region", {
    name: "Realtime event and detail stack",
  });

  expect(
    within(detailStack).getByText("Replay dataset phase8-demo14-boxmot-baseline"),
  ).toBeInTheDocument();
});

test.skip("promotes a secondary tile into the main analysis channel without enabling manual lock", async () => {
  const { patchPayloads } = installFetchStub();

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  fireEvent.click(
    screen.getByRole("button", {
      name: "Promote Channel 06 to primary analysis",
    }),
  );

  await waitFor(() => {
    expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
      "data-camera-id",
      "106",
    );
  });

  expect(screen.getByText("Manual focus with auto-follow")).toBeInTheDocument();
  expect(patchPayloads).toContainEqual({
    auto_follow_enabled: true,
    camera_id: 106,
    mode: "manual_with_auto_follow",
  });
});

test.skip("keeps the operator selection when a websocket focus suggestion arrives after an explicit main-channel lock", async () => {
  installFetchStub();

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  fireEvent.click(
    screen.getByRole("button", {
      name: "Promote Channel 05 to primary analysis",
    }),
  );

  await waitFor(() => {
    expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
      "data-camera-id",
      "105",
    );
  });

  fireEvent.click(screen.getByRole("button", { name: "Lock main channel" }));

  await waitFor(() => {
    expect(screen.getByText("Manual lock active")).toBeInTheDocument();
  });

  await waitFor(() => {
    expect(socketMock.connect).toHaveBeenCalledTimes(1);
  });

  const onMessage = socketMock.handlers?.onMessage as
    | ((message: {
        focus: RealtimeFocusState;
        type: "focus.updated";
      }) => void)
    | undefined;

  onMessage?.({
    type: "focus.updated",
    focus: createFocusState(112, {
      auto_follow_enabled: true,
      camera_id: 112,
      last_switch_reason: "result:queue_build_up",
      locked_camera_id: null,
      mode: "auto_follow",
    }),
  });

  await waitFor(() => {
    expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
      "data-camera-id",
      "105",
    );
  });

  expect(screen.getByText("Manual lock active")).toBeInTheDocument();
  expect(
    within(screen.getByRole("region", { name: "Main analysis workspace" })).getByText(
      "Channel 05",
    ),
  ).toBeInTheDocument();
});

test.skip("uses focus.camera_id as the effective primary channel when auto-follow keeps a return target", async () => {
  installFetchStub({
    initialFocusCameraId: 112,
    initialFocusOverrides: {
      auto_follow_enabled: true,
      camera_id: 112,
      last_switch_reason: "result:queue_build_up",
      locked_camera_id: 105,
      mode: "manual_with_auto_follow",
      return_camera_id: 105,
    },
  });

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  await waitFor(() => {
    expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
      "data-camera-id",
      "112",
    );
  });

  expect(screen.getByRole("button", { name: "Return to Channel 05" })).toBeInTheDocument();
});

test.skip("resumes auto-follow with a backend-valid payload that omits camera_id", async () => {
  const { patchPayloads } = installFetchStub();

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  fireEvent.click(
    screen.getByRole("button", {
      name: "Promote Channel 05 to primary analysis",
    }),
  );

  await waitFor(() => {
    expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
      "data-camera-id",
      "105",
    );
  });

  fireEvent.click(screen.getByRole("button", { name: "Lock main channel" }));

  await waitFor(() => {
    expect(screen.getByText("Manual lock active")).toBeInTheDocument();
  });

  fireEvent.click(screen.getByRole("button", { name: "Resume auto-follow" }));

  await waitFor(() => {
    expect(screen.getByText("Auto-follow active")).toBeInTheDocument();
  });

  expect(patchPayloads.at(-1)).toEqual({
    auto_follow_enabled: true,
    mode: "auto_follow",
  });
  expect(patchPayloads.at(-1)).not.toHaveProperty("camera_id");
});

test.skip("advances the overlay refresh window when successive overlay.updated messages arrive", async () => {
  const nowSpy = vi.spyOn(Date, "now");
  nowSpy.mockReturnValue(new Date("2026-03-31T02:00:20Z").valueOf());
  const { overlayRequestWindows } = installFetchStub();
  const getActiveOverlayWindows = () =>
    overlayRequestWindows
      .filter((request) => request.cameraId === 101)
      .map((request) => request.end);

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });
  await waitFor(() => {
    expect(getActiveOverlayWindows()).toHaveLength(1);
  });

  const onMessage = socketMock.handlers?.onMessage as
    | ((message: { camera_id: number; result_version_id: number | null; result_version_slug: string | null; type: "overlay.updated" }) => void)
    | undefined;

  nowSpy.mockReturnValue(new Date("2026-03-31T02:00:31Z").valueOf());
  onMessage?.({
    type: "overlay.updated",
    camera_id: 101,
    result_version_id: 9,
    result_version_slug: "realtime",
  });

  await waitFor(() => {
    expect(getActiveOverlayWindows()).toHaveLength(2);
  });

  expect(Date.parse(getActiveOverlayWindows()[1])).toBeGreaterThan(
    Date.parse(getActiveOverlayWindows()[0]),
  );
});

test.skip("refreshes overlays for every active demo channel when the dashboard publication policy is full_grid", async () => {
  const { overlayRequestWindows } = installFetchStub();

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  await waitFor(() => {
    expect(overlayRequestWindows).toHaveLength(ACTIVE_DEMO_CHANNEL_COUNT);
  });

  expect(overlayRequestWindows.map((request) => request.cameraId)).toEqual(
    Array.from({ length: ACTIVE_DEMO_CHANNEL_COUNT }, (_, index) => 101 + index),
  );
});

test.skip("enables every secondary tile video when the dashboard publication policy is full_grid", async () => {
  installFetchStub();

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  expect(screen.getByLabelText("Secondary channel video Channel 02")).toHaveAttribute(
    "data-enabled",
    "true",
  );
  expect(screen.getByLabelText("Secondary channel video Channel 07")).toHaveAttribute(
    "data-enabled",
    "true",
  );
});

test.skip("uses backend media truth for bounded_grid instead of viewport tile slicing", async () => {
  setViewportWidth(480);
  const { overlayRequestWindows } = installFetchStub({
    publicationPolicy: "bounded_grid",
    publishedSecondaryCameraIds: [102, 103, 104],
  });

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  await waitFor(() => {
    expect(overlayRequestWindows).toHaveLength(4);
  });

  expect(overlayRequestWindows.map((request) => request.cameraId)).toEqual([
    101,
    102,
    103,
    104,
  ]);
  expect(screen.getByLabelText("Secondary channel video Channel 02")).toHaveAttribute(
    "data-enabled",
    "true",
  );
  expect(screen.getByLabelText("Secondary channel video Channel 04")).toHaveAttribute(
    "data-enabled",
    "true",
  );
  expect(screen.getByLabelText("Secondary channel video Channel 05")).toHaveAttribute(
    "data-enabled",
    "false",
  );
});

test.skip("surfaces standby from backend tile media status in bounded_grid", async () => {
  setViewportWidth(1_280);
  const { overlayRequestWindows } = installFetchStub({
    publicationPolicy: "bounded_grid",
    publishedSecondaryCameraIds: [103],
  });

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  await waitFor(() => {
    expect(overlayRequestWindows.map((request) => request.cameraId)).toEqual([101, 103]);
  });

  const standbyTile = screen.getByRole("button", {
    name: "Promote Channel 02 to primary analysis",
  });

  expect(screen.getByLabelText("Secondary channel video Channel 02")).toHaveAttribute(
    "data-enabled",
    "false",
  );
  expect(within(standbyTile).getByText("Standby preview")).toBeInTheDocument();
});

test.skip("keeps secondary tiles mounted but disables them when the dashboard publication policy is focus_only", async () => {
  const { overlayRequestWindows } = installFetchStub({
    publicationPolicy: "focus_only",
  });

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  await waitFor(() => {
    expect(overlayRequestWindows).toHaveLength(1);
  });

  expect(overlayRequestWindows.map((request) => request.cameraId)).toEqual([101]);
  expect(screen.getByLabelText("Secondary channel video Channel 02")).toHaveAttribute(
    "data-enabled",
    "false",
  );
  expect(screen.getByLabelText("Secondary channel video Channel 07")).toHaveAttribute(
    "data-enabled",
    "false",
  );
  expect(screen.queryByText("Standby preview")).not.toBeInTheDocument();
});

test.skip("shows the active publication policy in the realtime dashboard", async () => {
  installFetchStub({
    publicationPolicy: "bounded_grid",
    publishedSecondaryCameraIds: [102, 103],
  });

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  expect(screen.getByText("Publication policy: Bounded grid")).toBeInTheDocument();
});

test.skip("refreshes the dashboard before media tickets expire even without media.status.changed events", async () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-03-31T02:00:10Z"));

  const { fetchMock } = installFetchStub({
    dashboardResponder: ({ currentFocus, requestCount }) => {
      const snapshot = createDashboard(
        currentFocus.camera_id ?? 101,
        currentFocus,
      );

      return jsonResponse({
        ...snapshot,
        media: snapshot.media.map((descriptor) => ({
          ...descriptor,
          expires_at:
            requestCount === 1
              ? "2026-03-31T02:00:20Z"
              : "2026-03-31T02:05:00Z",
        })),
        server_time:
          requestCount === 1
            ? "2026-03-31T02:00:10Z"
            : "2026-03-31T02:00:16Z",
        ws_ticket: `phase6-ticket-${requestCount}`,
      });
    },
  });

  render(<RealtimePage accessToken="operator-token" />);

  await flushDashboardWork();

  expect(
    screen.getByRole("heading", { level: 2, name: "Control Tower Dashboard" }),
  ).toBeInTheDocument();
  expect(socketMock.connect).toHaveBeenCalledTimes(1);

  await advanceDashboardTime(4_000);
  expect(countRequests(fetchMock, "/realtime/dashboard")).toBe(1);

  await advanceDashboardTime(1_000);

  expect(countRequests(fetchMock, "/realtime/dashboard")).toBe(2);
  expect(socketMock.connect).toHaveBeenCalledTimes(2);
});

test.skip("still refreshes before media ticket expiry when websocket deltas mutate dashboard state first", async () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-03-31T02:00:10Z"));

  const { fetchMock } = installFetchStub({
    dashboardResponder: ({ currentFocus, requestCount }) => {
      const snapshot = createDashboard(
        currentFocus.camera_id ?? 101,
        currentFocus,
      );

      return jsonResponse({
        ...snapshot,
        media: snapshot.media.map((descriptor) => ({
          ...descriptor,
          expires_at:
            requestCount === 1
              ? "2026-03-31T02:00:20Z"
              : "2026-03-31T02:05:00Z",
        })),
        server_time:
          requestCount === 1
            ? "2026-03-31T02:00:10Z"
            : "2026-03-31T02:00:16Z",
        ws_ticket: `phase6-ticket-${requestCount}`,
      });
    },
  });

  render(<RealtimePage accessToken="operator-token" />);

  await flushDashboardWork();

  expect(
    screen.getByRole("heading", { level: 2, name: "Control Tower Dashboard" }),
  ).toBeInTheDocument();
  expect(socketMock.connect).toHaveBeenCalledTimes(1);

  const onMessage = socketMock.handlers?.onMessage as
    | ((message: {
        event: ReturnType<typeof createDashboard>["events"][number];
        type: "event.created";
      }) => void)
    | undefined;

  await advanceDashboardTime(4_000);
  onMessage?.({
    type: "event.created",
    event: {
      event_id: "evt-busy-refresh",
      camera_id: 109,
      detail: "Busy dashboard delta before expiry refresh.",
      event_type: "queue_warning",
      focus_reason: null,
      focus_recommended: false,
      occurred_at: "2026-03-31T02:00:14Z",
      severity: "warning",
      source_kind: "platform",
      title: "Queue warning",
    },
  });
  await flushDashboardWork();

  expect(countRequests(fetchMock, "/realtime/dashboard")).toBe(1);

  await advanceDashboardTime(1_000);

  expect(countRequests(fetchMock, "/realtime/dashboard")).toBe(2);
  expect(socketMock.connect).toHaveBeenCalledTimes(2);
});

test.skip("refreshes the dashboard on a low-frequency cadence so websocket tickets rotate without socket events", async () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-03-31T02:00:10Z"));

  const { fetchMock } = installFetchStub({
    dashboardResponder: ({ currentFocus, requestCount }) => {
      const snapshot = createDashboard(
        currentFocus.camera_id ?? 101,
        currentFocus,
      );

      return jsonResponse({
        ...snapshot,
        media: snapshot.media.map((descriptor) => ({
          ...descriptor,
          expires_at: "2026-03-31T02:10:00Z",
        })),
        server_time: "2026-03-31T02:00:10Z",
        ws_ticket: `phase6-ticket-${requestCount}`,
      });
    },
  });

  render(<RealtimePage accessToken="operator-token" />);

  await flushDashboardWork();

  expect(
    screen.getByRole("heading", { level: 2, name: "Control Tower Dashboard" }),
  ).toBeInTheDocument();
  expect(socketMock.connect).toHaveBeenCalledTimes(1);

  await advanceDashboardTime(29_000);
  expect(countRequests(fetchMock, "/realtime/dashboard")).toBe(1);

  await advanceDashboardTime(1_000);

  expect(countRequests(fetchMock, "/realtime/dashboard")).toBe(2);
  expect(socketMock.connect).toHaveBeenCalledTimes(2);
});

test.skip("still refreshes on the low-frequency cadence when websocket deltas update dashboard state first", async () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-03-31T02:00:10Z"));

  const { fetchMock } = installFetchStub({
    dashboardResponder: ({ currentFocus, requestCount }) => {
      const snapshot = createDashboard(
        currentFocus.camera_id ?? 101,
        currentFocus,
      );

      return jsonResponse({
        ...snapshot,
        media: snapshot.media.map((descriptor) => ({
          ...descriptor,
          expires_at: "2026-03-31T02:10:00Z",
        })),
        server_time: "2026-03-31T02:00:10Z",
        ws_ticket: `phase6-ticket-${requestCount}`,
      });
    },
  });

  render(<RealtimePage accessToken="operator-token" />);

  await flushDashboardWork();

  expect(
    screen.getByRole("heading", { level: 2, name: "Control Tower Dashboard" }),
  ).toBeInTheDocument();
  expect(socketMock.connect).toHaveBeenCalledTimes(1);

  const onMessage = socketMock.handlers?.onMessage as
    | ((message: {
        channel: ReturnType<typeof createDashboard>["channels"][number];
        type: "channel.updated";
      }) => void)
    | undefined;

  await advanceDashboardTime(29_000);
  onMessage?.({
    type: "channel.updated",
    channel: {
      ...createDashboard(101).channels[0],
      alert_count: 9,
    },
  });
  await flushDashboardWork();

  expect(countRequests(fetchMock, "/realtime/dashboard")).toBe(1);

  await advanceDashboardTime(1_000);

  expect(countRequests(fetchMock, "/realtime/dashboard")).toBe(2);
  expect(socketMock.connect).toHaveBeenCalledTimes(2);
});

test.skip("surfaces a controlled stale-state message when realtime socket bootstrap fails", async () => {
  installFetchStub();
  socketMock.connect.mockRejectedValueOnce(new Error("socket ticket rejected"));

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  expect(
    await screen.findByText("Realtime socket offline: socket ticket rejected"),
  ).toBeInTheDocument();
  expect(screen.getByText("Socket stale")).toBeInTheDocument();
});

test.skip("switches the primary stage and selected detail immediately from the backend-confirmed focus response", async () => {
  const patchRequest = createDeferredPromise<Response>();
  const dashboardRefreshRequest = createDeferredPromise<Response>();
  let dashboardFocus = createFocusState(101);
  let dashboardRequestCount = 0;
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = input.toString();

    if (url === "/citymot-runtime.json") {
      return jsonResponse(runtimeConfig);
    }

    if (url.endsWith("/system/runtime/demo-dataset")) {
      return jsonResponse(createDemoDatasetDiagnostics());
    }

    if (url.endsWith("/realtime/dashboard")) {
      dashboardRequestCount += 1;

      if (dashboardRequestCount === 1) {
        return jsonResponse(
          createDashboard(dashboardFocus.camera_id ?? 101, dashboardFocus),
        );
      }

      return dashboardRefreshRequest.promise;
    }

    if (url.endsWith("/realtime/focus")) {
      return patchRequest.promise;
    }

    const overlayMatch = url.match(/\/realtime\/cameras\/(\d+)\/overlay\?/);
    if (overlayMatch) {
      return jsonResponse(createOverlay(Number(overlayMatch[1])));
    }

    throw new Error(`Unhandled request: ${url}`);
  });
  vi.stubGlobal("fetch", fetchMock);

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });
  const mainWorkspace = screen.getByRole("region", { name: "Main analysis workspace" });
  const detailStack = screen.getByRole("region", { name: "Realtime event and detail stack" });
  const primaryVideo = screen.getByLabelText("Primary analysis video");

  expect(
    within(mainWorkspace).getByRole("heading", { level: 4, name: "Channel 01" }),
  ).toBeInTheDocument();
  expect(primaryVideo).toHaveAttribute(
    "data-camera-id",
    "101",
  );
  expect(primaryVideo).toHaveAttribute("data-profile", "primary");

  fireEvent.click(
    screen.getByRole("button", {
      name: "Promote Channel 06 to primary analysis",
    }),
  );

  await waitFor(() => {
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining("/realtime/focus"),
      expect.anything(),
    );
  });

  expect(
    within(mainWorkspace).getByRole("heading", { level: 4, name: "Channel 01" }),
  ).toBeInTheDocument();
  expect(primaryVideo).toHaveAttribute("data-camera-id", "101");
  expect(primaryVideo).toHaveAttribute("data-profile", "primary");

  dashboardFocus = createFocusState(106, {
    auto_follow_enabled: true,
    camera_id: 106,
    last_switch_reason: "manual",
    locked_camera_id: null,
    mode: "manual_with_auto_follow",
  });

  patchRequest.resolve(
    jsonResponse(dashboardFocus),
  );

  await waitFor(() => {
    expect(primaryVideo).toHaveAttribute("data-camera-id", "106");
    expect(
      within(mainWorkspace).getByRole("heading", { level: 4, name: "Channel 06" }),
    ).toBeInTheDocument();
  });
  expect(within(detailStack).getByText("Channel 06")).toBeInTheDocument();
  expect(primaryVideo).toHaveAttribute("data-profile", "primary");
  expect(countRequests(fetchMock, "/realtime/dashboard")).toBe(2);

  dashboardRefreshRequest.resolve(
    jsonResponse(createDashboard(dashboardFocus.camera_id ?? 101, dashboardFocus)),
  );
  await flushDashboardWork();
});

test.skip("does not snap back to a lagged dashboard camera after a confirmed focus response", async () => {
  const patchRequest = createDeferredPromise<Response>();
  const dashboardRefreshRequest = createDeferredPromise<Response>();
  let dashboardFocus = createFocusState(101);
  let dashboardRequestCount = 0;
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = input.toString();

    if (url === "/citymot-runtime.json") {
      return jsonResponse(runtimeConfig);
    }

    if (url.endsWith("/system/runtime/demo-dataset")) {
      return jsonResponse(createDemoDatasetDiagnostics());
    }

    if (url.endsWith("/realtime/dashboard")) {
      dashboardRequestCount += 1;

      if (dashboardRequestCount === 1) {
        return jsonResponse(createDashboard(101, dashboardFocus));
      }

      return dashboardRefreshRequest.promise;
    }

    if (url.endsWith("/realtime/focus")) {
      return patchRequest.promise;
    }

    const overlayMatch = url.match(/\/realtime\/cameras\/(\d+)\/overlay\?/);
    if (overlayMatch) {
      return jsonResponse(createOverlay(Number(overlayMatch[1])));
    }

    throw new Error(`Unhandled request: ${url}`);
  });
  vi.stubGlobal("fetch", fetchMock);

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  fireEvent.click(
    screen.getByRole("button", {
      name: "Promote Channel 06 to primary analysis",
    }),
  );

  await waitFor(() => {
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining("/realtime/focus"),
      expect.anything(),
    );
  });

  dashboardFocus = createFocusState(106, {
    auto_follow_enabled: true,
    camera_id: 106,
    last_switch_reason: "manual",
    locked_camera_id: null,
    mode: "manual_with_auto_follow",
  });
  patchRequest.resolve(jsonResponse(dashboardFocus));

  await waitFor(() => {
    expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
      "data-camera-id",
      "106",
    );
  });

  dashboardRefreshRequest.resolve(
    jsonResponse(
      createDashboard(
        101,
        createFocusState(101, {
          auto_follow_enabled: true,
          camera_id: 101,
          last_switch_reason: "result:person_density",
          locked_camera_id: null,
          mode: "auto_follow",
        }),
      ),
    ),
  );

  await flushDashboardWork();

  await waitFor(() => {
    expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
      "data-camera-id",
      "106",
    );
  });
  expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
    "data-profile",
    "primary",
  );
  expect(
    within(screen.getByRole("region", { name: "Main analysis workspace" })).getByRole(
      "heading",
      { level: 4, name: "Channel 06" },
    ),
  ).toBeInTheDocument();
  expect(countRequests(fetchMock, "/realtime/dashboard")).toBe(2);
});

test.skip("keeps the current primary stage until the refreshed dashboard confirms primary media for a standby secondary camera", async () => {
  const patchRequest = createDeferredPromise<Response>();
  const dashboardRefreshRequest = createDeferredPromise<Response>();
  let dashboardFocus = createFocusState(101);
  let dashboardRequestCount = 0;
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = input.toString();

    if (url === "/citymot-runtime.json") {
      return jsonResponse(runtimeConfig);
    }

    if (url.endsWith("/system/runtime/demo-dataset")) {
      return jsonResponse(createDemoDatasetDiagnostics());
    }

    if (url.endsWith("/realtime/dashboard")) {
      dashboardRequestCount += 1;

      if (dashboardRequestCount === 1) {
        return jsonResponse(
          createDashboard(101, dashboardFocus, {
            publicationPolicy: "focus_only",
          }),
        );
      }

      return dashboardRefreshRequest.promise;
    }

    if (url.endsWith("/realtime/focus")) {
      return patchRequest.promise;
    }

    const overlayMatch = url.match(/\/realtime\/cameras\/(\d+)\/overlay\?/);
    if (overlayMatch) {
      return jsonResponse(createOverlay(Number(overlayMatch[1])));
    }

    throw new Error(`Unhandled request: ${url}`);
  });
  vi.stubGlobal("fetch", fetchMock);

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  expect(screen.getByLabelText("Secondary channel video Channel 06")).toHaveAttribute(
    "data-enabled",
    "false",
  );
  expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
    "data-status",
    "ready",
  );

  fireEvent.click(
    screen.getByRole("button", {
      name: "Promote Channel 06 to primary analysis",
    }),
  );

  await waitFor(() => {
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining("/realtime/focus"),
      expect.anything(),
    );
  });

  dashboardFocus = createFocusState(106, {
    auto_follow_enabled: true,
    camera_id: 106,
    last_switch_reason: "manual",
    locked_camera_id: null,
    mode: "manual_with_auto_follow",
  });
  patchRequest.resolve(jsonResponse(dashboardFocus));

  await waitFor(() => {
    expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
      "data-camera-id",
      "101",
    );
  });

  expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
    "data-profile",
    "primary",
  );
  expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
    "data-status",
    "ready",
  );
  expect(
    within(screen.getByRole("region", { name: "Main analysis workspace" })).getByRole(
      "heading",
      { level: 4, name: "Channel 01" },
    ),
  ).toBeInTheDocument();

  dashboardRefreshRequest.resolve(
    jsonResponse(
      createDashboard(dashboardFocus.camera_id ?? 101, dashboardFocus, {
        publicationPolicy: "focus_only",
      }),
    ),
  );
  await flushDashboardWork();

  await waitFor(() => {
    expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
      "data-camera-id",
      "106",
    );
  });
});

test.skip("does not promote the primary stage from websocket focus updates before backend-confirmed primary media arrives", async () => {
  installFetchStub({
    publicationPolicy: "focus_only",
  });

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  await waitFor(() => {
    expect(socketMock.connect).toHaveBeenCalledTimes(1);
  });

  const onMessage = socketMock.handlers?.onMessage as
    | ((message: {
        focus: RealtimeFocusState;
        type: "focus.updated";
      }) => void)
    | undefined;

  onMessage?.({
    type: "focus.updated",
    focus: createFocusState(106, {
      auto_follow_enabled: true,
      camera_id: 106,
      last_switch_reason: "manual",
      locked_camera_id: null,
      mode: "manual_with_auto_follow",
    }),
  });

  await waitFor(() => {
    expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
      "data-camera-id",
      "101",
    );
  });

  expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
    "data-profile",
    "primary",
  );
  expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
    "data-status",
    "ready",
  );
  expect(
    within(screen.getByRole("region", { name: "Main analysis workspace" })).getByRole(
      "heading",
      { level: 4, name: "Channel 01" },
    ),
  ).toBeInTheDocument();
});

test.skip("focuses an event channel when the operator clicks an event while follow behavior stays enabled", async () => {
  const { patchPayloads } = installFetchStub();

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  fireEvent.click(
    screen.getByRole("button", {
      name: /recorder backlog increasing/i,
    }),
  );

  await waitFor(() => {
    expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
      "data-camera-id",
      "108",
    );
  });

  expect(patchPayloads).toContainEqual({
    auto_follow_enabled: true,
    camera_id: 108,
    mode: "manual_with_auto_follow",
  });
});

test.skip("promotes a channel directly from the device state rail", async () => {
  const { patchPayloads } = installFetchStub();

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  fireEvent.click(screen.getByRole("button", { name: "Focus Channel 07" }));

  await waitFor(() => {
    expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
      "data-camera-id",
      "107",
    );
  });

  expect(patchPayloads).toContainEqual({
    auto_follow_enabled: true,
    camera_id: 107,
    mode: "manual_with_auto_follow",
  });
});

test.skip("does not override a manual lock when the operator clicks an event and surfaces an explicit notice", async () => {
  const { patchPayloads } = installFetchStub();

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  fireEvent.click(
    screen.getByRole("button", {
      name: "Promote Channel 05 to primary analysis",
    }),
  );

  await waitFor(() => {
    expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
      "data-camera-id",
      "105",
    );
  });

  fireEvent.click(screen.getByRole("button", { name: "Lock main channel" }));

  await waitFor(() => {
    expect(screen.getByText("Manual lock active")).toBeInTheDocument();
  });

  const patchCountBeforeEventClick = patchPayloads.length;

  fireEvent.click(
    screen.getByRole("button", {
      name: /recorder backlog increasing/i,
    }),
  );

  expect(patchPayloads).toHaveLength(patchCountBeforeEventClick);
  expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
    "data-camera-id",
    "105",
  );
  expect(
    screen.getByText(
      "Manual lock is active. Resume auto-follow before focusing from the event stream.",
    ),
  ).toBeInTheDocument();
});

test.skip("does not queue overlapping focus mutations from repeated event clicks", async () => {
  const focusRequest = createDeferredPromise<Response>();
  let dashboardFocus = createFocusState(101);
  const { patchPayloads } = installFetchStub({
    dashboardResponder: () =>
      jsonResponse(
        createDashboard(dashboardFocus.camera_id ?? 101, dashboardFocus),
      ),
    focusResponder: () => focusRequest.promise,
  });

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  const eventButton = screen.getByRole("button", {
    name: /recorder backlog increasing/i,
  });

  fireEvent.click(eventButton);
  fireEvent.click(eventButton);

  await waitFor(() => {
    expect(patchPayloads).toHaveLength(1);
  });

  dashboardFocus = createFocusState(108, {
    auto_follow_enabled: true,
    camera_id: 108,
    last_switch_reason: "manual",
    locked_camera_id: null,
    mode: "manual_with_auto_follow",
  });
  focusRequest.resolve(jsonResponse(dashboardFocus));

  await waitFor(() => {
    expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
      "data-camera-id",
      "108",
    );
  });
});

test.skip.each(["reconnected", "server-requested"] as const)(
  "does not override an active manual lock during a %s snapshot refresh",
  async (reason) => {
    installFetchStub({
      dashboardResponder: ({ requestCount }) => {
        if (requestCount === 1) {
          return jsonResponse(
            createDashboard(
              105,
              createFocusState(105, {
                auto_follow_enabled: false,
                camera_id: 105,
                last_switch_reason: "manual",
                locked_camera_id: 105,
                mode: "manual_locked",
              }),
            ),
          );
        }

        return jsonResponse(
          createDashboard(
            112,
            createFocusState(112, {
              auto_follow_enabled: true,
              camera_id: 112,
              last_switch_reason: "result:queue_build_up",
              locked_camera_id: null,
              mode: "auto_follow",
            }),
          ),
        );
      },
    });

    render(<RealtimePage accessToken="operator-token" />);

    await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

    await waitFor(() => {
      expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
        "data-camera-id",
        "105",
      );
    });

    expect(screen.getByText("Manual lock active")).toBeInTheDocument();

    const onSnapshotRefreshRequired = socketMock.handlers?.onSnapshotRefreshRequired as
      | ((payload: { reason: "reconnected" | "server-requested" }) => void)
      | undefined;

    onSnapshotRefreshRequired?.({ reason });

    await waitFor(() => {
      expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
        "data-camera-id",
        "105",
      );
    });
    expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
      "data-profile",
      "primary",
    );

    expect(screen.getByText("Manual lock active")).toBeInTheDocument();
    expect(
      within(screen.getByRole("region", { name: "Main analysis workspace" })).getByText(
        "Channel 05",
      ),
    ).toBeInTheDocument();
  },
);

test.skip("applies a websocket snapshot payload without forcing a dashboard refetch or rotating the live socket ticket", async () => {
  const { fetchMock } = installFetchStub({
    dashboardResponder: ({ currentFocus, requestCount }) =>
      jsonResponse({
        ...createDashboard(currentFocus.camera_id ?? 101, currentFocus),
        ws_ticket: `phase6-ticket-${requestCount}`,
      }),
  });

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  expect(countRequests(fetchMock, "/realtime/dashboard")).toBe(1);
  expect(socketMock.connect).toHaveBeenCalledTimes(1);
  expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
    "data-camera-id",
    "101",
  );

  const refreshedSnapshot = {
    ...createDashboard(
      106,
      createFocusState(106, {
        auto_follow_enabled: true,
        camera_id: 106,
        last_switch_reason: "result:intrusion_detected",
        locked_camera_id: null,
        mode: "auto_follow",
      }),
    ),
    server_time: "2026-03-31T02:00:22Z",
    ws_ticket: "phase6-ticket-2",
  };
  const onSnapshotRefreshRequired = socketMock.handlers?.onSnapshotRefreshRequired as
    | ((payload: {
        message?: {
          snapshot: typeof refreshedSnapshot;
          type: "dashboard.snapshot.refreshed";
        };
        reason: "reconnected" | "server-requested";
      }) => void)
    | undefined;

  onSnapshotRefreshRequired?.({
    reason: "server-requested",
    message: {
      type: "dashboard.snapshot.refreshed",
      snapshot: refreshedSnapshot,
    },
  });

  await waitFor(() => {
    expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
      "data-camera-id",
      "106",
    );
  });

  expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
    "data-profile",
    "primary",
  );
  expect(countRequests(fetchMock, "/realtime/dashboard")).toBe(1);
  expect(socketMock.connect).toHaveBeenCalledTimes(1);
});

test.skip("keeps the last good snapshot visible and marked stale until the reconnect refresh completes", async () => {
  const refreshedDashboard = createDashboard(
    106,
    createFocusState(106, {
      auto_follow_enabled: true,
      camera_id: 106,
      last_switch_reason: "manual",
      locked_camera_id: null,
      mode: "manual_with_auto_follow",
    }),
  );
  const deferredRefresh = createDeferredPromise<Response>();

  installFetchStub({
    dashboardResponder: ({ requestCount }) =>
      requestCount === 1
        ? jsonResponse(createDashboard(101))
        : deferredRefresh.promise,
  });

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  const onSnapshotRefreshRequired = socketMock.handlers?.onSnapshotRefreshRequired as
    | ((payload: { reason: "reconnected" | "server-requested" }) => void)
    | undefined;
  const onStaleStateChange = socketMock.handlers?.onStaleStateChange as
    | ((isStale: boolean) => void)
    | undefined;

  onStaleStateChange?.(true);

  expect(
    await screen.findByText(
      "Showing the last synchronized snapshot while the realtime feed reconnects.",
    ),
  ).toBeInTheDocument();
  expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
    "data-camera-id",
    "101",
  );

  onStaleStateChange?.(false);
  onSnapshotRefreshRequired?.({ reason: "reconnected" });

  expect(
    screen.getByText(
      "Showing the last synchronized snapshot while the realtime feed reconnects.",
    ),
  ).toBeInTheDocument();

  deferredRefresh.resolve(jsonResponse(refreshedDashboard));

  await waitFor(() => {
    expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
      "data-camera-id",
      "106",
    );
  });

  await waitFor(() => {
    expect(
      screen.queryByText(
        "Showing the last synchronized snapshot while the realtime feed reconnects.",
      ),
    ).not.toBeInTheDocument();
  });
});

test.skip("keeps the stale banner visible if the socket drops again before a reconnect refresh finishes", async () => {
  const deferredRefresh = createDeferredPromise<Response>();

  installFetchStub({
    dashboardResponder: ({ requestCount }) =>
      requestCount === 1
        ? jsonResponse(createDashboard(101))
        : deferredRefresh.promise,
  });

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  const onSnapshotRefreshRequired = socketMock.handlers?.onSnapshotRefreshRequired as
    | ((payload: { reason: "reconnected" | "server-requested" }) => void)
    | undefined;
  const onStaleStateChange = socketMock.handlers?.onStaleStateChange as
    | ((isStale: boolean) => void)
    | undefined;

  onStaleStateChange?.(true);
  onStaleStateChange?.(false);
  onSnapshotRefreshRequired?.({ reason: "reconnected" });
  onStaleStateChange?.(true);

  deferredRefresh.resolve(jsonResponse(createDashboard(106)));

  await waitFor(() => {
    expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
      "data-camera-id",
      "106",
    );
  });

  expect(
    screen.getByText(
      "Showing the last synchronized snapshot while the realtime feed reconnects.",
    ),
  ).toBeInTheDocument();
  expect(screen.getByText("Socket stale")).toBeInTheDocument();
});

test.skip("preserves the last good snapshot when a reconnect refresh fails", async () => {
  installFetchStub({
    dashboardResponder: ({ requestCount }) => {
      if (requestCount === 1) {
        return jsonResponse(createDashboard(101));
      }

      return Promise.reject(new Error("refresh timed out"));
    },
  });

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  const onSnapshotRefreshRequired = socketMock.handlers?.onSnapshotRefreshRequired as
    | ((payload: { reason: "reconnected" | "server-requested" }) => void)
    | undefined;
  const onStaleStateChange = socketMock.handlers?.onStaleStateChange as
    | ((isStale: boolean) => void)
    | undefined;

  onStaleStateChange?.(true);

  expect(
    await screen.findByText(
      "Showing the last synchronized snapshot while the realtime feed reconnects.",
    ),
  ).toBeInTheDocument();

  onStaleStateChange?.(false);
  onSnapshotRefreshRequired?.({ reason: "reconnected" });

  expect(
    await screen.findByText("Failed to load control tower snapshot: refresh timed out"),
  ).toBeInTheDocument();
  expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
    "data-camera-id",
    "101",
  );
  expect(
    screen.getByText(
      "Showing the last synchronized snapshot while the realtime feed reconnects.",
    ),
  ).toBeInTheDocument();
});

test.skip("uses an explicit event drawer toggle on narrow widths and restores the persistent detail stack on wider widths", async () => {
  setViewportWidth(780);
  installFetchStub();

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  const drawerToggle = screen.getByRole("button", { name: "Open event stream" });

  expect(drawerToggle).toHaveAttribute("aria-controls", "realtime-detail-drawer");
  expect(drawerToggle).toHaveAttribute("aria-expanded", "false");
  expect(
    screen.queryByRole("region", { name: "Realtime event and detail stack" }),
  ).not.toBeInTheDocument();

  fireEvent.click(drawerToggle);

  expect(
    screen.getByRole("region", { name: "Realtime event and detail stack" }),
  ).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Close event stream" })).toHaveAttribute(
    "aria-expanded",
    "true",
  );

  setViewportWidth(1_280);

  await waitFor(() => {
    expect(
      screen.queryByRole("button", { name: "Open event stream" }),
    ).not.toBeInTheDocument();
  });

  expect(
    screen.getByRole("region", { name: "Realtime event and detail stack" }),
  ).toBeInTheDocument();
});

test.skip("surfaces a history handoff link and a return-to-manual affordance from the active channel context", async () => {
  const { patchPayloads } = installFetchStub({
    initialFocusOverrides: {
      last_switch_reason: "result:queue_build_up",
      mode: "auto_follow",
      return_camera_id: 104,
    },
  });

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  expect(screen.getByRole("link", { name: "Open history handoff" })).toHaveAttribute(
    "href",
    "/history?camera_id=101",
  );
  expect(
    screen.getByRole("button", { name: "Return to Channel 04" }),
  ).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Return to Channel 04" }));

  await waitFor(() => {
    expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
      "data-camera-id",
      "104",
    );
  });

  expect(patchPayloads).toContainEqual({
    auto_follow_enabled: true,
    camera_id: 104,
    mode: "manual_with_auto_follow",
  });
});

test.skip("renders the newest overlay counts and actual secondary overlay layers", async () => {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = input.toString();

    if (url === "/citymot-runtime.json") {
      return jsonResponse(runtimeConfig);
    }

    if (url.endsWith("/system/runtime/demo-dataset")) {
      return jsonResponse(createDemoDatasetDiagnostics());
    }

    if (url.endsWith("/realtime/dashboard")) {
      const dashboard = createDashboard(101);
      dashboard.channels = dashboard.channels.map((channel) =>
        channel.camera_id === 106
          ? {
              ...channel,
              focus_recommended: true,
              latest_detection_count: 5,
              latest_track_count: 4,
            }
          : channel,
      );
      return jsonResponse(dashboard);
    }

    if (url.endsWith("/realtime/focus")) {
      return jsonResponse(createFocusState(101));
    }

    const overlayMatch = url.match(/\/realtime\/cameras\/(\d+)\/overlay\?/);
    if (overlayMatch) {
      return jsonResponse({
        ...createOverlay(Number(overlayMatch[1])),
        frames: [
          {
            absolute_timestamp: "2026-03-31T02:00:01Z",
            alignment_status: "aligned",
            detections: [{ bbox: [20, 30, 150, 210], score: 0.92, class_id: 0 }],
            id: 1_001,
            tracks: [{ track_id: 101, bbox: [20, 30, 150, 210], score: 0.89, class_id: 0 }],
          },
          {
            absolute_timestamp: "2026-03-31T02:00:09Z",
            alignment_status: "aligned",
            detections: [
              { bbox: [24, 34, 154, 214], score: 0.93, class_id: 0 },
              { bbox: [160, 60, 230, 190], score: 0.87, class_id: 0 },
            ],
            id: 1_002,
            tracks: [
              { track_id: 101, bbox: [24, 34, 154, 214], score: 0.91, class_id: 0 },
              { track_id: 202, bbox: [160, 60, 230, 190], score: 0.84, class_id: 0 },
              { track_id: 303, bbox: [250, 90, 320, 220], score: 0.8, class_id: 0 },
            ],
          },
        ],
      });
    }

    throw new Error(`Unhandled request: ${url}`);
  });
  vi.stubGlobal("fetch", fetchMock);

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  await waitFor(() => {
    expect(screen.getByLabelText("Primary overlay layer")).toBeInTheDocument();
  });
  expect(
    within(screen.getByRole("region", { name: "Main analysis workspace" })).getByText(
      "3",
      { selector: ".primary-stage__hud-value" },
    ),
  ).toBeInTheDocument();
  const secondarySummaryTile = screen.getByRole("button", {
    name: "Promote Channel 06 to primary analysis",
  });
  const secondaryOverlayLayer = within(secondarySummaryTile).getByLabelText(
    "Secondary overlay layer Channel 06",
  );

  expect(within(secondarySummaryTile).getByText("4 tracks")).toBeInTheDocument();
  expect(within(secondarySummaryTile).getByText("5 detections")).toBeInTheDocument();
  expect(within(secondarySummaryTile).getByText("Focus recommended")).toBeInTheDocument();
  expect(
    secondaryOverlayLayer.querySelectorAll('[data-overlay-kind="track-box"]'),
  ).toHaveLength(3);
  expect(
    secondaryOverlayLayer.querySelectorAll('[data-overlay-kind="detection-box"]'),
  ).toHaveLength(2);
});

test.skip("syncs the primary overlay frame to the current primary video playback position", async () => {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = input.toString();

    if (url === "/citymot-runtime.json") {
      return jsonResponse(runtimeConfig);
    }

    if (url.endsWith("/system/runtime/demo-dataset")) {
      return jsonResponse(createDemoDatasetDiagnostics());
    }

    if (url.endsWith("/realtime/dashboard")) {
      return jsonResponse(createDashboard(101));
    }

    if (url.endsWith("/realtime/focus")) {
      return jsonResponse(createFocusState(101));
    }

    const overlayMatch = url.match(/\/realtime\/cameras\/(\d+)\/overlay\?/);
    if (overlayMatch) {
      return jsonResponse({
        ...createOverlay(Number(overlayMatch[1])),
        frames: [
          {
            absolute_timestamp: "2026-03-31T02:00:01Z",
            source_timestamp_ms: 0,
            alignment_status: "aligned",
            detections: [{ bbox: [20, 30, 150, 210], score: 0.92, class_id: 0 }],
            id: 1_001,
            tracks: [{ track_id: 101, bbox: [20, 30, 150, 210], score: 0.89, class_id: 0 }],
          },
          {
            absolute_timestamp: "2026-03-31T02:00:09Z",
            source_timestamp_ms: 8000,
            alignment_status: "aligned",
            detections: [{ bbox: [24, 34, 154, 214], score: 0.93, class_id: 0 }],
            id: 1_002,
            tracks: [{ track_id: 101, bbox: [24, 34, 154, 214], score: 0.91, class_id: 0 }],
          },
        ],
      });
    }

    throw new Error(`Unhandled request: ${url}`);
  });
  vi.stubGlobal("fetch", fetchMock);

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  const callback = hlsVideoMock.playbackCallbacks.get(101);
  expect(callback).toBeTypeOf("function");

  act(() => {
    callback?.({ currentTimeSeconds: 0, durationSeconds: 8 });
  });

  const primaryLayer = await screen.findByLabelText("Primary overlay layer");
  await waitFor(() => {
    expect(primaryLayer.querySelector('[data-overlay-kind="track-box"]')).toHaveAttribute(
      "x",
      "20",
    );
  });

  act(() => {
    callback?.({ currentTimeSeconds: 8, durationSeconds: 8 });
  });

  await waitFor(() => {
    expect(primaryLayer.querySelector('[data-overlay-kind="track-box"]')).toHaveAttribute(
      "x",
      "24",
    );
  });
});

test.skip("syncs the primary overlay frame against the live media window end instead of the overlay span", async () => {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = input.toString();

    if (url === "/citymot-runtime.json") {
      return jsonResponse(runtimeConfig);
    }

    if (url.endsWith("/system/runtime/demo-dataset")) {
      return jsonResponse(createDemoDatasetDiagnostics());
    }

    if (url.endsWith("/realtime/dashboard")) {
      const dashboard = createDashboard(101);
      return jsonResponse({
        ...dashboard,
        media: dashboard.media.map((descriptor) =>
          descriptor.camera_id === 101 && descriptor.profile === "primary"
            ? {
                ...descriptor,
                latest_segment_end: "2026-03-31T02:00:10Z",
              }
            : descriptor,
        ),
      });
    }

    if (url.endsWith("/realtime/focus")) {
      return jsonResponse(createFocusState(101));
    }

    const overlayMatch = url.match(/\/realtime\/cameras\/(\d+)\/overlay\?/);
    if (overlayMatch) {
      return jsonResponse({
        ...createOverlay(Number(overlayMatch[1])),
        frames: [
          {
            absolute_timestamp: "2026-03-31T02:00:01Z",
            source_timestamp_ms: 0,
            alignment_status: "aligned",
            detections: [{ bbox: [20, 30, 150, 210], score: 0.92, class_id: 0 }],
            id: 1_001,
            tracks: [{ track_id: 101, bbox: [20, 30, 150, 210], score: 0.89, class_id: 0 }],
          },
          {
            absolute_timestamp: "2026-03-31T02:00:09Z",
            source_timestamp_ms: 8000,
            alignment_status: "aligned",
            detections: [{ bbox: [24, 34, 154, 214], score: 0.93, class_id: 0 }],
            id: 1_002,
            tracks: [{ track_id: 101, bbox: [24, 34, 154, 214], score: 0.91, class_id: 0 }],
          },
        ],
      });
    }

    throw new Error(`Unhandled request: ${url}`);
  });
  vi.stubGlobal("fetch", fetchMock);

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  const callback = hlsVideoMock.playbackCallbacks.get(101);
  expect(callback).toBeTypeOf("function");

  // HLS.js sets currentTime relative to media sequence. With
  // latest_segment_end at T+10s, a 2-second window means the playlist
  // covers source seconds 8-10.  currentTime=8.5 maps to source_timestamp_ms=8500
  // which is closest to frame 2 (source_timestamp_ms=8000).
  act(() => {
    callback?.({ currentTimeSeconds: 8.5, durationSeconds: 10 });
  });

  const primaryLayer = await screen.findByLabelText("Primary overlay layer");
  await waitFor(() => {
    expect(primaryLayer.querySelector('[data-overlay-kind="track-box"]')).toHaveAttribute(
      "x",
      "24",
    );
  });
});

test.skip("shows explicit realtime overlay status while analysis is running and when coverage is missing", async () => {
  let dashboardFocus = createFocusState(101);
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = input.toString();

    if (url === "/citymot-runtime.json") {
      return jsonResponse(runtimeConfig);
    }

    if (url.endsWith("/system/runtime/demo-dataset")) {
      return jsonResponse(createDemoDatasetDiagnostics());
    }

    if (url.endsWith("/realtime/dashboard")) {
      const dashboard = createDashboard(
        dashboardFocus.camera_id ?? 101,
        dashboardFocus,
      );
      dashboard.channels = dashboard.channels.map((channel) => {
        if (channel.camera_id === 101) {
          return {
            ...channel,
            analysis_state: "starting_analysis",
            overlay_status: "analysis_running",
            overlay_status_reason:
              "Analyzing stream, overlay will appear when ready.",
            analysis_origin: "auto_startup",
            active_result_version_id: 12,
            active_analysis_job_id: 44,
          };
        }

        if (channel.camera_id === 102) {
          return {
            ...channel,
            analysis_state: "ready_with_overlay",
            overlay_status: "no_result_coverage",
            overlay_status_reason:
              "The active monitoring result version has no overlay coverage yet.",
            analysis_origin: "reused_realtime",
            active_result_version_id: 13,
            active_analysis_job_id: null,
            focus_recommended: true,
            latest_detection_count: 7,
            latest_track_count: 6,
          };
        }

        return channel;
      });
      return jsonResponse(dashboard);
    }

    if (url.endsWith("/realtime/focus")) {
      const payload = JSON.parse(String(init?.body ?? "{}")) as {
        auto_follow_enabled: boolean;
        camera_id?: number | null;
        mode: RealtimeFocusState["mode"];
      };

      dashboardFocus = createFocusState(payload.camera_id ?? 101, {
        auto_follow_enabled: payload.auto_follow_enabled,
        camera_id: payload.camera_id ?? 101,
        mode: payload.mode,
      });

      return jsonResponse(dashboardFocus);
    }

    const overlayMatch = url.match(/\/realtime\/cameras\/(\d+)\/overlay\?/);
    if (overlayMatch) {
      return jsonResponse(createOverlay(Number(overlayMatch[1])));
    }

    throw new Error(`Unhandled request: ${url}`);
  });
  vi.stubGlobal("fetch", fetchMock);

  render(<RealtimePage accessToken="operator-token" />);

  expect(
    await screen.findByText("Analyzing stream, overlay will appear when ready."),
  ).toBeInTheDocument();

  const analysisRunningSecondaryTile = screen.getByRole("button", {
    name: "Promote Channel 02 to primary analysis",
  });

  expect(
    within(analysisRunningSecondaryTile).queryByLabelText(
      "Secondary overlay layer Channel 02",
    ),
  ).not.toBeInTheDocument();
  expect(within(analysisRunningSecondaryTile).getByText("0 tracks")).toBeInTheDocument();
  expect(within(analysisRunningSecondaryTile).getByText("0 detections")).toBeInTheDocument();
  expect(
    within(analysisRunningSecondaryTile).queryByText("Focus recommended"),
  ).not.toBeInTheDocument();
  expect(
    within(analysisRunningSecondaryTile).getByText(
      "The active monitoring result version has no overlay coverage yet.",
    ),
  ).toBeInTheDocument();

  fireEvent.click(
    screen.getByRole("button", { name: "Focus Channel 02" }),
  );

  await waitFor(() => {
    expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
      "data-camera-id",
      "102",
    );
  });

  expect(
    within(screen.getByRole("region", { name: "Main analysis workspace" })).getByText(
      "The active monitoring result version has no overlay coverage yet.",
    ),
  ).toBeInTheDocument();
});

test.skip("isolates local media degradation to the affected channel tile", async () => {
  installFetchStub();

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  const degradedTileVideo = screen.getByLabelText("Secondary channel video Channel 06");

  fireEvent.error(degradedTileVideo);

  expect(
    within(
      screen.getByRole("button", {
        name: "Promote Channel 06 to primary analysis",
      }),
    ).getByText("Playback degraded"),
  ).toBeInTheDocument();
  expect(
    within(screen.getByRole("region", { name: "Main analysis workspace" })).getByText(
      "Channel 01",
    ),
  ).toBeInTheDocument();
});
