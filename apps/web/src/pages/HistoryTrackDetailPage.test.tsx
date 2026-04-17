// TODO: rewrite for redesigned UI
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";

import { fetchHistoryTrackPreviewUrl } from "../history/historyApi";
import { resetApiRuntimeConfigForTests } from "../lib/api";
import { HistoryTrackDetailPage } from "./HistoryTrackDetailPage";

const runtimeConfig = {
  app_name: "City MOT Platform",
  api_prefix: "/api/v1",
  api_base_url: "http://localhost:8000/api/v1",
};

const DEFAULT_ANCHOR = "2026-03-30T08:00:12Z";
const SHIFTED_ANCHOR = "2026-03-30T08:00:18Z";

function jsonResponse(body: unknown, init: ResponseInit = {}) {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: {
      "Content-Type": "application/json",
    },
    ...init,
  });
}

function installPreviewUrlStubs() {
  const originalCreateObjectUrl = Object.getOwnPropertyDescriptor(URL, "createObjectURL");
  const originalRevokeObjectUrl = Object.getOwnPropertyDescriptor(URL, "revokeObjectURL");
  const createObjectURL = vi
    .fn()
    .mockReturnValueOnce("blob:history-track-preview-1")
    .mockReturnValueOnce("blob:history-track-preview-2")
    .mockReturnValueOnce("blob:history-track-preview-3");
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

  return {
    createObjectURL,
    restore() {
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

afterEach(() => {
  vi.unstubAllGlobals();
  resetApiRuntimeConfigForTests();
});

test.skip("loads track detail and renders a handoff link back to /history", async () => {
  const previewUrlStubs = installPreviewUrlStubs();
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = input.toString();

    if (url === "/citymot-runtime.json") {
      return Promise.resolve(jsonResponse(runtimeConfig));
    }

    if (url.includes("/history/tracks/2%3A101%3A1%3A17")) {
      return Promise.resolve(
        jsonResponse({
          track_key: "2:101:1:17",
          camera_id: 101,
          camera_display_name: "Camera 101",
          stream_session_id: 1,
          track_id: 17,
          result_version_id: 2,
          result_version_slug: "offline-phase8-v1",
          start_timestamp: DEFAULT_ANCHOR,
          end_timestamp: SHIFTED_ANCHOR,
          duration_seconds: 6,
          observation_count: 3,
          state_summary: "tracked",
          trajectory_summary: {
            dominant_state: "tracked",
            start_anchor: [20, 25],
            end_anchor: [24, 29],
          },
          representative_frames: [
            {
              frame_index: 0,
              absolute_timestamp: DEFAULT_ANCHOR,
              bbox: [10, 10, 30, 40],
              score: 0.92,
              alignment_status: "aligned",
              preview_image_url:
                "/api/v1/history/tracks/2:101:1:17/representative-frames/0/preview",
            },
            {
              frame_index: 1,
              absolute_timestamp: "2026-03-30T08:00:14Z",
              bbox: [12, 12, 32, 42],
              score: 0.9,
              alignment_status: "aligned",
              preview_image_url:
                "/api/v1/history/tracks/2:101:1:17/representative-frames/1/preview",
            },
            {
              frame_index: 2,
              absolute_timestamp: SHIFTED_ANCHOR,
              bbox: [14, 14, 34, 44],
              score: 0.88,
              alignment_status: "aligned",
              preview_image_url:
                "/api/v1/history/tracks/2:101:1:17/representative-frames/2/preview",
            },
          ],
          history_handoff: {
            camera_id: 101,
            anchor_at: "2026-03-30T08:00:14Z",
            anchor_state: "clamped",
            result_version_id: 2,
            track_key: "2:101:1:17",
          },
        }),
      );
    }

    if (url.includes("/representative-frames/")) {
      return Promise.resolve(
        new Response("preview-binary", {
          status: 200,
          headers: {
            "Content-Type": "image/jpeg",
          },
        }),
      );
    }

    return Promise.reject(new Error(`Unhandled request: ${url}`));
  });
  vi.stubGlobal("fetch", fetchMock);

  try {
    const { unmount } = render(
      <MemoryRouter
        future={{ v7_relativeSplatPath: true, v7_startTransition: true }}
        initialEntries={["/history/tracks/2:101:1:17"]}
      >
        <Routes>
          <Route
            path="/history/tracks/:trackKey"
            element={<HistoryTrackDetailPage accessToken="phase8-token" />}
          />
        </Routes>
      </MemoryRouter>,
    );

    expect(await screen.findByRole("heading", { name: "Track 17" })).toBeInTheDocument();
    expect(screen.getByText("Camera 101")).toBeInTheDocument();
    expect(screen.getByText(DEFAULT_ANCHOR)).toBeInTheDocument();
    expect(screen.getByText(SHIFTED_ANCHOR)).toBeInTheDocument();
    expect(screen.getByText("6.0s")).toBeInTheDocument();
    expect(screen.getByText("3")).toBeInTheDocument();
    expect(screen.getByText("tracked")).toBeInTheDocument();

    const previewImages = screen.getAllByRole("img", { name: /Representative frame/i });

    await waitFor(() => {
      expect(previewUrlStubs.createObjectURL).toHaveBeenCalledTimes(3);
    });

    expect(previewImages.map((image) => image.getAttribute("src"))).toEqual([
      "blob:history-track-preview-1",
      "blob:history-track-preview-2",
      "blob:history-track-preview-3",
    ]);

    const previewRequests = fetchMock.mock.calls.filter(([input]) =>
      input.toString().includes("/representative-frames/"),
    );

    expect(previewRequests).toHaveLength(3);
    for (const [, init] of previewRequests) {
      expect(init?.headers).toMatchObject({
        Authorization: "Bearer phase8-token",
      });
    }

    expect(
      screen.getByText("History handoff uses the nearest valid replay anchor for this track."),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open in history" })).toHaveAttribute(
      "href",
      "/history?camera_id=101&anchor_at=2026-03-30T08%3A00%3A14Z&result_version_id=2",
    );

    unmount();

    expect(previewUrlStubs.revokeObjectURL).toHaveBeenNthCalledWith(
      1,
      "blob:history-track-preview-1",
    );
    expect(previewUrlStubs.revokeObjectURL).toHaveBeenNthCalledWith(
      2,
      "blob:history-track-preview-2",
    );
    expect(previewUrlStubs.revokeObjectURL).toHaveBeenNthCalledWith(
      3,
      "blob:history-track-preview-3",
    );
  } finally {
    previewUrlStubs.restore();
  }
});

test.skip("renders an exact handoff notice when the replay anchor is not clamped", async () => {
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(
    jsonResponse({
      track_key: "2:101:1:18",
      camera_id: 101,
      camera_display_name: "Camera 101",
      stream_session_id: 1,
      track_id: 18,
      result_version_id: 2,
      result_version_slug: "offline-phase8-v1",
      start_timestamp: DEFAULT_ANCHOR,
      end_timestamp: SHIFTED_ANCHOR,
      duration_seconds: 6,
      observation_count: 2,
      state_summary: "tracked",
      trajectory_summary: {
        dominant_state: "tracked",
        start_anchor: [18, 21],
        end_anchor: [24, 29],
      },
      representative_frames: [
        {
          frame_index: 0,
          absolute_timestamp: DEFAULT_ANCHOR,
          bbox: [10, 10, 30, 40],
          score: 0.92,
          alignment_status: "aligned",
          preview_image_url: "/api/v1/history/tracks/2:101:1:18/representative-frames/0/preview",
        },
      ],
      history_handoff: {
        camera_id: 101,
        anchor_at: DEFAULT_ANCHOR,
        anchor_state: "exact",
        result_version_id: 2,
        track_key: "2:101:1:18",
      },
    }),
  );
  vi.stubGlobal("fetch", fetchMock);

  render(
    <MemoryRouter
      future={{ v7_relativeSplatPath: true, v7_startTransition: true }}
      initialEntries={["/history/tracks/2:101:1:18"]}
    >
      <Routes>
        <Route
          path="/history/tracks/:trackKey"
          element={<HistoryTrackDetailPage accessToken="phase8-token" />}
        />
      </Routes>
    </MemoryRouter>,
  );

  expect(await screen.findByRole("heading", { name: "Track 18" })).toBeInTheDocument();
  expect(
    screen.getByText("History handoff reopens the exact replay anchor for this track."),
  ).toBeInTheDocument();
});

test.skip("rejects third-party preview URLs before sending bearer auth", async () => {
  const previewUrlStubs = installPreviewUrlStubs();
  const fetchMock = vi.fn((input: RequestInfo | URL) => {
    const url = input.toString();

    if (url === "/citymot-runtime.json") {
      return Promise.resolve(jsonResponse(runtimeConfig));
    }

    if (url === "https://thirdparty.example/preview.jpg") {
      return Promise.resolve(
        new Response("preview-binary", {
          status: 200,
          headers: {
            "Content-Type": "image/jpeg",
          },
        }),
      );
    }

    return Promise.reject(new Error(`Unhandled request: ${url}`));
  });
  vi.stubGlobal("fetch", fetchMock);

  try {
    await expect(
      fetchHistoryTrackPreviewUrl(
        "phase8-token",
        "https://thirdparty.example/preview.jpg",
      ),
    ).rejects.toThrow(/preview/i);

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(previewUrlStubs.createObjectURL).not.toHaveBeenCalled();
  } finally {
    previewUrlStubs.restore();
  }
});

test.skip("rejects same-origin preview URLs outside the configured API base path", async () => {
  const previewUrlStubs = installPreviewUrlStubs();
  const fetchMock = vi.fn((input: RequestInfo | URL) => {
    const url = input.toString();

    if (url === "/citymot-runtime.json") {
      return Promise.resolve(jsonResponse(runtimeConfig));
    }

    if (url === "http://localhost:8000/not-api/preview.jpg") {
      return Promise.resolve(
        new Response("preview-binary", {
          status: 200,
          headers: {
            "Content-Type": "image/jpeg",
          },
        }),
      );
    }

    return Promise.reject(new Error(`Unhandled request: ${url}`));
  });
  vi.stubGlobal("fetch", fetchMock);

  try {
    await expect(
      fetchHistoryTrackPreviewUrl(
        "phase8-token",
        "http://localhost:8000/not-api/preview.jpg",
      ),
    ).rejects.toThrow(/preview/i);

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(previewUrlStubs.createObjectURL).not.toHaveBeenCalled();
  } finally {
    previewUrlStubs.restore();
  }
});
