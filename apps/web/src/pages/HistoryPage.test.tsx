import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useNavigate } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";

import { resetApiRuntimeConfigForTests } from "../lib/api";
import type {
  HistoryExportAsset,
  HistoryExportJob,
  HistoryMediaDescriptor,
  HistoryOverlay,
  HistoryTimeline,
  HistoryWorkspaceChannel,
  HistoryWorkspaceSnapshot,
} from "../history/types";

vi.mock("../realtime/HlsVideo", () => ({
  HlsVideo: ({
    media,
    ...videoProps
  }: {
    media: { camera_id: number; profile: string; status: string } | null;
  } & Record<string, unknown>) => (
    <video
      {...videoProps}
      data-camera-id={media?.camera_id ?? "none"}
      data-profile={media?.profile ?? "none"}
      data-status={media?.status ?? "none"}
    />
  ),
}));

vi.mock("../realtime/RealtimeOverlayLayer", () => ({
  RealtimeOverlayLayer: ({
    ariaLabel,
    className,
    overlay,
  }: {
    ariaLabel: string;
    className?: string;
    overlay: { camera_id: number; frames: Array<{ alignment_status: string }> };
  }) => (
    <svg
      aria-label={ariaLabel}
      className={className}
      data-alignment-status={overlay.frames.at(-1)?.alignment_status ?? "missing"}
      data-camera-id={overlay.camera_id}
      data-testid={`history-overlay-${overlay.camera_id}`}
      role="img"
    />
  ),
}));

import { HistoryPage } from "./HistoryPage";

const runtimeConfig = {
  app_name: "City MOT Platform",
  api_prefix: "/api/v1",
  api_base_url: "http://localhost:8000/api/v1",
};

const DEFAULT_ANCHOR = "2026-03-30T08:00:12Z";
const SHIFTED_ANCHOR = "2026-03-30T08:00:18Z";
const WINDOW_START = "2026-03-30T08:00:00Z";
const WINDOW_END = "2026-03-30T08:00:30Z";

function jsonResponse(body: unknown, init: ResponseInit = {}) {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: {
      "Content-Type": "application/json",
    },
    ...init,
  });
}

function createMedia(
  cameraId: number,
  profile: HistoryMediaDescriptor["profile"],
  overrides: Partial<HistoryMediaDescriptor> = {},
): HistoryMediaDescriptor {
  return {
    camera_id: cameraId,
    expires_at: "2026-03-30T08:05:00Z",
    playlist_url: `/api/v1/history/media/cameras/${cameraId}/${profile}/index.m3u8?ticket=phase7`,
    profile,
    status: "ready",
    ...overrides,
  };
}

function createChannel(
  cameraId: number,
  profile: HistoryMediaDescriptor["profile"],
  overrides: Partial<HistoryWorkspaceChannel> = {},
): HistoryWorkspaceChannel {
  const { media: mediaOverrides, ...channelOverrides } = overrides;

  return {
    anchor_label: "Shared anchor ready",
    camera_id: cameraId,
    camera_slug: `camera-${cameraId}`,
    channel_state: "ready",
    display_name: `Camera ${cameraId}`,
    focused: profile === "primary",
    overlay_state: "ready",
    recording_state: "ready",
    ...channelOverrides,
    media: {
      ...createMedia(cameraId, profile),
      ...(mediaOverrides ?? {}),
    },
  };
}

function createOverlay(
  cameraId: number,
  alignmentStatus: "aligned" | "unaligned" = "aligned",
  frameCount = 1,
): HistoryOverlay {
  return {
    alignment_warning_count_total: alignmentStatus === "unaligned" ? 1 : 0,
    camera_id: cameraId,
    dataset_slug: "phase7-demo",
    frames:
      frameCount === 0
        ? []
        : [
            {
              absolute_timestamp: DEFAULT_ANCHOR,
              alignment_status: alignmentStatus,
              detections: [{ bbox: [10, 20, 60, 90], class_id: 0, score: 0.7 }],
              id: cameraId * 10,
              tracks: [
                {
                  bbox: [12, 22, 58, 88],
                  class_id: 0,
                  score: 0.82,
                  track_id: cameraId,
                },
              ],
            },
          ],
    result_version_id: 9,
    result_version_slug: "phase7",
  };
}

function createTimeline(
  cameraId: number,
  items: HistoryTimeline["items"],
  anchorAt = DEFAULT_ANCHOR,
): HistoryTimeline {
  return {
    alignment_warning_count_total: 0,
    anchor_at: anchorAt,
    camera_id: cameraId,
    items,
  };
}

function createHistoryWorkspace(
  overrides: Partial<HistoryWorkspaceSnapshot> = {},
): HistoryWorkspaceSnapshot {
  const primaryChannel = overrides.primary_channel ?? createChannel(101, "primary");
  const secondaryChannels = overrides.secondary_channels ?? [];
  const availableCameras = overrides.available_cameras ?? [
    {
      camera_id: primaryChannel.camera_id,
      camera_slug: primaryChannel.camera_slug,
      display_name: primaryChannel.display_name,
    },
    ...secondaryChannels.map((channel) => ({
      camera_id: channel.camera_id,
      camera_slug: channel.camera_slug,
      display_name: channel.display_name,
    })),
  ];

  return {
    available_cameras: availableCameras,
    detail_summary: overrides.detail_summary ?? {
      alignment_warning_count_total: 0,
      anchor_at: DEFAULT_ANCHOR,
      notes: [],
      primary_camera_id: primaryChannel.camera_id,
      primary_camera_name: primaryChannel.display_name,
      result_version_id: null,
      result_version_slug: null,
      window_end: WINDOW_END,
      window_start: WINDOW_START,
    },
    export_capabilities: overrides.export_capabilities ?? {
      clip: true,
      snapshot: true,
    },
    media: overrides.media ?? [
      primaryChannel.media,
      ...secondaryChannels.map((channel) => channel.media),
    ],
    overlays: overrides.overlays ?? [createOverlay(primaryChannel.camera_id)],
    primary_channel: primaryChannel,
    secondary_channels: secondaryChannels,
    selection: overrides.selection ?? {
      anchor_at: DEFAULT_ANCHOR,
      camera_ids: [primaryChannel.camera_id, ...secondaryChannels.map((channel) => channel.camera_id)],
      primary_camera_id: primaryChannel.camera_id,
      result_version_id: null,
      window_end: WINDOW_END,
      window_start: WINDOW_START,
    },
    server_time: overrides.server_time ?? DEFAULT_ANCHOR,
    timelines:
      overrides.timelines ??
      [
        createTimeline(primaryChannel.camera_id, [
          {
            end_timestamp: WINDOW_END,
            kind: "recording_segment",
            label: "Recording coverage",
            start_timestamp: WINDOW_START,
          },
          {
            end_timestamp: "2026-03-30T08:00:22Z",
            kind: "result_coverage",
            label: "Result coverage",
            start_timestamp: "2026-03-30T08:00:08Z",
          },
        ]),
      ],
    ...overrides,
  };
}

