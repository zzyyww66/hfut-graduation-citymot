import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { resetApiRuntimeConfigForTests } from "../lib/api";
import type { RealtimeMediaDescriptor } from "./types";

const hlsSpies = vi.hoisted(() => ({
  attachMedia: vi.fn(),
  destroy: vi.fn(),
  isSupported: vi.fn(),
  loadSource: vi.fn(),
  on: vi.fn(),
}));

vi.mock("hls.js", () => ({
  default: class MockHls {
    static Events = {
      ERROR: "hlsError",
    };

    static isSupported = hlsSpies.isSupported;

    attachMedia = hlsSpies.attachMedia;
    destroy = hlsSpies.destroy;
    loadSource = hlsSpies.loadSource;
    on = hlsSpies.on;
  },
}));

import { HlsVideo } from "./HlsVideo";

const runtimeConfig = {
  app_name: "City MOT Platform",
  api_prefix: "/api/v1",
  api_base_url: "http://localhost:8000/api/v1",
};

const readyPrimaryMedia: RealtimeMediaDescriptor = {
  camera_id: 7,
  expires_at: "2026-03-31T02:00:00Z",
  latency_class: "live",
  playlist_url: "https://example.com/live.m3u8",
  profile: "primary",
  status: "ready",
};

function jsonResponse(body: unknown, init: ResponseInit = {}) {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
    ...init,
  });
}

afterEach(() => {
  hlsSpies.attachMedia.mockReset();
  hlsSpies.destroy.mockReset();
  hlsSpies.isSupported.mockReset();
  hlsSpies.loadSource.mockReset();
  hlsSpies.on.mockReset();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  resetApiRuntimeConfigForTests();
});

describe("HlsVideo", () => {
  test("uses the native video element when the browser can play HLS directly", () => {
    vi.spyOn(HTMLMediaElement.prototype, "canPlayType").mockReturnValue("probably");
    hlsSpies.isSupported.mockReturnValue(true);

    render(<HlsVideo data-testid="player" media={readyPrimaryMedia} />);

    expect(screen.getByTestId("player")).toHaveAttribute(
      "src",
      readyPrimaryMedia.playlist_url,
    );
    expect(hlsSpies.loadSource).not.toHaveBeenCalled();
    expect(hlsSpies.attachMedia).not.toHaveBeenCalled();
  });

  test("prefers hls.js when native HLS support is only reported as maybe", () => {
    vi.spyOn(HTMLMediaElement.prototype, "canPlayType").mockReturnValue("maybe");
    hlsSpies.isSupported.mockReturnValue(true);

    render(<HlsVideo data-testid="player" media={readyPrimaryMedia} />);

    expect(hlsSpies.loadSource).toHaveBeenCalledWith(readyPrimaryMedia.playlist_url);
    expect(hlsSpies.attachMedia).toHaveBeenCalledWith(screen.getByTestId("player"));
  });

  test("falls back to hls.js when native HLS playback is unavailable", () => {
    vi.spyOn(HTMLMediaElement.prototype, "canPlayType").mockReturnValue("");
    hlsSpies.isSupported.mockReturnValue(true);

    render(<HlsVideo data-testid="player" media={readyPrimaryMedia} />);

    expect(hlsSpies.loadSource).toHaveBeenCalledWith(readyPrimaryMedia.playlist_url);
    expect(hlsSpies.attachMedia).toHaveBeenCalledWith(screen.getByTestId("player"));
  });

  test("resolves relative playlist URLs against the runtime API origin for native playback", async () => {
    vi.spyOn(HTMLMediaElement.prototype, "canPlayType").mockReturnValue("probably");
    hlsSpies.isSupported.mockReturnValue(true);
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => jsonResponse(runtimeConfig)),
    );

    render(
      <HlsVideo
        data-testid="player"
        media={{
          ...readyPrimaryMedia,
          playlist_url: "/api/v1/realtime/media/channel-7/primary.m3u8",
        }}
      />,
    );

    await waitFor(() => {
      expect(screen.getByTestId("player")).toHaveAttribute(
        "src",
        "http://localhost:8000/api/v1/realtime/media/channel-7/primary.m3u8",
      );
    });
    expect(hlsSpies.loadSource).not.toHaveBeenCalled();
  });

  test("resolves relative playlist URLs against the runtime API origin before handing them to hls.js", async () => {
    vi.spyOn(HTMLMediaElement.prototype, "canPlayType").mockReturnValue("");
    hlsSpies.isSupported.mockReturnValue(true);
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => jsonResponse(runtimeConfig)),
    );

    render(
      <HlsVideo
        data-testid="player"
        media={{
          ...readyPrimaryMedia,
          playlist_url: "/api/v1/realtime/media/channel-7/primary.m3u8",
        }}
      />,
    );

    await waitFor(() => {
      expect(hlsSpies.loadSource).toHaveBeenCalledWith(
        "http://localhost:8000/api/v1/realtime/media/channel-7/primary.m3u8",
      );
    });
    expect(hlsSpies.attachMedia).toHaveBeenCalledWith(screen.getByTestId("player"));
  });

  test("destroys the active hls.js instance when the component unmounts", () => {
    vi.spyOn(HTMLMediaElement.prototype, "canPlayType").mockReturnValue("");
    hlsSpies.isSupported.mockReturnValue(true);

    const view = render(<HlsVideo data-testid="player" media={readyPrimaryMedia} />);

    view.unmount();

    expect(hlsSpies.destroy).toHaveBeenCalled();
  });

  test("does not start playback when the realtime media descriptor is not ready", () => {
    vi.spyOn(HTMLMediaElement.prototype, "canPlayType").mockReturnValue("probably");
    hlsSpies.isSupported.mockReturnValue(true);

    render(
      <HlsVideo
        data-testid="player"
        media={{ ...readyPrimaryMedia, status: "degraded" }}
      />,
    );

    expect(screen.getByTestId("player")).not.toHaveAttribute("src");
    expect(hlsSpies.loadSource).not.toHaveBeenCalled();
  });

  test("does not recreate hls.js for an equivalent media descriptor rerender", () => {
    vi.spyOn(HTMLMediaElement.prototype, "canPlayType").mockReturnValue("");
    hlsSpies.isSupported.mockReturnValue(true);

    const view = render(<HlsVideo data-testid="player" media={readyPrimaryMedia} />);

    view.rerender(
      <HlsVideo
        data-testid="player"
        media={{ ...readyPrimaryMedia }}
      />,
    );

    expect(hlsSpies.loadSource).toHaveBeenCalledTimes(1);
    expect(hlsSpies.attachMedia).toHaveBeenCalledTimes(1);
    expect(hlsSpies.destroy).not.toHaveBeenCalled();
  });

  test("does not recreate playback when only the playback callback identity changes", () => {
    vi.spyOn(HTMLMediaElement.prototype, "canPlayType").mockReturnValue("");
    hlsSpies.isSupported.mockReturnValue(true);

    const view = render(
      <HlsVideo
        data-testid="player"
        media={readyPrimaryMedia}
        onPlaybackStateChange={vi.fn()}
      />,
    );

    view.rerender(
      <HlsVideo
        data-testid="player"
        media={{ ...readyPrimaryMedia }}
        onPlaybackStateChange={vi.fn()}
      />,
    );

    expect(hlsSpies.loadSource).toHaveBeenCalledTimes(1);
    expect(hlsSpies.attachMedia).toHaveBeenCalledTimes(1);
  });
});
