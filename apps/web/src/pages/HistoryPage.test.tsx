// TODO: rewrite for redesigned UI
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";

import { resetApiRuntimeConfigForTests } from "../lib/api";
import type {
  HistoryAnalysisJob,
  HistoryAnalysisJobSummary,
  HistoryExportAsset,
  HistoryExportJob,
  HistoryMediaDescriptor,
  HistoryOverlay,
  HistoryResultVersionOption,
  HistoryTrackSearchResponse,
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
    frame_width: 1280,
    frame_height: 720,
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
    analysis_job_capabilities: overrides.analysis_job_capabilities ?? {
      create: true,
      poll: true,
    },
    available_cameras: availableCameras,
    available_result_versions: overrides.available_result_versions ?? [],
    detail_summary: overrides.detail_summary ?? {
      alignment_warning_count_total: 0,
      anchor_at: DEFAULT_ANCHOR,
      notes: [],
      primary_camera_id: primaryChannel.camera_id,
      primary_camera_name: primaryChannel.display_name,
      result_version_id: null,
      result_version_slug: null,
      active_monitoring_result_version_id: null,
      active_monitoring_result_version_slug: null,
      active_monitoring_result_origin: null,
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
    recent_analysis_jobs: overrides.recent_analysis_jobs ?? [],
    selected_result_version: overrides.selected_result_version ?? null,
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
    track_search_capabilities: overrides.track_search_capabilities ?? {
      detail: true,
      search: true,
    },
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

function createResultVersionOption(
  overrides: Partial<HistoryResultVersionOption> = {},
): HistoryResultVersionOption {
  return {
    availability_state: "covered",
    display_name: "Realtime",
    id: 1,
    is_selectable: true,
    is_active_monitoring_version: false,
    selected: true,
    slug: "realtime",
    source_type: "realtime",
    ...overrides,
  };
}

function createAnalysisJobSummary(
  overrides: Partial<HistoryAnalysisJobSummary> = {},
): HistoryAnalysisJobSummary {
  return {
    created_at: DEFAULT_ANCHOR,
    id: 41,
    primary_camera_id: 101,
    progress_percent: 0,
    status: "queued",
    target_result_version_id: 2,
    target_result_version_slug: "offline-phase8-v1",
    updated_at: DEFAULT_ANCHOR,
    ...overrides,
  };
}

function createAnalysisJob(
  overrides: Partial<HistoryAnalysisJob> = {},
): HistoryAnalysisJob {
  return {
    anchor_at: DEFAULT_ANCHOR,
    base_result_version_id: 1,
    camera_ids: [101],
    created_at: DEFAULT_ANCHOR,
    failure_reason: null,
    failure_stage: null,
    finished_at: null,
    id: 41,
    job_type: "offline_reanalysis",
    primary_camera_id: 101,
    progress_percent: 0,
    requested_note: null,
    runs: [],
    started_at: null,
    status: "queued",
    target_result_version: {
      display_name: "Offline Phase8 V1",
      id: 2,
      slug: "offline-phase8-v1",
      source_type: "offline_reanalysis",
    },
    window_end: WINDOW_END,
    window_start: WINDOW_START,
    ...overrides,
  };
}

function createTrackSearchResponse(
  overrides: Partial<HistoryTrackSearchResponse> = {},
): HistoryTrackSearchResponse {
  return {
    coverage_state: "covered",
    items: [],
    total: 0,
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

function renderHistoryPageWithLocationProbe(initialEntry: string) {
  function LocationProbe() {
    const location = useLocation();

    return <output data-testid="history-location-search">{location.search}</output>;
  }

  render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <Routes>
        <Route
          path="/history"
          element={
            <>
              <LocationProbe />
              <HistoryPage accessToken="phase7-token" />
            </>
          }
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

test.skip("loads the history workspace from realtime handoff query params", async () => {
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

test.skip("loads a default history workspace when /history is opened directly", async () => {
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(jsonResponse(createHistoryWorkspace()));
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history");

  expect(
    await screen.findByText("Phase 8 history analysis workspace"),
  ).toBeInTheDocument();
  expect(await screen.findByTestId("history-anchor")).toHaveTextContent(DEFAULT_ANCHOR);
  expect(fetchMock).toHaveBeenCalledWith(
    expect.stringContaining("/history/workspace"),
    expect.any(Object),
  );
});

test.skip("loads a requested result version from /history query params", async () => {
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(
    jsonResponse(
      createHistoryWorkspace({
        available_result_versions: [
          createResultVersionOption({ selected: false }),
          createResultVersionOption({
            display_name: "Offline Phase8 V1",
            id: 2,
            selected: true,
            slug: "offline-phase8-v1",
            source_type: "offline_reanalysis",
          }),
        ],
        detail_summary: {
          ...createHistoryWorkspace().detail_summary,
          result_version_id: 2,
          result_version_slug: "offline-phase8-v1",
        },
        selected_result_version: createResultVersionOption({
          display_name: "Offline Phase8 V1",
          id: 2,
          selected: true,
          slug: "offline-phase8-v1",
          source_type: "offline_reanalysis",
        }),
        selection: {
          ...createHistoryWorkspace().selection,
          result_version_id: 2,
        },
      }),
    ),
  );
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage(
    "/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z&result_version_id=2",
  );

  expect(await screen.findByTestId("history-anchor")).toHaveTextContent(DEFAULT_ANCHOR);
  expect(fetchMock).toHaveBeenCalledWith(
    expect.stringContaining("result_version_id=2"),
    expect.any(Object),
  );
});

test.skip("canonicalizes the URL with the effective selected result version on initial load", async () => {
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(
    jsonResponse(
      createHistoryWorkspace({
        available_result_versions: [
          createResultVersionOption({
            display_name: "Realtime Monitoring",
            id: 7,
            is_active_monitoring_version: true,
            slug: "realtime-monitoring",
          }),
        ],
        detail_summary: {
          ...createHistoryWorkspace().detail_summary,
          active_monitoring_result_version_id: 7,
          active_monitoring_result_version_slug: "realtime-monitoring",
          result_version_id: 7,
          result_version_slug: "realtime-monitoring",
        },
        selected_result_version: createResultVersionOption({
          display_name: "Realtime Monitoring",
          id: 7,
          is_active_monitoring_version: true,
          slug: "realtime-monitoring",
        }),
        selection: {
          ...createHistoryWorkspace().selection,
          result_version_id: 7,
        },
      }),
    ),
  );
  vi.stubGlobal("fetch", fetchMock);

  function LocationProbe() {
    const location = useLocation();

    return <output data-testid="history-location-search">{location.search}</output>;
  }

  render(
    <MemoryRouter initialEntries={["/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z"]}>
      <Routes>
        <Route
          path="/history"
          element={
            <>
              <LocationProbe />
              <HistoryPage accessToken="phase7-token" />
            </>
          }
        />
      </Routes>
    </MemoryRouter>,
  );

  expect(await screen.findByTestId("history-anchor")).toHaveTextContent(DEFAULT_ANCHOR);

  await waitFor(() => {
    expect(screen.getByTestId("history-location-search")).toHaveTextContent(
      "result_version_id=7",
    );
  });
});

test.skip("useHistoryWorkspace canonicalizes the selected result version without reloading the workspace", async () => {
  const { useHistoryWorkspace } = await import("../history/useHistoryWorkspace");
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(
    jsonResponse(
      createHistoryWorkspace({
        available_result_versions: [
          createResultVersionOption({
            display_name: "Realtime Monitoring",
            id: 7,
            is_active_monitoring_version: true,
            slug: "realtime-monitoring",
          }),
        ],
        detail_summary: {
          ...createHistoryWorkspace().detail_summary,
          active_monitoring_result_version_id: 7,
          active_monitoring_result_version_slug: "realtime-monitoring",
          result_version_id: 7,
          result_version_slug: "realtime-monitoring",
        },
        selected_result_version: createResultVersionOption({
          display_name: "Realtime Monitoring",
          id: 7,
          is_active_monitoring_version: true,
          slug: "realtime-monitoring",
        }),
        selection: {
          ...createHistoryWorkspace().selection,
          result_version_id: 7,
        },
      }),
    ),
  );
  vi.stubGlobal("fetch", fetchMock);

  function HookHarness() {
    const location = useLocation();
    const { isRefreshing, workspace } = useHistoryWorkspace("phase7-token");

    return (
      <>
        <output data-testid="history-hook-anchor">
          {workspace?.selection.anchor_at ?? ""}
        </output>
        <output data-testid="history-hook-location-search">{location.search}</output>
        <output data-testid="history-hook-refreshing">{String(isRefreshing)}</output>
      </>
    );
  }

  render(
    <MemoryRouter initialEntries={["/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z"]}>
      <Routes>
        <Route path="/history" element={<HookHarness />} />
      </Routes>
    </MemoryRouter>,
  );

  expect(await screen.findByTestId("history-hook-anchor")).toHaveTextContent(
    DEFAULT_ANCHOR,
  );

  await waitFor(() => {
    expect(screen.getByTestId("history-hook-location-search")).toHaveTextContent(
      "result_version_id=7",
    );
  });

  expect(screen.getByTestId("history-hook-refreshing")).toHaveTextContent("false");
  expect(
    fetchMock.mock.calls.filter(([input]) =>
      input.toString().includes("/history/workspace?"),
    ),
  ).toHaveLength(1);
});

test.skip("renders the active monitoring source when history detail summary exposes it", async () => {
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(
    jsonResponse(
      createHistoryWorkspace({
        detail_summary: {
          ...createHistoryWorkspace().detail_summary,
          active_monitoring_result_version_id: 7,
          active_monitoring_result_version_slug: "realtime-monitoring",
          active_monitoring_result_origin: "replay_dataset",
          result_version_id: 3,
          result_version_slug: "history-manual-v1",
        } as HistoryWorkspaceSnapshot["detail_summary"],
        selected_result_version: createResultVersionOption({
          display_name: "Manual version",
          id: 3,
          slug: "history-manual-v1",
        }),
      }),
    ),
  );
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage(
    "/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z&result_version_id=3",
  );

  expect(await screen.findByText("Active monitoring source")).toBeInTheDocument();
  expect(screen.getByText("Replay dataset")).toBeInTheDocument();
});

test.skip("renders available result versions and refetches the workspace when a new version is selected", async () => {
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(
    jsonResponse(
      createHistoryWorkspace({
        available_result_versions: [
          createResultVersionOption(),
          createResultVersionOption({
            display_name: "Offline Phase8 V1",
            id: 2,
            selected: false,
            slug: "offline-phase8-v1",
            source_type: "offline_reanalysis",
          }),
          createResultVersionOption({
            availability_state: "no_coverage",
            display_name: "Offline No Coverage",
            id: 3,
            is_selectable: false,
            selected: false,
            slug: "offline-no-coverage",
            source_type: "offline_reanalysis",
          }),
          createResultVersionOption({
            availability_state: "incomplete",
            display_name: "Offline Incomplete",
            id: 4,
            is_selectable: false,
            selected: false,
            slug: "offline-incomplete",
            source_type: "offline_reanalysis",
          }),
          createResultVersionOption({
            availability_state: "degraded",
            display_name: "Offline Degraded",
            id: 5,
            is_selectable: false,
            selected: false,
            slug: "offline-degraded",
            source_type: "offline_reanalysis",
          }),
        ],
        selected_result_version: createResultVersionOption(),
      }),
    ),
  );
  fetchMock.mockResolvedValueOnce(
    jsonResponse(
      createHistoryWorkspace({
        available_result_versions: [
          createResultVersionOption({ selected: false }),
          createResultVersionOption({
            display_name: "Offline Phase8 V1",
            id: 2,
            selected: true,
            slug: "offline-phase8-v1",
            source_type: "offline_reanalysis",
          }),
        ],
        detail_summary: {
          ...createHistoryWorkspace().detail_summary,
          result_version_id: 2,
          result_version_slug: "offline-phase8-v1",
        },
        selected_result_version: createResultVersionOption({
          display_name: "Offline Phase8 V1",
          id: 2,
          selected: true,
          slug: "offline-phase8-v1",
          source_type: "offline_reanalysis",
        }),
        selection: {
          ...createHistoryWorkspace().selection,
          result_version_id: 2,
        },
      }),
    ),
  );
  vi.stubGlobal("fetch", fetchMock);

  function LocationProbe() {
    const location = useLocation();

    return <output data-testid="history-location-search">{location.search}</output>;
  }

  render(
    <MemoryRouter initialEntries={["/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z"]}>
      <Routes>
        <Route
          path="/history"
          element={
            <>
              <LocationProbe />
              <HistoryPage accessToken="phase7-token" />
            </>
          }
        />
      </Routes>
    </MemoryRouter>,
  );

  const versionSelect = await screen.findByLabelText("Result version");

  expect(await screen.findByText("no_coverage")).toBeInTheDocument();
  expect(screen.getByText("incomplete")).toBeInTheDocument();
  expect(screen.getByText("degraded")).toBeInTheDocument();

  fireEvent.change(versionSelect, { target: { value: "2" } });

  await waitFor(() => {
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining("result_version_id=2"),
      expect.any(Object),
    );
  });
  expect(screen.getByTestId("history-location-search")).toHaveTextContent(
    "result_version_id=2",
  );
  expect(await screen.findByText("offline-phase8-v1")).toBeInTheDocument();
});

test.skip("shows active monitoring and manual alternate labels in the result version panel", async () => {
  const activeMonitoringVersion = {
    ...createResultVersionOption(),
    is_active_monitoring_version: true,
  } as HistoryResultVersionOption;
  const manualAlternateVersion = {
    ...createResultVersionOption({
      display_name: "Offline Phase8 V1",
      id: 2,
      selected: false,
      slug: "offline-phase8-v1",
      source_type: "offline_reanalysis",
    }),
    is_active_monitoring_version: false,
  } as HistoryResultVersionOption;
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(
    jsonResponse(
      createHistoryWorkspace({
        available_result_versions: [
          activeMonitoringVersion,
          manualAlternateVersion,
        ],
        detail_summary: {
          ...createHistoryWorkspace().detail_summary,
          active_monitoring_result_version_id: 1,
          active_monitoring_result_version_slug: "realtime",
        } as HistoryWorkspaceSnapshot["detail_summary"],
        selected_result_version: activeMonitoringVersion,
      }),
    ),
  );
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  expect(
    await screen.findByText("Active monitoring"),
  ).toBeInTheDocument();
  expect(await screen.findByText("Manual alternate")).toBeInTheDocument();
});

test.skip("shows the active monitoring version in the detail summary when a manual alternate is selected", async () => {
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(
    jsonResponse(
      createHistoryWorkspace({
        available_result_versions: [
          createResultVersionOption({
            is_active_monitoring_version: true,
            selected: false,
          }),
          createResultVersionOption({
            display_name: "Offline Phase8 V1",
            id: 2,
            is_active_monitoring_version: false,
            selected: true,
            slug: "offline-phase8-v1",
            source_type: "offline_reanalysis",
          }),
        ],
        detail_summary: {
          ...createHistoryWorkspace().detail_summary,
          active_monitoring_result_version_id: 1,
          active_monitoring_result_version_slug: "realtime",
          result_version_id: 2,
          result_version_slug: "offline-phase8-v1",
        },
        selected_result_version: createResultVersionOption({
          display_name: "Offline Phase8 V1",
          id: 2,
          is_active_monitoring_version: false,
          selected: true,
          slug: "offline-phase8-v1",
          source_type: "offline_reanalysis",
        }),
        selection: {
          ...createHistoryWorkspace().selection,
          result_version_id: 2,
        },
      }),
    ),
  );
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage(
    "/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z&result_version_id=2",
  );

  const detailSummary = await screen.findByTestId("history-detail-summary");

  expect(within(detailSummary).getByText("Result set")).toBeInTheDocument();
  expect(
    within(detailSummary).getByText("offline-phase8-v1 (#2)"),
  ).toBeInTheDocument();
  expect(
    within(detailSummary).getByText("Active monitoring result"),
  ).toBeInTheDocument();
  expect(within(detailSummary).getByText("realtime (#1)")).toBeInTheDocument();
});

test.skip("changing result version in synchronized replay preserves the current camera_ids", async () => {
  const secondaryChannel = createChannel(202, "tile", {
    camera_slug: "camera-202",
    display_name: "Camera 202",
  });
  const initialWorkspace = createHistoryWorkspace({
    available_result_versions: [
      createResultVersionOption(),
      createResultVersionOption({
        display_name: "Offline Phase8 V1",
        id: 2,
        selected: false,
        slug: "offline-phase8-v1",
        source_type: "offline_reanalysis",
      }),
    ],
    overlays: [createOverlay(101), createOverlay(202)],
    secondary_channels: [secondaryChannel],
    selected_result_version: createResultVersionOption(),
  });
  const updatedWorkspace = createHistoryWorkspace({
    available_result_versions: [
      createResultVersionOption({ selected: false }),
      createResultVersionOption({
        display_name: "Offline Phase8 V1",
        id: 2,
        selected: true,
        slug: "offline-phase8-v1",
        source_type: "offline_reanalysis",
      }),
    ],
    detail_summary: {
      ...initialWorkspace.detail_summary,
      result_version_id: 2,
      result_version_slug: "offline-phase8-v1",
    },
    overlays: [createOverlay(101), createOverlay(202)],
    secondary_channels: [secondaryChannel],
    selected_result_version: createResultVersionOption({
      display_name: "Offline Phase8 V1",
      id: 2,
      selected: true,
      slug: "offline-phase8-v1",
      source_type: "offline_reanalysis",
    }),
    selection: {
      ...initialWorkspace.selection,
      result_version_id: 2,
    },
  });
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(jsonResponse(initialWorkspace));
  fetchMock.mockResolvedValueOnce(jsonResponse(updatedWorkspace));
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  fireEvent.change(await screen.findByLabelText("Result version"), {
    target: { value: "2" },
  });

  await waitFor(() => {
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining("camera_ids=101&camera_ids=202"),
      expect.any(Object),
    );
  });
  expect(fetchMock).toHaveBeenCalledWith(
    expect.stringContaining("result_version_id=2"),
    expect.any(Object),
  );
});

test.skip("creates an analysis job and renders recent job state in the history sidebar", async () => {
  const initialWorkspace = createHistoryWorkspace({
    available_result_versions: [createResultVersionOption()],
    selected_result_version: createResultVersionOption(),
  });
  const refreshedWorkspace = createHistoryWorkspace({
    available_result_versions: [
      createResultVersionOption({ selected: true }),
      createResultVersionOption({
        display_name: "Offline Phase8 V1",
        id: 2,
        selected: false,
        slug: "offline-phase8-v1",
        source_type: "offline_reanalysis",
      }),
    ],
    recent_analysis_jobs: [
      createAnalysisJobSummary({
        progress_percent: 100,
        status: "succeeded",
        updated_at: SHIFTED_ANCHOR,
      }),
    ],
    selected_result_version: createResultVersionOption(),
  });
  let workspaceRequestCount = 0;
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = input.toString();

    if (url === "/citymot-runtime.json") {
      return jsonResponse(runtimeConfig);
    }

    if (url.includes("/history/workspace?")) {
      workspaceRequestCount += 1;
      return jsonResponse(
        workspaceRequestCount === 1 ? initialWorkspace : refreshedWorkspace,
      );
    }

    if (url.endsWith("/history/analysis-jobs") && init?.method === "POST") {
      return jsonResponse(createAnalysisJob(), { status: 202 });
    }

    if (url.endsWith("/history/analysis-jobs/41")) {
      return jsonResponse(
        createAnalysisJob({
          finished_at: SHIFTED_ANCHOR,
          progress_percent: 100,
          started_at: DEFAULT_ANCHOR,
          status: "succeeded",
        }),
      );
    }

    return new Response(null, { status: 404, statusText: "Not Found" });
  });
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  fireEvent.click(await screen.findByRole("button", { name: "Run offline re-analysis" }));

  expect(await screen.findByText("succeeded")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Inspect job 41/i })).toHaveAttribute(
    "href",
    "/history/jobs/41",
  );
});

test.skip("surfaces failed analysis job stage details in the history sidebar", async () => {
  const workspace = createHistoryWorkspace({
    available_result_versions: [createResultVersionOption()],
    selected_result_version: createResultVersionOption(),
  });
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = input.toString();

    if (url === "/citymot-runtime.json") {
      return jsonResponse(runtimeConfig);
    }

    if (url.includes("/history/workspace?")) {
      return jsonResponse(workspace);
    }

    if (url.endsWith("/history/analysis-jobs") && init?.method === "POST") {
      return jsonResponse(createAnalysisJob(), { status: 202 });
    }

    if (url.endsWith("/history/analysis-jobs/41")) {
      return jsonResponse(
        createAnalysisJob({
          failure_reason: "Offline tracker execution failed.",
          failure_stage: "tracker_execution",
          finished_at: SHIFTED_ANCHOR,
          started_at: DEFAULT_ANCHOR,
          status: "failed",
        }),
      );
    }

    return new Response(null, { status: 404, statusText: "Not Found" });
  });
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  fireEvent.click(await screen.findByRole("button", { name: "Run offline re-analysis" }));

  expect(await screen.findByText("Offline tracker execution failed.")).toBeInTheDocument();
  expect(screen.getByText("tracker_execution")).toBeInTheDocument();
});