function createExportAsset(
  fileName: string,
  contentType: string,
  overrides: Partial<HistoryExportAsset> = {},
): HistoryExportAsset {
  return {
    content_type: contentType,
    expires_at: "2026-03-30T08:10:00Z",
    file_name: fileName,
    file_size_bytes: 4096,
    ...overrides,
  };
}

function createExportJob(
  exportKind: HistoryExportJob["export_kind"],
  overrides: Partial<HistoryExportJob> = {},
): HistoryExportJob {
  return {
    asset: null,
    created_at: DEFAULT_ANCHOR,
    export_kind: exportKind,
    failure_reason: null,
    id: 71,
    status: "pending",
    updated_at: DEFAULT_ANCHOR,
    ...overrides,
  };
}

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

function installDownloadStubs() {
  const originalCreateObjectUrl = Object.getOwnPropertyDescriptor(URL, "createObjectURL");
  const originalRevokeObjectUrl = Object.getOwnPropertyDescriptor(URL, "revokeObjectURL");
  const createObjectURL = vi.fn(() => "blob:history-export");
  const revokeObjectURL = vi.fn();

  Object.defineProperty(URL, "createObjectURL", {
    configurable: true,
    value: createObjectURL,
    writable: true,
  });
  Object.defineProperty(URL, "revokeObjectURL", {
    configurable: true,
    value: revokeObjectURL,
    writable: true,
  });

  const anchorClick = vi
    .spyOn(HTMLAnchorElement.prototype, "click")
    .mockImplementation(() => {});

  return {
    anchorClick,
    createObjectURL,
    restore() {
      anchorClick.mockRestore();

      if (originalCreateObjectUrl === undefined) {
        Reflect.deleteProperty(URL, "createObjectURL");
      } else {
        Object.defineProperty(URL, "createObjectURL", originalCreateObjectUrl);
      }

      if (originalRevokeObjectUrl === undefined) {
        Reflect.deleteProperty(URL, "revokeObjectURL");
      } else {
        Object.defineProperty(URL, "revokeObjectURL", originalRevokeObjectUrl);
      }
    },
    revokeObjectURL,
  };
}

function renderHistoryPage(initialEntry: string) {
  render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <Routes>
        <Route
          path="/history"
          element={<HistoryPage accessToken="phase7-token" />}
        />
      </Routes>
    </MemoryRouter>,
  );
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  resetApiRuntimeConfigForTests();
});

test("loads the history workspace from realtime handoff query params", async () => {
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(jsonResponse(createHistoryWorkspace()));
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  expect(await screen.findByTestId("history-anchor")).toHaveTextContent(DEFAULT_ANCHOR);
  expect(fetchMock).toHaveBeenCalledWith(
    expect.stringContaining(
      "/history/workspace?anchor_at=2026-03-30T08%3A00%3A12Z&camera_ids=101",
    ),
    expect.any(Object),
  );
});

test("loads a default history workspace when /history is opened directly", async () => {
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(jsonResponse(createHistoryWorkspace()));
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history");

  expect(await screen.findByTestId("history-anchor")).toHaveTextContent(DEFAULT_ANCHOR);
  expect(fetchMock).toHaveBeenCalledWith(
    expect.stringContaining("/history/workspace"),
    expect.any(Object),
  );
});

test("clears stale history workspace content while a new handoff request is loading", async () => {
  const deferredWorkspaceResponse = createDeferredPromise<Response>();
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(jsonResponse(createHistoryWorkspace()));
  fetchMock.mockResolvedValueOnce(deferredWorkspaceResponse.promise);
  vi.stubGlobal("fetch", fetchMock);

  function HandoffHarness() {
    const navigate = useNavigate();

    return (
      <>
        <button
          type="button"
          onClick={() =>
            navigate("/history?camera_id=202&anchor_at=2026-03-30T08:05:12Z")
          }
        >
          Switch handoff
        </button>
        <HistoryPage accessToken="phase7-token" />
      </>
    );
  }

  render(
    <MemoryRouter initialEntries={["/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z"]}>
      <Routes>
        <Route path="/history" element={<HandoffHarness />} />
      </Routes>
    </MemoryRouter>,
  );

  expect(await screen.findByTestId("history-anchor")).toHaveTextContent(
    "2026-03-30T08:00:12Z",
  );

  fireEvent.click(screen.getByRole("button", { name: "Switch handoff" }));

  expect(screen.queryByTestId("history-anchor")).not.toBeInTheDocument();
  expect(screen.getByText("Loading replay workspace...")).toBeInTheDocument();

  deferredWorkspaceResponse.resolve(
    jsonResponse({
      ...createHistoryWorkspace(),
      available_cameras: [
        ...createHistoryWorkspace().available_cameras,
        {
          camera_id: 202,
          camera_slug: "camera-202",
          display_name: "Camera 202",
        },
      ],
      detail_summary: {
        ...createHistoryWorkspace().detail_summary,
        anchor_at: "2026-03-30T08:05:12Z",
        primary_camera_id: 202,
        primary_camera_name: "Camera 202",
      },
      primary_channel: {
        ...createHistoryWorkspace().primary_channel,
        camera_id: 202,
        camera_slug: "camera-202",
        display_name: "Camera 202",
      },
      selection: {
        ...createHistoryWorkspace().selection,
        anchor_at: "2026-03-30T08:05:12Z",
        camera_ids: [202],
        primary_camera_id: 202,
      },
    }),
  );

  expect(await screen.findByTestId("history-anchor")).toHaveTextContent(
    "2026-03-30T08:05:12Z",
  );
});

