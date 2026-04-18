import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { resetApiRuntimeConfigForTests } from "../lib/api";
import type { RealtimeMediaDescriptor } from "./types";

const hlsSpies = vi.hoisted(() => ({
  attachMedia: vi.fn(),
  constructorSpy: vi.fn(),
  destroy: vi.fn(),
  isSupported: vi.fn(),
  loadSource: vi.fn(),
  on: vi.fn(),
  startLoad: vi.fn(),
  errorHandlers: [] as Array<(event: string, data: unknown) => void>,
}));

vi.mock("hls.js", () => ({
  default: class MockHls {
    static Events = {
      ERROR: "hlsError",
      MANIFEST_PARSED: "hlsManifestParsed",
    };

    static ErrorTypes = {
      NETWORK_ERROR: "networkError",
      MEDIA_ERROR: "mediaError",
    };

    static isSupported = hlsSpies.isSupported;

    constructor(config: unknown) {
      hlsSpies.constructorSpy(config);
    }

    attachMedia = hlsSpies.attachMedia;
    destroy = hlsSpies.destroy;
    loadSource = hlsSpies.loadSource;
    startLoad = hlsSpies.startLoad;
    on = (event: string, handler: (event: string, data: unknown) => void) => {
      hlsSpies.on(event, handler);
      if (event === "hlsError") {
        hlsSpies.errorHandlers.push(handler);
      }
    };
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

beforeEach(() => {
  // Reset the shared hls.js spies so each test starts with a clean slate.
  // This must run in beforeEach rather than afterEach because the global
  // setup.ts afterEach hook (cleanup()) unmounts components *after* the
  // test-local afterEach fires, and unmount calls destroy on the hls
  // instance. Resetting in beforeEach sidesteps the ordering issue.
  hlsSpies.attachMedia.mockReset();
  hlsSpies.constructorSpy.mockReset();
  hlsSpies.destroy.mockReset();
  hlsSpies.isSupported.mockReset();
  hlsSpies.loadSource.mockReset();
  hlsSpies.on.mockReset();
  hlsSpies.startLoad.mockReset();
  hlsSpies.errorHandlers.length = 0;
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  resetApiRuntimeConfigForTests();
});

function triggerFatalNetworkError(statusCode: number) {
  for (const handler of hlsSpies.errorHandlers) {
    handler("hlsError", {
      fatal: true,
      type: "networkError",
      response: { code: statusCode },
    });
  }
}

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

  test("wires hls.js with a credential-bearing xhrSetup hook", () => {
    vi.spyOn(HTMLMediaElement.prototype, "canPlayType").mockReturnValue("");
    hlsSpies.isSupported.mockReturnValue(true);

    render(<HlsVideo data-testid="player" media={readyPrimaryMedia} />);

    expect(hlsSpies.constructorSpy).toHaveBeenCalledTimes(1);
    const config = hlsSpies.constructorSpy.mock.calls[0][0] as {
      xhrSetup: (xhr: XMLHttpRequest, url: string) => void;
    };
    const xhr = { withCredentials: false } as unknown as XMLHttpRequest;
    config.xhrSetup(xhr, "https://cdn/hls.m3u8");
    expect(xhr.withCredentials).toBe(true);
  });

  test("invokes onTicketExpired when hls.js reports a fatal 403", () => {
    vi.spyOn(HTMLMediaElement.prototype, "canPlayType").mockReturnValue("");
    hlsSpies.isSupported.mockReturnValue(true);
    const onTicketExpired = vi.fn();

    render(
      <HlsVideo
        data-testid="player"
        media={readyPrimaryMedia}
        onTicketExpired={onTicketExpired}
      />,
    );

    act(() => {
      triggerFatalNetworkError(403);
    });

    expect(onTicketExpired).toHaveBeenCalledTimes(1);
    expect(hlsSpies.destroy).not.toHaveBeenCalled();
  });

  test("destroys hls and reports unavailable for fatal 404", () => {
    vi.spyOn(HTMLMediaElement.prototype, "canPlayType").mockReturnValue("");
    hlsSpies.isSupported.mockReturnValue(true);
    const onUnavailable = vi.fn();

    render(
      <HlsVideo
        data-testid="player"
        media={readyPrimaryMedia}
        onUnavailable={onUnavailable}
      />,
    );

    act(() => {
      triggerFatalNetworkError(404);
    });

    expect(onUnavailable).toHaveBeenCalledWith("not_found");
    expect(hlsSpies.destroy).toHaveBeenCalledTimes(1);
  });

  test("retries with backoff on 503 and surfaces service_unavailable after exhausting attempts", () => {
    vi.useFakeTimers();
    try {
      vi.spyOn(HTMLMediaElement.prototype, "canPlayType").mockReturnValue("");
      hlsSpies.isSupported.mockReturnValue(true);
      const onUnavailable = vi.fn();

      render(
        <HlsVideo
          data-testid="player"
          media={readyPrimaryMedia}
          onUnavailable={onUnavailable}
        />,
      );

      // First three 503s should each queue a retry, not destroy the player.
      for (let attempt = 0; attempt < 3; attempt += 1) {
        act(() => {
          triggerFatalNetworkError(503);
        });
        expect(onUnavailable).not.toHaveBeenCalled();
        expect(hlsSpies.destroy).not.toHaveBeenCalled();
        act(() => {
          vi.advanceTimersByTime(2000);
        });
      }
      expect(hlsSpies.startLoad).toHaveBeenCalledTimes(3);

      // Fourth 503 exceeds the attempt budget.
      act(() => {
        triggerFatalNetworkError(503);
      });
      expect(onUnavailable).toHaveBeenCalledWith("service_unavailable");
      expect(hlsSpies.destroy).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });

  test("falls back to startLoad for fatal network errors without a response code", () => {
    vi.spyOn(HTMLMediaElement.prototype, "canPlayType").mockReturnValue("");
    hlsSpies.isSupported.mockReturnValue(true);

    render(<HlsVideo data-testid="player" media={readyPrimaryMedia} />);

    act(() => {
      for (const handler of hlsSpies.errorHandlers) {
        handler("hlsError", { fatal: true, type: "networkError" });
      }
    });

    expect(hlsSpies.startLoad).toHaveBeenCalledTimes(1);
    expect(hlsSpies.destroy).not.toHaveBeenCalled();
  });
});