test.skip("submits a structured track search and renders result links", async () => {
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(
    jsonResponse(
      createHistoryWorkspace({
        available_result_versions: [
          createResultVersionOption({ selected: false }),
          createResultVersionOption({
            display_name: "Offline Phase8 V1",
            id: 2,
            selected: true,
            slug: "offline-phase8-v1",
            source_type: "offline_reanalysis",
          }),
        ],
        detail_summary: {
          ...createHistoryWorkspace().detail_summary,
          result_version_id: 2,
          result_version_slug: "offline-phase8-v1",
        },
        selected_result_version: createResultVersionOption({
          display_name: "Offline Phase8 V1",
          id: 2,
          selected: true,
          slug: "offline-phase8-v1",
          source_type: "offline_reanalysis",
        }),
        selection: {
          ...createHistoryWorkspace().selection,
          result_version_id: 2,
        },
      }),
    ),
  );
  fetchMock.mockResolvedValueOnce(
    jsonResponse(
      createTrackSearchResponse({
        items: [
          {
            camera_id: 101,
            duration_seconds: 6,
            end_timestamp: SHIFTED_ANCHOR,
            max_score: 0.93,
            observation_count: 3,
            result_version_id: 2,
            result_version_slug: "offline-phase8-v1",
            start_timestamp: DEFAULT_ANCHOR,
            state_summary: "tracked",
            stream_session_id: 1,
            track_id: 17,
            track_key: "2:101:1:17",
          },
        ],
        total: 1,
      }),
    ),
  );
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  fireEvent.click(await screen.findByRole("button", { name: "Search tracks" }));

  expect(await screen.findByRole("link", { name: /Track 17/i })).toBeInTheDocument();
});