test("renders timeline layers for recording coverage, result coverage, playback gaps, and the current anchor separately", async () => {
  const workspace = createHistoryWorkspace({
    timelines: [
      createTimeline(101, [
        {
          end_timestamp: WINDOW_END,
          kind: "recording_segment",
          label: "Recording coverage",
          start_timestamp: WINDOW_START,
        },
        {
          end_timestamp: "2026-03-30T08:00:16Z",
          kind: "result_coverage",
          label: "Result coverage",
          start_timestamp: "2026-03-30T08:00:08Z",
        },
        {
          end_timestamp: "2026-03-30T08:00:20Z",
          kind: "playback_gap",
          label: "Playback gap",
          start_timestamp: "2026-03-30T08:00:16Z",
        },
      ]),
    ],
  });
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(jsonResponse(workspace));
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  expect(await screen.findByRole("slider", { name: "Shared replay anchor" })).toBeInTheDocument();
  expect(screen.getByTestId("history-timeline-layer-recording_segment-101-0")).toHaveTextContent(
    "Recording coverage",
  );
  expect(screen.getByTestId("history-timeline-layer-result_coverage-101-1")).toHaveTextContent(
    "Result coverage",
  );
  expect(screen.getByTestId("history-timeline-layer-playback_gap-101-2")).toHaveTextContent(
    "Playback gap",
  );
  expect(screen.getByTestId("history-current-anchor-marker")).toHaveTextContent(DEFAULT_ANCHOR);
});

test("skips timeline items that are completely outside the visible replay window", async () => {
  const workspace = createHistoryWorkspace({
    timelines: [
      createTimeline(101, [
        {
          end_timestamp: "2026-03-30T07:59:59Z",
          kind: "result_gap",
          label: "Out of window gap",
          start_timestamp: "2026-03-30T07:59:50Z",
        },
        {
          end_timestamp: "2026-03-30T08:00:16Z",
          kind: "result_coverage",
          label: "Visible result coverage",
          start_timestamp: "2026-03-30T08:00:08Z",
        },
      ]),
    ],
  });
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(jsonResponse(workspace));
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  await screen.findByRole("slider", { name: "Shared replay anchor" });

  expect(screen.queryByText("Out of window gap")).not.toBeInTheDocument();
  expect(screen.getByText("Visible result coverage")).toBeInTheDocument();
});

test("renders camera selection and replay-mode controls in the selection region", async () => {
  const workspace = createHistoryWorkspace({
    available_cameras: [
      { camera_id: 101, camera_slug: "camera-101", display_name: "Camera 101" },
      { camera_id: 202, camera_slug: "camera-202", display_name: "Camera 202" },
      { camera_id: 303, camera_slug: "camera-303", display_name: "Camera 303" },
    ],
  });
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(jsonResponse(workspace));
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  const selectionRegion = await screen.findByTestId("history-selection-region");

  expect(
    within(selectionRegion).getByRole("radio", { name: "Single camera replay" }),
  ).toBeInTheDocument();
  expect(
    within(selectionRegion).getByRole("radio", { name: "Synchronized replay" }),
  ).toBeInTheDocument();
  expect(
    within(selectionRegion).getByRole("radio", { name: "Replay camera Camera 101" }),
  ).toBeInTheDocument();
  expect(
    within(selectionRegion).getByRole("checkbox", { name: "Include camera Camera 202" }),
  ).toBeInTheDocument();
  expect(
    within(selectionRegion).getByRole("checkbox", { name: "Include camera Camera 303" }),
  ).toBeInTheDocument();
});

test("disables mutating history controls while a refresh is in flight", async () => {
  const deferredWorkspaceResponse = createDeferredPromise<Response>();
  const firstWorkspace = createHistoryWorkspace({
    available_cameras: [
      { camera_id: 101, camera_slug: "camera-101", display_name: "Camera 101" },
      { camera_id: 202, camera_slug: "camera-202", display_name: "Camera 202" },
      { camera_id: 303, camera_slug: "camera-303", display_name: "Camera 303" },
    ],
    media: [createMedia(101, "primary"), createMedia(202, "tile")],
    overlays: [createOverlay(101), createOverlay(202)],
    secondary_channels: [createChannel(202, "tile")],
    selection: {
      ...createHistoryWorkspace().selection,
      camera_ids: [101, 202],
    },
    timelines: [
      createTimeline(101, createHistoryWorkspace().timelines[0]?.items ?? []),
      createTimeline(202, createHistoryWorkspace().timelines[0]?.items ?? []),
    ],
  });
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(jsonResponse(firstWorkspace));
  fetchMock.mockResolvedValueOnce(deferredWorkspaceResponse.promise);
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  fireEvent.click(
    await screen.findByRole("radio", { name: "Replay camera Camera 202" }),
  );

  await waitFor(() => {
    expect(screen.getByRole("radio", { name: "Single camera replay" })).toBeDisabled();
    expect(screen.getByRole("radio", { name: "Replay camera Camera 101" })).toBeDisabled();
    expect(screen.getByRole("checkbox", { name: "Include camera Camera 303" })).toBeDisabled();
  });

  fireEvent.click(screen.getByRole("radio", { name: "Single camera replay" }));
  fireEvent.click(screen.getByRole("radio", { name: "Replay camera Camera 101" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "Include camera Camera 303" }));

  expect(fetchMock).toHaveBeenCalledTimes(3);
  expect(screen.getByText("Refreshing replay workspace...")).toBeInTheDocument();
});

