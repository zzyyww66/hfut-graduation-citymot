import { afterEach, describe, expect, test, vi } from "vitest";

import { resetApiRuntimeConfigForTests } from "../lib/api";

import { connectRealtimeSocket } from "./realtimeSocket";
import type { RealtimeSocketMessage } from "./types";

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

class FakeWebSocket {
  static instances: FakeWebSocket[] = [];

  close = vi.fn();
  listeners = new Map<string, Set<(event: Event) => void>>();
  url: string;

  constructor(url: string) {
    this.url = url;
    FakeWebSocket.instances.push(this);
  }

  addEventListener(type: string, listener: (event: Event) => void) {
    const listeners = this.listeners.get(type) ?? new Set();
    listeners.add(listener);
    this.listeners.set(type, listeners);
  }

  removeEventListener(type: string, listener: (event: Event) => void) {
    this.listeners.get(type)?.delete(listener);
  }

  emit(type: string, payload: unknown) {
    const event =
      type === "message"
        ? ({ data: JSON.stringify(payload) } as MessageEvent)
        : (payload as Event);

    for (const listener of this.listeners.get(type) ?? []) {
      listener(event);
    }
  }
}

afterEach(() => {
  FakeWebSocket.instances = [];
  vi.unstubAllGlobals();
  resetApiRuntimeConfigForTests();
});

describe("connectRealtimeSocket", () => {
  test("uses the runtime-configured API base URL for the websocket transport and parses messages", async () => {
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      expect(input.toString()).toBe("/citymot-runtime.json");
      return Promise.resolve(jsonResponse(runtimeConfig));
    });
    const received: RealtimeSocketMessage[] = [];

    vi.stubGlobal("fetch", fetchMock);

    const connection = await connectRealtimeSocket({
      onMessage: (message) => {
        received.push(message);
      },
      ticket: "phase6-ticket",
      webSocketFactory: FakeWebSocket as never,
    });

    const socket = FakeWebSocket.instances[0];

    expect(socket?.url).toBe(
      "ws://localhost:9000/api/v1/realtime/ws?ticket=phase6-ticket",
    );

    socket.emit("message", {
      type: "focus.updated",
      focus: {
        auto_follow_enabled: false,
        camera_id: 7,
        cooldown_active: false,
        last_switch_reason: "manual",
        locked_camera_id: 7,
        mode: "manual_locked",
        return_camera_id: null,
      },
    });

    expect(received).toEqual([
      {
        type: "focus.updated",
        focus: {
          auto_follow_enabled: false,
          camera_id: 7,
          cooldown_active: false,
          last_switch_reason: "manual",
          locked_camera_id: 7,
          mode: "manual_locked",
          return_camera_id: null,
        },
      },
    ]);

    connection.close(1000, "done");

    expect(socket.close).toHaveBeenCalledWith(1000, "done");
  });
});