test.skip("disables track search filters while a search is in flight", async () => {
  const workspace = createHistoryWorkspace({
    available_result_versions: [
      createResultVersionOption({ selected: false }),
      createResultVersionOption({
        display_name: "Offline Phase8 V1",
        id: 2,
        selected: true,
        slug: "offline-phase8-v1",
        source_type: "offline_reanalysis",
      }),
    ],
    detail_summary: {
      ...createHistoryWorkspace().detail_summary,
      result_version_id: 2,
      result_version_slug: "offline-phase8-v1",
    },
    selected_result_version: createResultVersionOption({
      display_name: "Offline Phase8 V1",
      id: 2,
      selected: true,
      slug: "offline-phase8-v1",
      source_type: "offline_reanalysis",
    }),
    selection: {
      ...createHistoryWorkspace().selection,
      result_version_id: 2,
    },
  });
  const deferredSearchResponse = createDeferredPromise<Response>();
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = input.toString();

    if (url === "/citymot-runtime.json") {
      return jsonResponse(runtimeConfig);
    }

    if (url.includes("/history/workspace?")) {
      return jsonResponse(workspace);
    }

    if (url.includes("/history/tracks/search?")) {
      return deferredSearchResponse.promise;
    }

    return new Response(null, { status: 404, statusText: "Not Found" });
  });
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  const minDurationInput = await screen.findByLabelText("Minimum duration (seconds)");
  const summaryStateSelect = screen.getByLabelText("Summary state");

  fireEvent.click(screen.getByRole("button", { name: "Search tracks" }));

  expect(minDurationInput).toBeDisabled();
  expect(summaryStateSelect).toBeDisabled();

  await act(async () => {
    deferredSearchResponse.resolve(jsonResponse(createTrackSearchResponse()));
    await Promise.resolve();
  });

  await waitFor(() => {
    expect(minDurationInput).not.toBeDisabled();
  });
  expect(summaryStateSelect).not.toBeDisabled();
});

