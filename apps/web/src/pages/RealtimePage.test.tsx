import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { resetApiRuntimeConfigForTests } from "../lib/api";
import type { RealtimeFocusState } from "../realtime/types";

import { RealtimePage } from "./RealtimePage";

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

vi.mock("../realtime/HlsVideo", () => ({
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
) {
  const channels = Array.from({ length: 16 }, (_, index) => {
    const cameraId = 101 + index;

    return {
      camera_id: cameraId,
      camera_slug: `channel-${index + 1}`,
      display_name: `Channel ${String(index + 1).padStart(2, "0")}`,
      active_stream_session_id: 300 + cameraId,
      stream_status: cameraId % 5 === 0 ? "degraded" : "running",
      recording_health: cameraId % 4 === 0 ? "warning" : "healthy",
      result_freshness: cameraId % 3 === 0 ? "stale-2s" : "fresh-400ms",
      alert_count: cameraId % 4,
      latest_error:
        cameraId === 108 ? "RTSP jitter exceeded threshold" : null,
      history_handoff_url: `/history?camera_id=${cameraId}`,
      focused: cameraId === focusCameraId,
    };
  });

  return {
    channels,
    events: [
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
    media: [
      ...channels.map((channel) => ({
        camera_id: channel.camera_id,
        profile: "tile" as const,
        playlist_url: `https://media.example.com/${channel.camera_slug}/tile.m3u8`,
        expires_at: "2026-03-31T02:05:00Z",
        latency_class: "subsecond",
        status: "ready",
      })),
      {
        camera_id: focusCameraId,
        profile: "primary" as const,
        playlist_url: `https://media.example.com/channel-${focusCameraId}/primary.m3u8`,
        expires_at: "2026-03-31T02:05:00Z",
        latency_class: "subsecond",
        status: "ready",
      },
    ],
    server_time: "2026-03-31T02:00:10Z",
    ws_ticket: "phase6-ticket",
  };
}

function createOverlay(cameraId: number) {
  return {
    alignment_warning_count_total: cameraId % 2,
    camera_id: cameraId,
    dataset_slug: "city-demo-16",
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

function installFetchStub(initialFocusCameraId = 101) {
  let currentFocus = createFocusState(initialFocusCameraId);
  const patchPayloads: Array<{
    auto_follow_enabled: boolean;
    camera_id?: number | null;
    mode: string;
  }> = [];
  const overlayRequestWindows: string[] = [];

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = input.toString();

    if (url === "/citymot-runtime.json") {
      return jsonResponse(runtimeConfig);
    }

    if (url.endsWith("/realtime/dashboard")) {
      return jsonResponse(
        createDashboard(currentFocus.camera_id ?? initialFocusCameraId, currentFocus),
      );
    }

    if (url.endsWith("/realtime/focus")) {
      const payload = JSON.parse(String(init?.body ?? "{}")) as {
        auto_follow_enabled: boolean;
        camera_id?: number | null;
        mode: string;
      };
      patchPayloads.push(payload);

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

      currentFocus = createFocusState(payload.camera_id ?? initialFocusCameraId, {
        auto_follow_enabled: true,
        camera_id: payload.camera_id ?? initialFocusCameraId,
        last_switch_reason: "auto_follow:operator_release",
        locked_camera_id: null,
        mode: "auto_follow",
      });
      return jsonResponse(currentFocus);
    }

    const overlayMatch = url.match(/\/realtime\/cameras\/(\d+)\/overlay\?/);
    if (overlayMatch) {
      overlayRequestWindows.push(new URL(url).searchParams.get("end") ?? "");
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

test("renders the phase 6 control tower layout with one primary channel and fifteen secondary videos", async () => {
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
  expect(within(mainWorkspace).getAllByLabelText(/Secondary channel video/i)).toHaveLength(15);

  await waitFor(() => {
    expect(socketMock.connect).toHaveBeenCalledTimes(1);
  });
});

test("promotes a secondary tile into the main analysis channel without enabling manual lock", async () => {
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

test("keeps the operator selection when a websocket focus suggestion arrives after an explicit main-channel lock", async () => {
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

test("advances the overlay refresh window when successive overlay.updated messages arrive", async () => {
  const nowSpy = vi.spyOn(Date, "now");
  nowSpy.mockReturnValue(new Date("2026-03-31T02:00:20Z").valueOf());
  const { overlayRequestWindows } = installFetchStub();

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });
  await waitFor(() => {
    expect(overlayRequestWindows).toHaveLength(1);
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
    expect(overlayRequestWindows).toHaveLength(2);
  });

  expect(Date.parse(overlayRequestWindows[1])).toBeGreaterThan(
    Date.parse(overlayRequestWindows[0]),
  );
});

test("surfaces a controlled stale-state message when realtime socket bootstrap fails", async () => {
  installFetchStub();
  socketMock.connect.mockRejectedValueOnce(new Error("socket ticket rejected"));

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  expect(
    await screen.findByText("Realtime socket offline: socket ticket rejected"),
  ).toBeInTheDocument();
  expect(screen.getByText("Socket stale")).toBeInTheDocument();
});

test("uses the selected camera media during optimistic promotion so the primary stage stays camera-consistent", async () => {
  const patchRequest = createDeferredPromise<Response>();
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = input.toString();

    if (url === "/citymot-runtime.json") {
      return jsonResponse(runtimeConfig);
    }

    if (url.endsWith("/realtime/dashboard")) {
      return jsonResponse(createDashboard(101));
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
  expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
    "data-camera-id",
    "101",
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

  expect(
    within(screen.getByRole("region", { name: "Main analysis workspace" })).getByText(
      "Channel 06",
    ),
  ).toBeInTheDocument();
  expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
    "data-camera-id",
    "106",
  );
  expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
    "data-profile",
    "tile",
  );

  patchRequest.resolve(
    jsonResponse(
      createFocusState(106, {
        auto_follow_enabled: true,
        camera_id: 106,
        last_switch_reason: "manual",
        locked_camera_id: null,
        mode: "manual_with_auto_follow",
      }),
    ),
  );

  await waitFor(() => {
    expect(screen.getByLabelText("Primary analysis video")).toHaveAttribute(
      "data-camera-id",
      "106",
    );
  });
});