test("scrubbing the timeline updates the shared anchor and refetches aligned workspace", async () => {
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(jsonResponse(createHistoryWorkspace()));
  fetchMock.mockResolvedValueOnce(
    jsonResponse(
      createHistoryWorkspace({
        detail_summary: {
          ...createHistoryWorkspace().detail_summary,
          anchor_at: SHIFTED_ANCHOR,
        },
        selection: {
          ...createHistoryWorkspace().selection,
          anchor_at: SHIFTED_ANCHOR,
        },
        timelines: [
          createTimeline(
            101,
            createHistoryWorkspace().timelines[0]?.items ?? [],
            SHIFTED_ANCHOR,
          ),
        ],
      }),
    ),
  );
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  fireEvent.change(
    await screen.findByRole("slider", { name: "Shared replay anchor" }),
    { target: { value: "18" } },
  );

  await waitFor(() => {
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining(
        "/history/workspace?anchor_at=2026-03-30T08%3A00%3A18Z&camera_ids=101&primary_camera_id=101",
      ),
      expect.any(Object),
    );
  });

  expect(await screen.findByTestId("history-anchor")).toHaveTextContent(
    SHIFTED_ANCHOR,
  );
});

test("promoting a secondary camera keeps the shared anchor unchanged", async () => {
  const firstWorkspace = createHistoryWorkspace({
    media: [createMedia(101, "primary"), createMedia(202, "tile")],
    overlays: [createOverlay(101), createOverlay(202)],
    secondary_channels: [createChannel(202, "tile")],
    selection: {
      ...createHistoryWorkspace().selection,
      camera_ids: [101, 202],
    },
    timelines: [
      createTimeline(101, createHistoryWorkspace().timelines[0]?.items ?? []),
      createTimeline(202, createHistoryWorkspace().timelines[0]?.items ?? []),
    ],
  });
  const promotedWorkspace = createHistoryWorkspace({
    detail_summary: {
      ...firstWorkspace.detail_summary,
      primary_camera_id: 202,
      primary_camera_name: "Camera 202",
    },
    media: [createMedia(202, "primary"), createMedia(101, "tile")],
    overlays: [createOverlay(202), createOverlay(101)],
    primary_channel: createChannel(202, "primary", { focused: true }),
    secondary_channels: [createChannel(101, "tile", { focused: false })],
    selection: {
      ...firstWorkspace.selection,
      primary_camera_id: 202,
    },
    timelines: [
      createTimeline(202, firstWorkspace.timelines[0]?.items ?? []),
      createTimeline(101, firstWorkspace.timelines[0]?.items ?? []),
    ],
  });
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(jsonResponse(firstWorkspace));
  fetchMock.mockResolvedValueOnce(jsonResponse(promotedWorkspace));
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  fireEvent.click(
    await screen.findByRole("button", { name: "Promote Camera 202 to primary replay" }),
  );

  await waitFor(() => {
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining(
        "/history/workspace?anchor_at=2026-03-30T08%3A00%3A12Z&camera_ids=101&camera_ids=202&primary_camera_id=202",
      ),
      expect.any(Object),
    );
  });

  expect(await screen.findByTestId("history-anchor")).toHaveTextContent(DEFAULT_ANCHOR);
  expect(
    within(screen.getByTestId("history-primary-playback")).getByRole("heading", {
      name: "Camera 202",
    }),
  ).toBeInTheDocument();
});

test("exports a snapshot by creating a job, polling until ready, and downloading the asset", async () => {
  const workspace = createHistoryWorkspace();
  const pollResponses = [
    createExportJob("snapshot", { id: 81, status: "processing" }),
    createExportJob("snapshot", {
      asset: createExportAsset("snapshot.jpg", "image/jpeg"),
      id: 81,
      status: "ready",
      updated_at: SHIFTED_ANCHOR,
    }),
  ];
  const createPayloads: Array<Record<string, unknown>> = [];
  const downloadStubs = installDownloadStubs();
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = input.toString();

    if (url === "/citymot-runtime.json") {
      return jsonResponse(runtimeConfig);
    }

    if (
      url.includes("/history/workspace?") &&
      url.includes("anchor_at=2026-03-30T08%3A00%3A12Z") &&
      url.includes("camera_ids=101")
    ) {
      return jsonResponse(workspace);
    }

    if (url.endsWith("/history/exports") && init?.method === "POST") {
      createPayloads.push(JSON.parse(String(init.body ?? "{}")) as Record<string, unknown>);
      return jsonResponse(createExportJob("snapshot", { id: 81 }), { status: 202 });
    }

    if (url.endsWith("/history/exports/81")) {
      return jsonResponse(pollResponses.shift() ?? createExportJob("snapshot", { id: 81 }));
    }

    if (url.endsWith("/history/exports/81/asset")) {
      return new Response("snapshot-bytes", {
        headers: {
          "Content-Type": "image/jpeg",
        },
        status: 200,
      });
    }

    return new Response(null, { status: 404, statusText: "Not Found" });
  });
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  await screen.findByTestId("history-anchor");

  fireEvent.click(screen.getByRole("button", { name: "Export snapshot" }));

  await waitFor(() => {
    expect(createPayloads).toHaveLength(1);
  });

  expect(createPayloads[0]).toMatchObject({
    anchor_at: DEFAULT_ANCHOR,
    camera_ids: [101],
    export_kind: "snapshot",
    include_overlays: true,
    primary_camera_id: 101,
    result_version_id: null,
    window_end: WINDOW_END,
    window_start: WINDOW_START,
  });

  await waitFor(() => {
    expect(
      fetchMock.mock.calls.some(([input]) =>
        input.toString().endsWith("/history/exports/81/asset"),
      ),
    ).toBe(true);
  });
  expect(await screen.findByText("snapshot.jpg ready")).toBeInTheDocument();
  expect(fetchMock).toHaveBeenCalledWith(
    expect.stringContaining("/history/exports/81/asset"),
    expect.objectContaining({
      headers: expect.objectContaining({
        Authorization: "Bearer phase7-token",
      }),
    }),
  );
  expect(downloadStubs.createObjectURL).toHaveBeenCalledTimes(1);
  expect(downloadStubs.anchorClick).toHaveBeenCalledTimes(1);

  downloadStubs.restore();
});