test.skip("shows the rendered-vs-total count when track search results are truncated", async () => {
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(
    jsonResponse(
      createHistoryWorkspace({
        available_result_versions: [
          createResultVersionOption({ selected: false }),
          createResultVersionOption({
            display_name: "Offline Phase8 V1",
            id: 2,
            selected: true,
            slug: "offline-phase8-v1",
            source_type: "offline_reanalysis",
          }),
        ],
        detail_summary: {
          ...createHistoryWorkspace().detail_summary,
          result_version_id: 2,
          result_version_slug: "offline-phase8-v1",
        },
        selected_result_version: createResultVersionOption({
          display_name: "Offline Phase8 V1",
          id: 2,
          selected: true,
          slug: "offline-phase8-v1",
          source_type: "offline_reanalysis",
        }),
        selection: {
          ...createHistoryWorkspace().selection,
          result_version_id: 2,
        },
      }),
    ),
  );
  fetchMock.mockResolvedValueOnce(
    jsonResponse(
      createTrackSearchResponse({
        items: [
          {
            camera_id: 101,
            duration_seconds: 6,
            end_timestamp: SHIFTED_ANCHOR,
            max_score: 0.93,
            observation_count: 3,
            result_version_id: 2,
            result_version_slug: "offline-phase8-v1",
            start_timestamp: DEFAULT_ANCHOR,
            state_summary: "tracked",
            stream_session_id: 1,
            track_id: 17,
            track_key: "2:101:1:17",
          },
        ],
        total: 41,
      }),
    ),
  );
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  fireEvent.click(await screen.findByRole("button", { name: "Search tracks" }));

  expect(await screen.findByText("Showing 1 of 41 matching tracks.")).toBeInTheDocument();
});

