import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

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

const readyPrimaryMedia: RealtimeMediaDescriptor = {
  camera_id: 7,
  expires_at: "2026-03-31T02:00:00Z",
  latency_class: "live",
  playlist_url: "https://example.com/live.m3u8",
  profile: "primary",
  status: "ready",
};

afterEach(() => {
  hlsSpies.attachMedia.mockReset();
  hlsSpies.destroy.mockReset();
  hlsSpies.isSupported.mockReset();
  hlsSpies.loadSource.mockReset();
  hlsSpies.on.mockReset();
  vi.restoreAllMocks();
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

  test("falls back to hls.js when native HLS playback is unavailable", () => {
    vi.spyOn(HTMLMediaElement.prototype, "canPlayType").mockReturnValue("");
    hlsSpies.isSupported.mockReturnValue(true);

    render(<HlsVideo data-testid="player" media={readyPrimaryMedia} />);

    expect(hlsSpies.loadSource).toHaveBeenCalledWith(readyPrimaryMedia.playlist_url);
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
});
