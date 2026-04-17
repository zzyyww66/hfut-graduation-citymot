import { afterEach, describe, expect, test, vi } from "vitest";

import { resetApiRuntimeConfigForTests } from "../lib/api";

import {
  getRealtimeDashboard,
  patchRealtimeFocus,
  refreshRealtimeOverlay,
} from "./realtimeApi";
import type {
  RealtimeDashboardSnapshot,
  RealtimeFocusState,
  RealtimeOverlay,
} from "./types";

function jsonResponse(body: unknown, init: ResponseInit = {}) {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: {
      "Content-Type": "application/json",
    },
    ...init,
  });
}

const runtimeConfig = {
  app_name: "Configured City MOT",
  api_prefix: "/api/v1",
  api_base_url: "http://localhost:9000/api/v1",
};

afterEach(() => {
  vi.unstubAllGlobals();
  resetApiRuntimeConfigForTests();
});

describe("realtimeApi", () => {
  test("fetches the phase 6 realtime dashboard bootstrap snapshot", async () => {
    const dashboard: RealtimeDashboardSnapshot = {
      channels: [],
      events: [],
      focus: {
        auto_follow_enabled: true,
        camera_id: 7,
        cooldown_active: false,
        last_switch_reason: "result:intrusion_detected",
        locked_camera_id: null,
        mode: "auto_follow",
        return_camera_id: null,
      },
      media: [],
      dropped_message_count: 0,
      projection_revision: 1,
      publication_policy: "full_grid",
      server_time: "2026-03-31T02:00:00Z",
      ws_ticket: "ticket-123",
    };

    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = input.toString();

      if (url === "/citymot-runtime.json") {
        return Promise.resolve(jsonResponse(runtimeConfig));
      }

      expect(url).toBe("http://localhost:9000/api/v1/realtime/dashboard");
      expect(init?.headers).toMatchObject({
        Accept: "application/json",
        Authorization: "Bearer operator-token",
      });
      return Promise.resolve(jsonResponse(dashboard));
    });

    vi.stubGlobal("fetch", fetchMock);

    await expect(getRealtimeDashboard("operator-token")).resolves.toEqual(dashboard);
  });

  test("patches the phase 6 realtime focus state", async () => {
    const focusState: RealtimeFocusState = {
      auto_follow_enabled: false,
      camera_id: 11,
      cooldown_active: false,
      last_switch_reason: "manual",
      locked_camera_id: 11,
      mode: "manual_locked",
      return_camera_id: null,
    };

    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = input.toString();

      if (url === "/citymot-runtime.json") {
        return Promise.resolve(jsonResponse(runtimeConfig));
      }

      expect(url).toBe("http://localhost:9000/api/v1/realtime/focus");
      expect(init?.method).toBe("PATCH");
      expect(init?.headers).toMatchObject({
        Accept: "application/json",
        Authorization: "Bearer operator-token",
        "Content-Type": "application/json",
      });
      expect(init?.body).toBe(
        JSON.stringify({
          mode: "manual_locked",
          camera_id: 11,
          auto_follow_enabled: false,
        }),
      );
      return Promise.resolve(jsonResponse(focusState));
    });

    vi.stubGlobal("fetch", fetchMock);

    await expect(
      patchRealtimeFocus("operator-token", {
        mode: "manual_locked",
        camera_id: 11,
        auto_follow_enabled: false,
      }),
    ).resolves.toEqual(focusState);
  });

  test("refreshes the phase 6 overlay proxy for a camera window", async () => {
    const overlay: RealtimeOverlay = {
      alignment_warning_count_total: 1,
      camera_id: 7,
      dataset_slug: "phase8-demo14-boxmot-baseline",
      frames: [],
      result_version_id: 3,
      result_version_slug: "realtime",
      frame_width: 1280,
      frame_height: 720,
    };

    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = input.toString();

      if (url === "/citymot-runtime.json") {
        return Promise.resolve(jsonResponse(runtimeConfig));
      }

      expect(url).toBe(
        "http://localhost:9000/api/v1/realtime/cameras/7/overlay?start=2026-03-31T01%3A59%3A50Z&end=2026-03-31T02%3A00%3A00Z",
      );
      expect(init?.method).toBe("GET");
      expect(init?.headers).toMatchObject({
        Accept: "application/json",
        Authorization: "Bearer operator-token",
      });
      return Promise.resolve(jsonResponse(overlay));
    });

    vi.stubGlobal("fetch", fetchMock);

    await expect(
      refreshRealtimeOverlay(7, "operator-token", {
        start: "2026-03-31T01:59:50Z",
        end: "2026-03-31T02:00:00Z",
      }),
    ).resolves.toEqual(overlay);
  });
});