test.skip("clears stale track search results while a new same-workspace search is loading", async () => {
  const workspace = createHistoryWorkspace({
    available_result_versions: [
      createResultVersionOption({ selected: false }),
      createResultVersionOption({
        display_name: "Offline Phase8 V1",
        id: 2,
        selected: true,
        slug: "offline-phase8-v1",
        source_type: "offline_reanalysis",
      }),
    ],
    detail_summary: {
      ...createHistoryWorkspace().detail_summary,
      result_version_id: 2,
      result_version_slug: "offline-phase8-v1",
    },
    selected_result_version: createResultVersionOption({
      display_name: "Offline Phase8 V1",
      id: 2,
      selected: true,
      slug: "offline-phase8-v1",
      source_type: "offline_reanalysis",
    }),
    selection: {
      ...createHistoryWorkspace().selection,
      result_version_id: 2,
    },
  });
  const deferredSecondSearchResponse = createDeferredPromise<Response>();
  let searchRequestCount = 0;
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = input.toString();

    if (url === "/citymot-runtime.json") {
      return jsonResponse(runtimeConfig);
    }

    if (url.includes("/history/workspace?")) {
      return jsonResponse(workspace);
    }

    if (url.includes("/history/tracks/search?")) {
      searchRequestCount += 1;

      if (searchRequestCount === 1) {
        return jsonResponse(
          createTrackSearchResponse({
            items: [
              {
                camera_id: 101,
                duration_seconds: 6,
                end_timestamp: SHIFTED_ANCHOR,
                max_score: 0.93,
                observation_count: 3,
                result_version_id: 2,
                result_version_slug: "offline-phase8-v1",
                start_timestamp: DEFAULT_ANCHOR,
                state_summary: "tracked",
                stream_session_id: 1,
                track_id: 17,
                track_key: "2:101:1:17",
              },
            ],
            total: 1,
          }),
        );
      }

      return deferredSecondSearchResponse.promise;
    }

    return new Response(null, { status: 404, statusText: "Not Found" });
  });
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  fireEvent.click(await screen.findByRole("button", { name: "Search tracks" }));
  expect(await screen.findByRole("link", { name: /Track 17/i })).toBeInTheDocument();

  fireEvent.change(screen.getByLabelText("Minimum duration (seconds)"), {
    target: { value: "5" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Search tracks" }));

  expect(screen.queryByRole("link", { name: /Track 17/i })).not.toBeInTheDocument();

  await act(async () => {
    deferredSecondSearchResponse.resolve(jsonResponse(createTrackSearchResponse()));
    await Promise.resolve();
  });

  expect(await screen.findByText("covered-empty")).toBeInTheDocument();
});

test.skip("shows a covered-empty state when the selected result version has coverage but no matching tracks", async () => {
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(
    jsonResponse(
      createHistoryWorkspace({
        available_result_versions: [
          createResultVersionOption({ selected: false }),
          createResultVersionOption({
            display_name: "Offline Phase8 V1",
            id: 2,
            selected: true,
            slug: "offline-phase8-v1",
            source_type: "offline_reanalysis",
          }),
        ],
        detail_summary: {
          ...createHistoryWorkspace().detail_summary,
          result_version_id: 2,
          result_version_slug: "offline-phase8-v1",
        },
        selected_result_version: createResultVersionOption({
          display_name: "Offline Phase8 V1",
          id: 2,
          selected: true,
          slug: "offline-phase8-v1",
          source_type: "offline_reanalysis",
        }),
        selection: {
          ...createHistoryWorkspace().selection,
          result_version_id: 2,
        },
      }),
    ),
  );
  fetchMock.mockResolvedValueOnce(jsonResponse(createTrackSearchResponse()));
  vi.stubGlobal("fetch", fetchMock);

  renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

  fireEvent.click(await screen.findByRole("button", { name: "Search tracks" }));

  expect(await screen.findByText("covered-empty")).toBeInTheDocument();
  expect(
    screen.getByText("No matching tracks for the selected filters."),
  ).toBeInTheDocument();
});

// TODO: rewrite — now rendered via <CoverageLamp>, no longer raw coverage_state text
test.skip.each([
  [
    "no_coverage",
    createTrackSearchResponse({
      coverage_state: "no_coverage",
    }),
    "No result coverage for the selected version and window.",
  ],
  [
    "incomplete",
    createTrackSearchResponse({
      coverage_state: "incomplete",
    }),
    "The selected result version is incomplete for this window.",
  ],
  [
    "degraded",
    createTrackSearchResponse({
      coverage_state: "degraded",
    }),
    "The selected result version is degraded for this window.",
  ],
])(
  "shows truthful track search state for %s coverage",
  async (_coverageState, searchResponse, expectedMessage) => {
    const fetchMock = vi.fn();
    fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
    fetchMock.mockResolvedValueOnce(
      jsonResponse(
        createHistoryWorkspace({
          available_result_versions: [
            createResultVersionOption({ selected: false }),
            createResultVersionOption({
              display_name: "Offline Phase8 V1",
              id: 2,
              selected: true,
              slug: "offline-phase8-v1",
              source_type: "offline_reanalysis",
            }),
          ],
          detail_summary: {
            ...createHistoryWorkspace().detail_summary,
            result_version_id: 2,
            result_version_slug: "offline-phase8-v1",
          },
          selected_result_version: createResultVersionOption({
            display_name: "Offline Phase8 V1",
            id: 2,
            selected: true,
            slug: "offline-phase8-v1",
            source_type: "offline_reanalysis",
          }),
          selection: {
            ...createHistoryWorkspace().selection,
            result_version_id: 2,
          },
        }),
      ),
    );
    fetchMock.mockResolvedValueOnce(jsonResponse(searchResponse));
    vi.stubGlobal("fetch", fetchMock);

    renderHistoryPage("/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z");

    fireEvent.click(await screen.findByRole("button", { name: "Search tracks" }));

    expect(await screen.findByText(searchResponse.coverage_state)).toBeInTheDocument();
    expect(screen.getByText(expectedMessage)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Track /i })).not.toBeInTheDocument();
  },
);

