import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import App from "./App";
import type { SessionPayload } from "./auth/types";
import { resetApiRuntimeConfigForTests } from "./lib/api";

const SESSION_STORAGE_KEY = "citymot.auth.session";
const DEFAULT_RUNTIME_CONFIG = {
  app_name: "City MOT Platform",
  api_prefix: "/api/v1",
  api_base_url: "http://localhost:8000/api/v1",
};

type MockSession = {
  access_token: string;
  token_type: SessionPayload["token_type"];
  expires_in: number;
  user: {
    id: number;
    email: string;
    display_name: string;
    roles: string[];
  };
  permissions: string[];
  sections: SessionPayload["sections"];
};

function createSession(overrides: Partial<MockSession> = {}): MockSession {
  return {
    access_token: "session-token",
    token_type: "bearer",
    expires_in: 3600,
    user: {
      id: 7,
      email: "operator@citymot.io",
      display_name: "River Operator",
      roles: ["operator"],
    },
    permissions: ["overview:view", "devices:view", "devices:manage"],
    sections: ["overview", "devices"] as SessionPayload["sections"],
    ...overrides,
  };
}

function jsonResponse(body: unknown, init: ResponseInit = {}) {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: {
      "Content-Type": "application/json",
    },
    ...init,
  });
}

function mockFetch(
  handler: (input: RequestInfo | URL, init?: RequestInit) => Response | Promise<Response>,
) {
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    if (input.toString() === "/citymot-runtime.json") {
      return jsonResponse(DEFAULT_RUNTIME_CONFIG);
    }

    return handler(input, init);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function renderApp(
  initialEntries: string[],
  options: { initialSession?: SessionPayload | null } = {},
) {
  render(
    <MemoryRouter
      future={{ v7_relativeSplatPath: true, v7_startTransition: true }}
      initialEntries={initialEntries}
    >
      <App initialSession={options.initialSession} />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  window.localStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
  resetApiRuntimeConfigForTests();
});

describe("frontend auth shell", () => {
  test("redirects unauthenticated shell routes to the login page", async () => {
    renderApp(["/system"], { initialSession: null });

    expect(
      await screen.findByRole("heading", { level: 1, name: /sign in/i }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText(/email/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/password/i)).toBeInTheDocument();
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
  });

  test("shows only monitoring operator sections in the shell navigation", async () => {
    const session = createSession({
      permissions: ["overview:view", "realtime:view", "history:view"],
      sections: ["overview", "realtime", "history"],
      user: {
        id: 2,
        email: "operator@citymot.io",
        display_name: "Monitoring Operator",
        roles: ["monitoring_operator"],
      },
    });

    const fetchMock = mockFetch((input) => {
      const url = input.toString();

      if (url.includes("/auth/me")) {
        return jsonResponse(session);
      }

      if (url.includes("/devices/cameras")) {
        return jsonResponse([
          {
            id: 44,
            slug: "north-gate",
            name: "North Gate",
            edge_node_id: null,
            source_type: "simulated_edge",
            source_uri: "sim://north-gate",
            status: "running",
            last_error: null,
            config: null,
            created_at: "2026-03-29T08:00:00Z",
          },
        ]);
      }

      if (url.includes("/results/statuses")) {
        return jsonResponse([
          {
            camera_id: 44,
            result_version_id: 1,
            result_version_slug: "realtime",
            dataset_slug: "city-demo-16",
            replay_state: "running",
            publisher_active: true,
            latest_stream_session_id: 9,
            latest_batch_sequence: 2,
            last_successful_ingest_at: "2026-03-29T09:22:00Z",
            latest_frame_timestamp: "2026-03-29T09:22:03Z",
            duplicate_delivery_count_total: 2,
            alignment_warning_count_total: 1,
            latest_error: null,
          },
        ]);
      }

      if (url.includes("/results/cameras/44/coverage")) {
        expect(url).toContain("start=");
        expect(url).toContain("end=");
        expect(url).toContain("result_version_id=1");
        return jsonResponse({
          camera_id: 44,
          result_version_id: 1,
          result_version_slug: "realtime",
          dataset_slug: "city-demo-16",
          window_start: "2026-03-29T09:17:03Z",
          window_end: "2026-03-29T09:22:03Z",
          first_frame_timestamp: "2026-03-29T09:21:58Z",
          last_frame_timestamp: "2026-03-29T09:22:03Z",
          frame_count: 6,
          aligned_frame_count: 5,
          unaligned_frame_count: 1,
        });
      }

      if (url.includes("/results/cameras/44/overlay")) {
        expect(url).toContain("start=");
        expect(url).toContain("end=");
        expect(url).toContain("result_version_id=1");
        return jsonResponse({
          camera_id: 44,
          result_version_id: 1,
          result_version_slug: "realtime",
          dataset_slug: "city-demo-16",
          alignment_warning_count_total: 0,
          frames: [
            {
              id: 701,
              absolute_timestamp: "2026-03-29T09:22:03Z",
              alignment_status: "aligned",
              detections: [],
              tracks: [
                {
                  track_id: 701,
                  bbox: [8, 16, 120, 250],
                  score: 0.91,
                  class_id: 0,
                },
              ],
            },
          ],
        });
      }

      throw new Error(`Unhandled request: ${url}`);
    });

    renderApp(["/realtime"], { initialSession: session });

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Realtime Monitoring",
      }),
    ).toBeInTheDocument();
    expect(
      await screen.findByRole("heading", {
        level: 2,
        name: /structured result ingest verification/i,
      }),
    ).toBeInTheDocument();
    expect(await screen.findByText("Track 701")).toBeInTheDocument();

    const navigation = screen.getByRole("navigation");

    expect(within(navigation).getByText("Overview")).toBeInTheDocument();
    expect(within(navigation).getByText("Realtime Monitoring")).toBeInTheDocument();
    expect(within(navigation).getByText("Historical Analysis")).toBeInTheDocument();
    expect(within(navigation).queryByText("Algorithm Lab")).not.toBeInTheDocument();
    expect(
      within(navigation).queryByText("Device & Rule Management"),
    ).not.toBeInTheDocument();
    expect(within(navigation).queryByText("System Management")).not.toBeInTheDocument();
    expect(screen.getByText("monitoring_operator")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(6);
  });

  test("shows only analyst sections in the shell navigation", async () => {
    const session = createSession({
      permissions: [
        "overview:view",
        "history:view",
        "algorithm_lab:view",
        "analysis_jobs:manage",
      ],
      sections: ["overview", "history", "algorithm-lab"],
      user: {
        id: 3,
        email: "analyst@citymot.io",
        display_name: "Research Analyst",
        roles: ["analyst"],
      },
    });

    const fetchMock = mockFetch(() => jsonResponse(session));

    renderApp(["/algorithm-lab"], { initialSession: session });

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Algorithm Lab",
      }),
    ).toBeInTheDocument();

    const navigation = screen.getByRole("navigation");

    expect(within(navigation).getByText("Overview")).toBeInTheDocument();
    expect(within(navigation).getByText("Historical Analysis")).toBeInTheDocument();
    expect(within(navigation).getByText("Algorithm Lab")).toBeInTheDocument();
    expect(within(navigation).queryByText("Realtime Monitoring")).not.toBeInTheDocument();
    expect(
      within(navigation).queryByText("Device & Rule Management"),
    ).not.toBeInTheDocument();
    expect(within(navigation).queryByText("System Management")).not.toBeInTheDocument();
    expect(screen.getByText("analyst")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  test("restores an authenticated session and filters navigation to allowed sections", async () => {
    const session = createSession();

    const fetchMock = mockFetch((input, init) => {
      const url = input.toString();

      if (url.includes("/auth/me")) {
        expect(init?.headers).toMatchObject({
          Authorization: `Bearer ${session.access_token}`,
        });
        return jsonResponse(session);
      }

      if (url.includes("/devices/edge-nodes")) {
        return jsonResponse([]);
      }

      if (url.includes("/devices/cameras")) {
        return jsonResponse([]);
      }

      if (url.includes("/devices/stream-sessions")) {
        return jsonResponse([]);
      }

      throw new Error(`Unhandled request: ${url}`);
    });

    renderApp(["/devices"], { initialSession: session });

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Device Management",
      }),
    ).toBeInTheDocument();
    expect(screen.getByText("Phase 3 device operations")).toBeInTheDocument();
    expect(
      screen.queryByText(/intentionally a placeholder in Phase 1/i),
    ).not.toBeInTheDocument();

    const navigation = screen.getByRole("navigation");

    expect(within(navigation).getByText("Overview")).toBeInTheDocument();
    expect(within(navigation).getByText("Device Management")).toBeInTheDocument();
    expect(
      within(navigation).queryByText("Realtime Monitoring"),
    ).not.toBeInTheDocument();
    expect(
      within(navigation).queryByText("Historical Analysis"),
    ).not.toBeInTheDocument();
    expect(
      within(navigation).queryByText("Algorithm Lab"),
    ).not.toBeInTheDocument();
    expect(
      within(navigation).queryByText("System Management"),
    ).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(5);
  });

  test("falls back to the first allowed section when an authenticated user opens a blocked route", async () => {
    const session = createSession();

    mockFetch(() => jsonResponse(session));

    renderApp(["/system"], { initialSession: session });

    expect(
      await screen.findByRole("heading", { level: 1, name: "Overview" }),
    ).toBeInTheDocument();
    expect(
      await screen.findByText("/", { selector: "code" }),
    ).toBeInTheDocument();
  });

  test("routes authenticated users without shell sections into the protected no-access state", async () => {
    const session = createSession({
      permissions: [],
      sections: [],
    });

    const fetchMock = mockFetch(() => jsonResponse(session));

    renderApp(["/login"], { initialSession: session });

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "No shell sections assigned",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/does not currently map to any frontend section/i),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { level: 1, name: /sign in/i }),
    ).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  test("preserves the cached session when auth restore fails transiently", async () => {
    const session = createSession();

    window.localStorage.setItem(SESSION_STORAGE_KEY, JSON.stringify(session));

    const fetchMock = mockFetch((input) => {
      const url = input.toString();

      if (url.includes("/auth/me")) {
        return jsonResponse(
          { detail: "Service unavailable" },
          { status: 503, statusText: "Service Unavailable" },
        );
      }

      if (url.includes("/devices/edge-nodes")) {
        return jsonResponse([]);
      }

      if (url.includes("/devices/cameras")) {
        return jsonResponse([]);
      }

      if (url.includes("/devices/stream-sessions")) {
        return jsonResponse([]);
      }

      throw new Error(`Unhandled request: ${url}`);
    });

    renderApp(["/devices"]);

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Device Management",
      }),
    ).toBeInTheDocument();
    expect(screen.getByText("Phase 3 device operations")).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { level: 1, name: /sign in/i }),
    ).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(5);
    expect(JSON.parse(window.localStorage.getItem(SESSION_STORAGE_KEY) ?? "null")).toEqual(
      session,
    );
  });

  test("clears the cached session when auth restore returns an invalid payload", async () => {
    const session = createSession();

    window.localStorage.setItem(SESSION_STORAGE_KEY, JSON.stringify(session));

    const fetchMock = mockFetch(() => jsonResponse({ access_token: "broken" }));

    renderApp(["/devices"]);

    expect(
      await screen.findByRole("heading", { level: 1, name: /sign in/i }),
    ).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(window.localStorage.getItem(SESSION_STORAGE_KEY)).toBeNull();
  });

  test("logs in against the auth API and supports logout", async () => {
    const session = createSession({
      permissions: ["system:view"],
      sections: ["system"],
      user: {
        id: 1,
        email: "admin@citymot.io",
        display_name: "Admin User",
        roles: ["admin"],
      },
    });

    const fetchMock = mockFetch((input, init) => {
      expect(input.toString()).toContain("/auth/login");
      expect(init?.method).toBe("POST");
      return jsonResponse(session);
    });

    renderApp(["/login"]);

    fireEvent.change(screen.getByLabelText(/email/i), {
      target: { value: "admin@citymot.io" },
    });
    fireEvent.change(screen.getByLabelText(/password/i), {
      target: { value: "super-secret-pass" },
    });
    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));

    expect(
      await screen.findByRole("heading", { level: 1, name: "System Management" }),
    ).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(2);

    await waitFor(() => {
      expect(window.localStorage.getItem(SESSION_STORAGE_KEY)).toContain(
        '"sections":["system"]',
      );
    });

    fireEvent.click(screen.getByRole("button", { name: /log out/i }));

    expect(
      await screen.findByRole("heading", { level: 1, name: /sign in/i }),
    ).toBeInTheDocument();
    expect(window.localStorage.getItem(SESSION_STORAGE_KEY)).toBeNull();
  });
});