test("exports a clip by creating a job, polling until ready, and downloading the asset", async () => {
  const workspace = createHistoryWorkspace();
  const pollResponses = [
    createExportJob("clip", { id: 82, status: "processing" }),
    createExportJob("clip", {
      asset: createExportAsset("clip.mp4", "video/mp4"),
      id: 82,
      status: "ready",
      updated_at: SHIFTED_ANCHOR,
    }),
  ];
  const createPayloads: Array<Record<string, unknown>> = [];
  const downloadStubs = installDownloadStubs();
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = input.toString();

    if (url === "/citymot-runtime.json") {
      return jsonResponse(runtimeConfig);
    }

    if (
      url.includes("/history/workspace?") &&
      url.includes("anchor_at=2026-03-30T08%3A00%3A12Z") &&
      url.includes("camera_ids=101")
    ) {
      return jsonResponse(workspace);
    }

    if (url.endsWith("/history/exports") && init?.method === "POST") {
      createPayloads.push(JSON.parse(String(init.body ?? "{}")) as Record<string, unknown>);
      return jsonResponse(createExportJob("clip", { id: 82 }), { status: 202 });
    }

    if (url.endsWith("/history/exports/82")) {
      return jsonResponse(pollResponses.shift() ?? createExportJob("clip", { id: 82 }));
    }

    if (url.endsWith("/history/exports/82/asset")) {
      return new Response("clip-bytes", {
        headers: {
          "Content-Type": "video/mp4",
        },
        status: 200,
      });
    }

    return new Response(null, { status: 404, statusText: "Not Found" });
  });
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  await screen.findByTestId("history-anchor");

  fireEvent.click(screen.getByRole("button", { name: "Export clip" }));

  await waitFor(() => {
    expect(createPayloads).toHaveLength(1);
  });

  expect(createPayloads[0]).toMatchObject({
    export_kind: "clip",
    primary_camera_id: 101,
  });

  await waitFor(() => {
    expect(
      fetchMock.mock.calls.some(([input]) =>
        input.toString().endsWith("/history/exports/82/asset"),
      ),
    ).toBe(true);
  });
  expect(await screen.findByText("clip.mp4 ready")).toBeInTheDocument();
  expect(fetchMock).toHaveBeenCalledWith(
    expect.stringContaining("/history/exports/82/asset"),
    expect.objectContaining({
      headers: expect.objectContaining({
        Authorization: "Bearer phase7-token",
      }),
    }),
  );
  expect(downloadStubs.anchorClick).toHaveBeenCalledTimes(1);

  downloadStubs.restore();
});

test("promoting a secondary camera changes the default export target", async () => {
  const firstWorkspace = createHistoryWorkspace({
    media: [createMedia(101, "primary"), createMedia(202, "tile")],
    overlays: [createOverlay(101), createOverlay(202)],
    secondary_channels: [createChannel(202, "tile")],
    selection: {
      ...createHistoryWorkspace().selection,
      camera_ids: [101, 202],
    },
    timelines: [
      createTimeline(101, createHistoryWorkspace().timelines[0]?.items ?? []),
      createTimeline(202, createHistoryWorkspace().timelines[0]?.items ?? []),
    ],
  });
  const promotedWorkspace = createHistoryWorkspace({
    detail_summary: {
      ...firstWorkspace.detail_summary,
      primary_camera_id: 202,
      primary_camera_name: "Camera 202",
    },
    media: [createMedia(202, "primary"), createMedia(101, "tile")],
    overlays: [createOverlay(202), createOverlay(101)],
    primary_channel: createChannel(202, "primary", { focused: true }),
    secondary_channels: [createChannel(101, "tile", { focused: false })],
    selection: {
      ...firstWorkspace.selection,
      primary_camera_id: 202,
    },
    timelines: [
      createTimeline(202, firstWorkspace.timelines[0]?.items ?? []),
      createTimeline(101, firstWorkspace.timelines[0]?.items ?? []),
    ],
  });
  const createPayloads: Array<Record<string, unknown>> = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = input.toString();

    if (url === "/citymot-runtime.json") {
      return jsonResponse(runtimeConfig);
    }

    if (
      url.includes("/history/workspace?") &&
      url.includes("anchor_at=2026-03-30T08%3A00%3A12Z") &&
      url.includes("camera_ids=101") &&
      !url.includes("camera_ids=202")
    ) {
      return jsonResponse(firstWorkspace);
    }

    if (
      url.includes("/history/workspace?") &&
      url.includes("anchor_at=2026-03-30T08%3A00%3A12Z") &&
      url.includes("camera_ids=101") &&
      url.includes("camera_ids=202") &&
      url.includes("primary_camera_id=202")
    ) {
      return jsonResponse(promotedWorkspace);
    }

    if (url.endsWith("/history/exports") && init?.method === "POST") {
      createPayloads.push(JSON.parse(String(init.body ?? "{}")) as Record<string, unknown>);
      return jsonResponse(createExportJob("snapshot", {
        asset: createExportAsset("snapshot.jpg", "image/jpeg"),
        id: 83,
        status: "ready",
      }), { status: 202 });
    }

    if (url.endsWith("/history/exports/83/asset")) {
      return new Response("snapshot-bytes", {
        headers: {
          "Content-Type": "image/jpeg",
        },
        status: 200,
      });
    }

    return new Response(null, { status: 404, statusText: "Not Found" });
  });
  vi.stubGlobal("fetch", fetchMock);
  const downloadStubs = installDownloadStubs();

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  fireEvent.click(
    await screen.findByRole("button", { name: "Promote Camera 202 to primary replay" }),
  );
  expect(
    await within(screen.getByTestId("history-primary-playback")).findByRole("heading", {
      name: "Camera 202",
    }),
  ).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Export snapshot" }));

  await waitFor(() => {
    expect(createPayloads).toHaveLength(1);
  });

  expect(createPayloads[0]).toMatchObject({
    camera_ids: [101, 202],
    primary_camera_id: 202,
  });
  expect(downloadStubs.anchorClick).toHaveBeenCalledTimes(1);

  downloadStubs.restore();
});