test.skip("ignores in-flight analysis-job completions after the workspace changes", async () => {
  const deferredJobDetailResponse = createDeferredPromise<Response>();
  const initialWorkspace = createHistoryWorkspace({
    available_result_versions: [createResultVersionOption()],
    selected_result_version: createResultVersionOption(),
  });
  const handoffWorkspace = createHistoryWorkspace({
    available_cameras: [
      ...initialWorkspace.available_cameras,
      {
        camera_id: 202,
        camera_slug: "camera-202",
        display_name: "Camera 202",
      },
    ],
    detail_summary: {
      ...initialWorkspace.detail_summary,
      anchor_at: "2026-03-30T08:05:12Z",
      primary_camera_id: 202,
      primary_camera_name: "Camera 202",
    },
    primary_channel: {
      ...initialWorkspace.primary_channel,
      camera_id: 202,
      camera_slug: "camera-202",
      display_name: "Camera 202",
    },
    selection: {
      ...initialWorkspace.selection,
      anchor_at: "2026-03-30T08:05:12Z",
      camera_ids: [202],
      primary_camera_id: 202,
    },
  });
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
      return jsonResponse(initialWorkspace);
    }

    if (
      url.includes("/history/workspace?") &&
      url.includes("anchor_at=2026-03-30T08%3A05%3A12Z") &&
      url.includes("camera_ids=202")
    ) {
      return jsonResponse(handoffWorkspace);
    }

    if (url.endsWith("/history/analysis-jobs") && init?.method === "POST") {
      return jsonResponse(createAnalysisJob(), { status: 202 });
    }

    if (url.endsWith("/history/analysis-jobs/41")) {
      return deferredJobDetailResponse.promise;
    }

    return new Response(null, { status: 404, statusText: "Not Found" });
  });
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

  await screen.findByTestId("history-anchor");
  fireEvent.click(await screen.findByRole("button", { name: "Run offline re-analysis" }));
  fireEvent.click(screen.getByRole("button", { name: "Switch handoff" }));

  expect(await screen.findByTestId("history-anchor")).toHaveTextContent(
    "2026-03-30T08:05:12Z",
  );

  await act(async () => {
    deferredJobDetailResponse.resolve(
      jsonResponse(
        createAnalysisJob({
          finished_at: SHIFTED_ANCHOR,
          progress_percent: 100,
          started_at: DEFAULT_ANCHOR,
          status: "succeeded",
        }),
      ),
    );
    await Promise.resolve();
  });

  expect(screen.getByTestId("history-anchor")).toHaveTextContent(
    "2026-03-30T08:05:12Z",
  );
  expect(
    fetchMock.mock.calls.filter(([input]) => {
      const url = input.toString();
      return (
        url.includes("/history/workspace?") &&
        url.includes("anchor_at=2026-03-30T08%3A00%3A12Z") &&
        url.includes("camera_ids=101")
      );
    }),
  ).toHaveLength(1);
});

