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

  emitMessageData(data: string) {
    for (const listener of this.listeners.get("message") ?? []) {
      listener({ data } as MessageEvent);
    }
  }
}

afterEach(() => {
  FakeWebSocket.instances = [];
  vi.useRealTimers();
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

  test("reconnects after an unexpected close, toggles stale state, and requests a snapshot refresh after reconnect", async () => {
    vi.useFakeTimers();

    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      expect(input.toString()).toBe("/citymot-runtime.json");
      return Promise.resolve(jsonResponse(runtimeConfig));
    });
    const snapshotRefreshReasons: string[] = [];
    const staleStates: boolean[] = [];

    vi.stubGlobal("fetch", fetchMock);

    await connectRealtimeSocket({
      onSnapshotRefreshRequired: ({ reason }) => {
        snapshotRefreshReasons.push(reason);
      },
      onStaleStateChange: (isStale) => {
        staleStates.push(isStale);
      },
      reconnectDelayMs: 250,
      ticket: "phase6-ticket",
      webSocketFactory: FakeWebSocket as never,
    });

    const firstSocket = FakeWebSocket.instances[0];
    firstSocket.emit("open", {} as Event);
    firstSocket.emit("close", { code: 1006 } as CloseEvent);

    expect(staleStates).toEqual([true]);

    await vi.advanceTimersByTimeAsync(250);

    expect(FakeWebSocket.instances).toHaveLength(2);

    const secondSocket = FakeWebSocket.instances[1];
    secondSocket.emit("open", {} as Event);

    expect(staleStates).toEqual([true, false]);
    expect(snapshotRefreshReasons).toEqual(["reconnected"]);
  });

  test("surfaces malformed frames through a controlled error callback and keeps processing later messages", async () => {
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      expect(input.toString()).toBe("/citymot-runtime.json");
      return Promise.resolve(jsonResponse(runtimeConfig));
    });
    const parseErrors: string[] = [];
    const received: RealtimeSocketMessage[] = [];

    vi.stubGlobal("fetch", fetchMock);

    await connectRealtimeSocket({
      onMalformedMessage: ({ rawData }) => {
        parseErrors.push(rawData);
      },
      onMessage: (message) => {
        received.push(message);
      },
      ticket: "phase6-ticket",
      webSocketFactory: FakeWebSocket as never,
    });

    const socket = FakeWebSocket.instances[0];
    socket.emitMessageData("{bad json");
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

    expect(parseErrors).toEqual(["{bad json"]);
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
  });

  test("exposes an explicit snapshot refresh callback for dashboard refresh messages", async () => {
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      expect(input.toString()).toBe("/citymot-runtime.json");
      return Promise.resolve(jsonResponse(runtimeConfig));
    });
    const snapshotRefreshReasons: string[] = [];

    vi.stubGlobal("fetch", fetchMock);

    await connectRealtimeSocket({
      onSnapshotRefreshRequired: ({ reason }) => {
        snapshotRefreshReasons.push(reason);
      },
      ticket: "phase6-ticket",
      webSocketFactory: FakeWebSocket as never,
    });

    const socket = FakeWebSocket.instances[0];
    socket.emit("message", {
      type: "dashboard.snapshot.refreshed",
      snapshot: {
        channels: [],
        events: [],
        focus: {
          auto_follow_enabled: true,
          camera_id: null,
          cooldown_active: false,
          last_switch_reason: null,
          locked_camera_id: null,
          mode: "auto_follow",
          return_camera_id: null,
        },
        media: [],
        server_time: "2026-03-31T02:00:00Z",
        ws_ticket: "next-ticket",
      },
    });

    expect(snapshotRefreshReasons).toEqual(["server-requested"]);
  });

  test("exposes the live active socket after reconnect and closes that active socket", async () => {
    vi.useFakeTimers();

    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      expect(input.toString()).toBe("/citymot-runtime.json");
      return Promise.resolve(jsonResponse(runtimeConfig));
    });

    vi.stubGlobal("fetch", fetchMock);

    const connection = await connectRealtimeSocket({
      reconnectDelayMs: 250,
      ticket: "phase6-ticket",
      webSocketFactory: FakeWebSocket as never,
    });

    const firstSocket = FakeWebSocket.instances[0];
    expect(connection.socket).toBe(firstSocket);

    firstSocket.emit("close", { code: 1006 } as CloseEvent);
    await vi.advanceTimersByTimeAsync(250);

    const secondSocket = FakeWebSocket.instances[1];

    expect(connection.socket).toBe(secondSocket);

    connection.close(1000, "done");

    expect(firstSocket.close).not.toHaveBeenCalled();
    expect(secondSocket.close).toHaveBeenCalledWith(1000, "done");
  });
});