test("shows clip export failure reasons without clearing the workspace", async () => {
  const workspace = createHistoryWorkspace();
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = input.toString();

    if (url === "/citymot-runtime.json") {
      return jsonResponse(runtimeConfig);
    }

    if (
      url.includes("/history/workspace?") &&
      url.includes("anchor_at=2026-03-30T08%3A00%3A12Z") &&
      url.includes("camera_ids=101")
    ) {
      return jsonResponse(workspace);
    }

    if (url.endsWith("/history/exports") && init?.method === "POST") {
      return jsonResponse(createExportJob("clip", { id: 84 }), { status: 202 });
    }

    if (url.endsWith("/history/exports/84")) {
      return jsonResponse(
        createExportJob("clip", {
          failure_reason: "Renderer could not materialize the clip window.",
          id: 84,
          status: "failed",
        }),
      );
    }

    return new Response(null, { status: 404, statusText: "Not Found" });
  });
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  await screen.findByTestId("history-anchor");

  fireEvent.click(screen.getByRole("button", { name: "Export clip" }));

  expect(
    await screen.findByText("Renderer could not materialize the clip window."),
  ).toBeInTheDocument();
  expect(screen.getByTestId("history-anchor")).toHaveTextContent(DEFAULT_ANCHOR);
  expect(screen.getByTestId("history-primary-playback")).toBeInTheDocument();
});

test("ignores in-flight export completions after the workspace changes", async () => {
  const firstWorkspace = createHistoryWorkspace({
    media: [createMedia(101, "primary"), createMedia(202, "tile")],
    overlays: [createOverlay(101), createOverlay(202)],
    secondary_channels: [createChannel(202, "tile")],
    selection: {
      ...createHistoryWorkspace().selection,
      camera_ids: [101, 202],
    },
    timelines: [
      createTimeline(101, createHistoryWorkspace().timelines[0]?.items ?? []),
      createTimeline(202, createHistoryWorkspace().timelines[0]?.items ?? []),
    ],
  });
  const promotedWorkspace = createHistoryWorkspace({
    detail_summary: {
      ...firstWorkspace.detail_summary,
      primary_camera_id: 202,
      primary_camera_name: "Camera 202",
    },
    media: [createMedia(202, "primary"), createMedia(101, "tile")],
    overlays: [createOverlay(202), createOverlay(101)],
    primary_channel: createChannel(202, "primary", { focused: true }),
    secondary_channels: [createChannel(101, "tile", { focused: false })],
    selection: {
      ...firstWorkspace.selection,
      primary_camera_id: 202,
    },
    timelines: [
      createTimeline(202, firstWorkspace.timelines[0]?.items ?? []),
      createTimeline(101, firstWorkspace.timelines[0]?.items ?? []),
    ],
  });
  const exportStatusResponse = createDeferredPromise<Response>();
  const createPayloads: Array<Record<string, unknown>> = [];
  const downloadStubs = installDownloadStubs();
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = input.toString();

    if (url === "/citymot-runtime.json") {
      return jsonResponse(runtimeConfig);
    }

    if (
      url.includes("/history/workspace?") &&
      url.includes("anchor_at=2026-03-30T08%3A00%3A12Z") &&
      url.includes("camera_ids=101") &&
      !url.includes("camera_ids=202")
    ) {
      return jsonResponse(firstWorkspace);
    }

    if (
      url.includes("/history/workspace?") &&
      url.includes("anchor_at=2026-03-30T08%3A00%3A12Z") &&
      url.includes("camera_ids=101") &&
      url.includes("camera_ids=202") &&
      url.includes("primary_camera_id=202")
    ) {
      return jsonResponse(promotedWorkspace);
    }

    if (url.endsWith("/history/exports") && init?.method === "POST") {
      createPayloads.push(JSON.parse(String(init.body ?? "{}")) as Record<string, unknown>);
      return jsonResponse(createExportJob("snapshot", { id: 91 }), { status: 202 });
    }

    if (url.endsWith("/history/exports/91")) {
      return exportStatusResponse.promise;
    }

    if (url.endsWith("/history/exports/91/asset")) {
      return new Response("stale-snapshot-bytes", {
        headers: {
          "Content-Type": "image/jpeg",
        },
        status: 200,
      });
    }

    return new Response(null, { status: 404, statusText: "Not Found" });
  });
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  await screen.findByTestId("history-anchor");

  fireEvent.click(screen.getByRole("button", { name: "Export snapshot" }));

  await waitFor(() => {
    expect(createPayloads).toHaveLength(1);
  });

  fireEvent.click(
    await screen.findByRole("button", { name: "Promote Camera 202 to primary replay" }),
  );
  expect(
    await within(screen.getByTestId("history-primary-playback")).findByRole("heading", {
      name: "Camera 202",
    }),
  ).toBeInTheDocument();

  await act(async () => {
    exportStatusResponse.resolve(
      jsonResponse(
        createExportJob("snapshot", {
          asset: createExportAsset("snapshot.jpg", "image/jpeg"),
          id: 91,
          status: "ready",
          updated_at: SHIFTED_ANCHOR,
        }),
      ),
    );
    await Promise.resolve();
  });

  expect(screen.queryByText("snapshot.jpg ready")).not.toBeInTheDocument();
  expect(
    fetchMock.mock.calls.some(([request]) =>
      request.toString().endsWith("/history/exports/91/asset"),
    ),
  ).toBe(false);
  expect(downloadStubs.anchorClick).not.toHaveBeenCalled();

  downloadStubs.restore();
});

test("renders aligned overlays in single-camera replay", async () => {
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(
    jsonResponse(createHistoryWorkspace({ overlays: [createOverlay(101, "aligned")] })),
  );
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  expect(await screen.findByTestId("history-overlay-101")).toHaveAttribute(
    "data-alignment-status",
    "aligned",
  );
});