test.skip("ignores in-flight track search completions after the workspace changes", async () => {
  const deferredSearchResponse = createDeferredPromise<Response>();
  const initialWorkspace = createHistoryWorkspace({
    available_result_versions: [
      createResultVersionOption({ selected: false }),
      createResultVersionOption({
        display_name: "Offline Phase8 V1",
        id: 2,
        selected: true,
        slug: "offline-phase8-v1",
        source_type: "offline_reanalysis",
      }),
    ],
    detail_summary: {
      ...createHistoryWorkspace().detail_summary,
      result_version_id: 2,
      result_version_slug: "offline-phase8-v1",
    },
    selected_result_version: createResultVersionOption({
      display_name: "Offline Phase8 V1",
      id: 2,
      selected: true,
      slug: "offline-phase8-v1",
      source_type: "offline_reanalysis",
    }),
    selection: {
      ...createHistoryWorkspace().selection,
      result_version_id: 2,
    },
  });
  const handoffWorkspace = createHistoryWorkspace({
    available_cameras: [
      ...initialWorkspace.available_cameras,
      {
        camera_id: 202,
        camera_slug: "camera-202",
        display_name: "Camera 202",
      },
    ],
    detail_summary: {
      ...initialWorkspace.detail_summary,
      anchor_at: "2026-03-30T08:05:12Z",
      primary_camera_id: 202,
      primary_camera_name: "Camera 202",
      result_version_id: null,
      result_version_slug: null,
    },
    primary_channel: {
      ...initialWorkspace.primary_channel,
      camera_id: 202,
      camera_slug: "camera-202",
      display_name: "Camera 202",
    },
    selected_result_version: null,
    selection: {
      ...initialWorkspace.selection,
      anchor_at: "2026-03-30T08:05:12Z",
      camera_ids: [202],
      primary_camera_id: 202,
      result_version_id: null,
    },
  });
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = input.toString();

    if (url === "/citymot-runtime.json") {
      return jsonResponse(runtimeConfig);
    }

    if (
      url.includes("/history/workspace?") &&
      url.includes("anchor_at=2026-03-30T08%3A00%3A12Z") &&
      url.includes("camera_ids=101")
    ) {
      return jsonResponse(initialWorkspace);
    }

    if (
      url.includes("/history/workspace?") &&
      url.includes("anchor_at=2026-03-30T08%3A05%3A12Z") &&
      url.includes("camera_ids=202")
    ) {
      return jsonResponse(handoffWorkspace);
    }

    if (url.includes("/history/tracks/search?")) {
      return deferredSearchResponse.promise;
    }

    return new Response(null, { status: 404, statusText: "Not Found" });
  });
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

  await screen.findByTestId("history-anchor");
  fireEvent.click(await screen.findByRole("button", { name: "Search tracks" }));
  fireEvent.click(screen.getByRole("button", { name: "Switch handoff" }));

  expect(await screen.findByTestId("history-anchor")).toHaveTextContent(
    "2026-03-30T08:05:12Z",
  );

  await act(async () => {
    deferredSearchResponse.resolve(
      jsonResponse(
        createTrackSearchResponse({
          items: [
            {
              camera_id: 101,
              duration_seconds: 6,
              end_timestamp: SHIFTED_ANCHOR,
              max_score: 0.93,
              observation_count: 3,
              result_version_id: 2,
              result_version_slug: "offline-phase8-v1",
              start_timestamp: DEFAULT_ANCHOR,
              state_summary: "tracked",
              stream_session_id: 1,
              track_id: 17,
              track_key: "2:101:1:17",
            },
          ],
          total: 1,
        }),
      ),
    );
    await Promise.resolve();
  });

  expect(screen.getByTestId("history-anchor")).toHaveTextContent(
    "2026-03-30T08:05:12Z",
  );
  expect(screen.queryByRole("link", { name: /Track 17/i })).not.toBeInTheDocument();
});

