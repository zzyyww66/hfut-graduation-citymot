import { afterEach, describe, expect, test, vi } from "vitest";

import {
  apiRequest,
  buildApiWebSocketUrl,
  resetApiRuntimeConfigForTests,
} from "./api";

function jsonResponse(body: unknown, init: ResponseInit = {}) {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: {
      "Content-Type": "application/json",
    },
    ...init,
  });
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  resetApiRuntimeConfigForTests();
});

describe("API runtime config", () => {
  test("loads API base URL from the runtime config endpoint before issuing requests", async () => {
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = input.toString();

      if (url === "/citymot-runtime.json") {
        return Promise.resolve(
          jsonResponse({
            app_name: "Configured City MOT",
            api_prefix: "/api/internal",
            api_base_url: "http://localhost:9000/api/internal",
          }),
        );
      }

      expect(url).toBe("http://localhost:9000/api/internal/auth/me");
      expect(init?.headers).toMatchObject({
        Accept: "application/json",
      });
      return Promise.resolve(jsonResponse({ status: "ok" }));
    });

    vi.stubGlobal("fetch", fetchMock);

    const payload = await apiRequest<{ status: string }>("/auth/me");

    expect(payload).toEqual({ status: "ok" });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  test("derives websocket URLs from the runtime-configured API base URL", async () => {
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      expect(input.toString()).toBe("/citymot-runtime.json");

      return Promise.resolve(
        jsonResponse({
          app_name: "Configured City MOT",
          api_prefix: "/api/internal",
          api_base_url: "https://realtime.citymot.test/api/internal",
        }),
      );
    });

    vi.stubGlobal("fetch", fetchMock);

    await expect(
      buildApiWebSocketUrl("/realtime/ws?ticket=phase6-ticket"),
    ).resolves.toBe("wss://realtime.citymot.test/api/internal/realtime/ws?ticket=phase6-ticket");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  test("aborts API requests that exceed the configured timeout", async () => {
    vi.useFakeTimers();

    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = input.toString();

      if (url === "/citymot-runtime.json") {
        return Promise.resolve(
          jsonResponse({
            app_name: "Configured City MOT",
            api_prefix: "/api/internal",
            api_base_url: "http://localhost:9000/api/internal",
          }),
        );
      }

      return new Promise<Response>((_resolve, reject) => {
        init?.signal?.addEventListener("abort", () => {
          reject(new DOMException("The operation was aborted.", "AbortError"));
        });
      });
    });

    vi.stubGlobal("fetch", fetchMock);

    const requestPromise = apiRequest<{ status: string }>("/auth/me", {
      timeoutMs: 50,
    });
    const expectation = expect(requestPromise).rejects.toMatchObject({
      name: "AbortError",
    });

    await vi.advanceTimersByTimeAsync(50);

    await expectation;
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});