test("treats ready overlay state without frames as unavailable instead of healthy", async () => {
  const workspace = createHistoryWorkspace({
    media: [createMedia(101, "primary"), createMedia(202, "tile")],
    overlays: [createOverlay(101), createOverlay(202, "aligned", 0)],
    secondary_channels: [
      createChannel(202, "tile", {
        anchor_label: "Ready state without frames",
        overlay_state: "ready",
      }),
    ],
    selection: {
      ...createHistoryWorkspace().selection,
      camera_ids: [101, 202],
    },
    timelines: [
      createTimeline(101, createHistoryWorkspace().timelines[0]?.items ?? []),
      createTimeline(202, createHistoryWorkspace().timelines[0]?.items ?? []),
    ],
  });
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(jsonResponse(workspace));
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  const secondaryPanel = await screen.findByTestId("history-secondary-playback-202");

  expect(
    within(secondaryPanel).getByText("Overlay unavailable at the shared anchor."),
  ).toBeInTheDocument();
  expect(
    within(secondaryPanel).queryByText("Overlay and recording aligned to the shared anchor."),
  ).not.toBeInTheDocument();
});

test("changing camera selection in synchronized replay refetches the workspace with updated camera_ids", async () => {
  const firstWorkspace = createHistoryWorkspace({
    available_cameras: [
      { camera_id: 101, camera_slug: "camera-101", display_name: "Camera 101" },
      { camera_id: 202, camera_slug: "camera-202", display_name: "Camera 202" },
    ],
  });
  const synchronizedWorkspace = createHistoryWorkspace({
    available_cameras: firstWorkspace.available_cameras,
    media: [createMedia(101, "primary"), createMedia(202, "tile")],
    overlays: [createOverlay(101), createOverlay(202)],
    secondary_channels: [createChannel(202, "tile")],
    selection: {
      ...firstWorkspace.selection,
      camera_ids: [101, 202],
    },
    timelines: [
      createTimeline(101, firstWorkspace.timelines[0]?.items ?? []),
      createTimeline(202, firstWorkspace.timelines[0]?.items ?? []),
    ],
  });
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(jsonResponse(firstWorkspace));
  fetchMock.mockResolvedValueOnce(jsonResponse(synchronizedWorkspace));
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  fireEvent.click(
    await screen.findByRole("radio", { name: "Synchronized replay" }),
  );
  fireEvent.click(screen.getByRole("checkbox", { name: "Include camera Camera 202" }));

  await waitFor(() => {
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining(
        "/history/workspace?anchor_at=2026-03-30T08%3A00%3A12Z&camera_ids=101&camera_ids=202&primary_camera_id=101",
      ),
      expect.any(Object),
    );
  });

  expect(await screen.findByTestId("history-secondary-playback-202")).toBeInTheDocument();
});

test("changing the primary replay camera in synchronized mode preserves the previous primary in camera_ids", async () => {
  const firstWorkspace = createHistoryWorkspace({
    available_cameras: [
      { camera_id: 101, camera_slug: "camera-101", display_name: "Camera 101" },
      { camera_id: 202, camera_slug: "camera-202", display_name: "Camera 202" },
    ],
    media: [createMedia(101, "primary"), createMedia(202, "tile")],
    overlays: [createOverlay(101), createOverlay(202)],
    secondary_channels: [createChannel(202, "tile")],
    selection: {
      ...createHistoryWorkspace().selection,
      camera_ids: [101, 202],
    },
    timelines: [
      createTimeline(101, createHistoryWorkspace().timelines[0]?.items ?? []),
      createTimeline(202, createHistoryWorkspace().timelines[0]?.items ?? []),
    ],
  });
  const promotedWorkspace = createHistoryWorkspace({
    available_cameras: firstWorkspace.available_cameras,
    detail_summary: {
      ...firstWorkspace.detail_summary,
      primary_camera_id: 202,
      primary_camera_name: "Camera 202",
    },
    media: [createMedia(202, "primary"), createMedia(101, "tile")],
    overlays: [createOverlay(202), createOverlay(101)],
    primary_channel: createChannel(202, "primary", { focused: true }),
    secondary_channels: [createChannel(101, "tile", { focused: false })],
    selection: {
      ...firstWorkspace.selection,
      primary_camera_id: 202,
    },
    timelines: [
      createTimeline(202, firstWorkspace.timelines[0]?.items ?? []),
      createTimeline(101, firstWorkspace.timelines[0]?.items ?? []),
    ],
  });
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(jsonResponse(firstWorkspace));
  fetchMock.mockResolvedValueOnce(jsonResponse(promotedWorkspace));
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  fireEvent.click(
    await screen.findByRole("radio", { name: "Replay camera Camera 202" }),
  );

  await waitFor(() => {
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining(
        "/history/workspace?anchor_at=2026-03-30T08%3A00%3A12Z&camera_ids=101&camera_ids=202&primary_camera_id=202",
      ),
      expect.any(Object),
    );
  });

  expect(await screen.findByTestId("history-secondary-playback-101")).toBeInTheDocument();
});

test("renders synchronized replay around the same shared anchor", async () => {
  const workspace = createHistoryWorkspace({
    media: [createMedia(101, "primary"), createMedia(202, "tile")],
    overlays: [createOverlay(101), createOverlay(202)],
    secondary_channels: [createChannel(202, "tile")],
    selection: {
      ...createHistoryWorkspace().selection,
      camera_ids: [101, 202],
    },
    timelines: [
      createTimeline(101, createHistoryWorkspace().timelines[0]?.items ?? []),
      createTimeline(202, createHistoryWorkspace().timelines[0]?.items ?? []),
    ],
  });
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(jsonResponse(workspace));
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  const primaryPanel = await screen.findByTestId("history-primary-playback");
  const secondaryRegion = screen.getByTestId("history-secondary-detail-region");
  const secondaryPanel = within(secondaryRegion).getByTestId("history-secondary-playback-202");

  expect(within(primaryPanel).getByTestId("history-channel-anchor-101")).toHaveTextContent(
    DEFAULT_ANCHOR,
  );
  expect(within(secondaryPanel).getByTestId("history-channel-anchor-202")).toHaveTextContent(
    DEFAULT_ANCHOR,
  );
  expect(within(primaryPanel).getByLabelText("Primary history video")).toHaveAttribute(
    "data-camera-id",
    "101",
  );
  expect(within(secondaryPanel).getByLabelText("History video Camera 202")).toHaveAttribute(
    "data-camera-id",
    "202",
  );
  expect(within(secondaryRegion).getByTestId("history-detail-summary")).toBeInTheDocument();
});