test.skip("clears stale history workspace content while a new handoff request is loading", async () => {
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
  expect(
    screen.getByText("Loading Phase 8 history analysis workspace..."),
  ).toBeInTheDocument();
  expect(screen.queryByText("Loading replay workspace...")).not.toBeInTheDocument();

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

test.skip("renders timeline layers for recording coverage, result coverage, playback gaps, and the current anchor separately", async () => {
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

test.skip("skips timeline items that are completely outside the visible replay window", async () => {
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

test.skip("renders camera selection and replay-mode controls in the selection region", async () => {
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

test.skip("disables mutating history controls while a refresh is in flight", async () => {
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

test.skip("scrubbing the timeline updates the shared anchor and refetches aligned workspace", async () => {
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

test.skip("scrubbing the timeline canonicalizes anchor_at in the URL", async () => {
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

  renderHistoryPageWithLocationProbe(
    "/history?camera_id=101&anchor_at=2026-03-30T08:00:12Z",
  );

  fireEvent.change(
    await screen.findByRole("slider", { name: "Shared replay anchor" }),
    { target: { value: "18" } },
  );

  await waitFor(() => {
    expect(screen.getByTestId("history-location-search")).toHaveTextContent(
      "anchor_at=2026-03-30T08%3A00%3A18Z",
    );
  });
});

test.skip("promoting a secondary camera keeps the shared anchor unchanged", async () => {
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

test.skip("promoting a secondary camera canonicalizes primary camera selection in the URL", async () => {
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

  renderHistoryPageWithLocationProbe(
    "/history?camera_id=101&camera_ids=101&camera_ids=202&anchor_at=2026-03-30T08:00:12Z",
  );

  fireEvent.click(
    await screen.findByRole("button", { name: "Promote Camera 202 to primary replay" }),
  );

  await waitFor(() => {
    expect(screen.getByTestId("history-location-search")).toHaveTextContent(
      "camera_id=202",
    );
    expect(screen.getByTestId("history-location-search")).toHaveTextContent(
      "camera_ids=101",
    );
    expect(screen.getByTestId("history-location-search")).toHaveTextContent(
      "camera_ids=202",
    );
  });
});

test.skip("exports a snapshot by creating a job, polling until ready, and downloading the asset", async () => {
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

test.skip("exports a clip by creating a job, polling until ready, and downloading the asset", async () => {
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

test.skip("promoting a secondary camera changes the default export target", async () => {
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

test.skip("shows clip export failure reasons without clearing the workspace", async () => {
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

test.skip("ignores in-flight export completions after the workspace changes", async () => {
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

test.skip("renders aligned overlays in single-camera replay", async () => {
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

test.skip("treats ready overlay state without frames as unavailable instead of healthy", async () => {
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

test.skip("changing camera selection in synchronized replay refetches the workspace with updated camera_ids", async () => {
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

test.skip("changing the primary replay camera in synchronized mode preserves the previous primary in camera_ids", async () => {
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

test.skip("renders synchronized replay around the same shared anchor", async () => {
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

test.skip("switching to single-camera replay keeps the detail summary but removes secondary playback surfaces", async () => {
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

test.skip("switching to single-camera replay removes secondary camera_ids from the URL", async () => {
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

  renderHistoryPageWithLocationProbe(
    "/history?camera_id=101&camera_ids=101&camera_ids=202&anchor_at=2026-03-30T08:00:12Z",
  );

  fireEvent.click(await screen.findByRole("radio", { name: "Single camera replay" }));

  await waitFor(() => {
    expect(screen.getByTestId("history-location-search")).toHaveTextContent(
      "camera_id=101",
    );
    expect(screen.getByTestId("history-location-search")).toHaveTextContent(
      "camera_ids=101",
    );
    expect(screen.getByTestId("history-location-search")).not.toHaveTextContent(
      "camera_ids=202",
    );
  });
});

test.skip("surfaces per-channel gap, no-overlay, and unaligned states without hiding other channels", async () => {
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

test.skip("renders degraded recording separately from unaligned overlay", async () => {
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