test("switching to single-camera replay keeps the detail summary but removes secondary playback surfaces", async () => {
  const synchronizedWorkspace = createHistoryWorkspace({
    available_cameras: [
      { camera_id: 101, camera_slug: "camera-101", display_name: "Camera 101" },
      { camera_id: 202, camera_slug: "camera-202", display_name: "Camera 202" },
    ],
    media: [createMedia(101, "primary"), createMedia(202, "tile")],
    overlays: [createOverlay(101), createOverlay(202)],
    secondary_channels: [createChannel(202, "tile")],
    selection: {
      ...createHistoryWorkspace().selection,
      camera_ids: [101, 202],
    },
    timelines: [
      createTimeline(101, createHistoryWorkspace().timelines[0]?.items ?? []),
      createTimeline(202, createHistoryWorkspace().timelines[0]?.items ?? []),
    ],
  });
  const singleWorkspace = createHistoryWorkspace({
    available_cameras: synchronizedWorkspace.available_cameras,
    selection: {
      ...synchronizedWorkspace.selection,
      camera_ids: [101],
    },
    timelines: [createTimeline(101, synchronizedWorkspace.timelines[0]?.items ?? [])],
  });
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(jsonResponse(synchronizedWorkspace));
  fetchMock.mockResolvedValueOnce(jsonResponse(singleWorkspace));
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  fireEvent.click(await screen.findByRole("radio", { name: "Single camera replay" }));

  await waitFor(() => {
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining(
        "/history/workspace?anchor_at=2026-03-30T08%3A00%3A12Z&camera_ids=101&primary_camera_id=101",
      ),
      expect.any(Object),
    );
  });

  const secondaryRegion = await screen.findByTestId("history-secondary-detail-region");

  expect(within(secondaryRegion).queryByTestId("history-secondary-playback-202")).not.toBeInTheDocument();
  expect(within(secondaryRegion).getByTestId("history-detail-summary")).toBeInTheDocument();
});

test("surfaces per-channel gap, no-overlay, and unaligned states without hiding other channels", async () => {
  const workspace = createHistoryWorkspace({
    media: [
      createMedia(101, "primary"),
      createMedia(202, "tile", { status: "gap" }),
      createMedia(303, "tile"),
      createMedia(404, "tile"),
    ],
    overlays: [createOverlay(101), createOverlay(404, "unaligned")],
    secondary_channels: [
      createChannel(202, "tile", {
        anchor_label: "Recording gap",
        channel_state: "gap",
        media: createMedia(202, "tile", { status: "gap" }),
        overlay_state: "ready",
        recording_state: "gap",
      }),
      createChannel(303, "tile", {
        anchor_label: "Overlay unavailable",
        channel_state: "no_overlay",
        overlay_state: "no_overlay",
      }),
      createChannel(404, "tile", {
        anchor_label: "Overlay unaligned",
        overlay_state: "unaligned",
      }),
    ],
    selection: {
      ...createHistoryWorkspace().selection,
      camera_ids: [101, 202, 303, 404],
    },
    timelines: [
      createTimeline(101, createHistoryWorkspace().timelines[0]?.items ?? []),
      createTimeline(202, createHistoryWorkspace().timelines[0]?.items ?? []),
      createTimeline(303, createHistoryWorkspace().timelines[0]?.items ?? []),
      createTimeline(404, createHistoryWorkspace().timelines[0]?.items ?? []),
    ],
  });
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(jsonResponse(workspace));
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  const gapPanel = await screen.findByTestId("history-secondary-playback-202");
  const noOverlayPanel = screen.getByTestId("history-secondary-playback-303");
  const unalignedPanel = screen.getByTestId("history-secondary-playback-404");

  expect(within(gapPanel).getByText("Recording gap at the shared anchor.")).toBeInTheDocument();
  expect(within(noOverlayPanel).getByText("Overlay unavailable at the shared anchor.")).toBeInTheDocument();
  expect(
    within(unalignedPanel).getByText("Overlay exists but is unaligned at the shared anchor."),
  ).toBeInTheDocument();
  expect(noOverlayPanel).toBeInTheDocument();
  expect(unalignedPanel).toBeInTheDocument();
});

test("renders degraded recording separately from unaligned overlay", async () => {
  const workspace = createHistoryWorkspace({
    media: [createMedia(101, "primary"), createMedia(202, "tile", { status: "degraded" })],
    overlays: [createOverlay(101), createOverlay(202, "unaligned")],
    secondary_channels: [
      createChannel(202, "tile", {
        anchor_label: "Recording degraded and overlay unaligned",
        channel_state: "degraded",
        media: createMedia(202, "tile", { status: "degraded" }),
        overlay_state: "unaligned",
        recording_state: "degraded",
      }),
    ],
    selection: {
      ...createHistoryWorkspace().selection,
      camera_ids: [101, 202],
    },
    timelines: [
      createTimeline(101, createHistoryWorkspace().timelines[0]?.items ?? []),
      createTimeline(202, [
        {
          end_timestamp: WINDOW_END,
          kind: "degraded_segment",
          label: "Recording degraded",
          start_timestamp: WINDOW_START,
        },
      ]),
    ],
  });
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(jsonResponse(workspace));
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  const degradedPanel = await screen.findByTestId("history-secondary-playback-202");

  expect(within(degradedPanel).getByText("Recording degraded at the shared anchor.")).toBeInTheDocument();
  expect(within(degradedPanel).getByText("Overlay exists but is unaligned at the shared anchor.")).toBeInTheDocument();
});
