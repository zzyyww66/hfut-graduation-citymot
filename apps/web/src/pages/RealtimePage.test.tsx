import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";

import App from "../App";
import type { SessionPayload } from "../auth/types";
import { resetApiRuntimeConfigForTests } from "../lib/api";

const RUNTIME_CONFIG = {
  app_name: "City MOT Platform",
  api_prefix: "/api/v1",
  api_base_url: "http://localhost:8000/api/v1",
};

const session: SessionPayload = {
  access_token: "operator-token",
  token_type: "bearer",
  expires_in: 3600,
  user: {
    id: 2,
    email: "operator@citymot.io",
    display_name: "Monitoring Operator",
    roles: ["monitoring_operator"],
  },
  permissions: ["overview:view", "realtime:view", "history:view"],
  sections: ["overview", "realtime", "history"],
};

function jsonResponse(body: unknown, init: ResponseInit = {}) {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
    ...init,
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
  resetApiRuntimeConfigForTests();
});

test("realtime page shows last ingest time, duplicate counters, and channel error detail", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = input.toString();

      if (url === "/citymot-runtime.json") {
        return jsonResponse(RUNTIME_CONFIG);
      }
      if (url.includes("/auth/me")) {
        return jsonResponse(session);
      }
      if (url.includes("/devices/cameras")) {
        return jsonResponse([
          {
            id: 1,
            slug: "demo-01",
            name: "Demo Camera 01",
            edge_node_id: 1,
            source_type: "simulated_edge",
            source_uri: "videos/demo-01.mp4",
            status: "running",
            last_error: null,
            config: null,
            created_at: "2026-03-30T08:29:00Z",
          },
        ]);
      }
      if (url.includes("/results/statuses")) {
        return jsonResponse([
          {
            camera_id: 1,
            result_version_id: 1,
            result_version_slug: "realtime",
            dataset_slug: "city-demo-16",
            replay_state: "running",
            publisher_active: true,
            latest_stream_session_id: 7,
            latest_batch_sequence: 1,
            last_successful_ingest_at: "2026-03-30T08:30:02Z",
            latest_frame_timestamp: "2026-03-30T08:30:00.080000Z",
            duplicate_delivery_count_total: 3,
            alignment_warning_count_total: 1,
            latest_error: "out of order timestamps: 40 < 80",
          },
        ]);
      }
      if (url.includes("/results/cameras/1/overlay")) {
        const parsed = new URL(url);
        expect(parsed.searchParams.get("start")).toBe("2026-03-30T08:25:00.080Z");
        expect(parsed.searchParams.get("end")).toBe("2026-03-30T08:30:00.080Z");
        expect(parsed.searchParams.get("result_version_id")).toBe("1");
        return jsonResponse({
          camera_id: 1,
          result_version_id: 1,
          result_version_slug: "realtime",
          dataset_slug: "city-demo-16",
          alignment_warning_count_total: 1,
          frames: [
            {
              id: 11,
              absolute_timestamp: "2026-03-30T08:30:00.080000Z",
              alignment_status: "aligned",
              detections: [{ bbox: [12, 20, 32, 40], score: 0.91, class_id: 0 }],
              tracks: [{ track_id: 7, bbox: [12, 20, 32, 40], score: 0.89, class_id: 0 }],
            },
          ],
        });
      }

      throw new Error(`Unhandled request: ${url}`);
    }),
  );

  render(
    <MemoryRouter
      future={{ v7_relativeSplatPath: true, v7_startTransition: true }}
      initialEntries={["/realtime"]}
    >
      <App initialSession={session} />
    </MemoryRouter>,
  );

  expect(await screen.findByText("Structured result ingest verification")).toBeInTheDocument();
  expect(await screen.findByText("Last successful ingest")).toBeInTheDocument();
  expect(await screen.findByText("Duplicate deliveries")).toBeInTheDocument();
  expect(await screen.findByText("3")).toBeInTheDocument();
  expect(await screen.findByText("Alignment warnings")).toBeInTheDocument();
  expect(await screen.findByText("Latest channel error")).toBeInTheDocument();
  expect(await screen.findByText("out of order timestamps: 40 < 80")).toBeInTheDocument();
  expect(await screen.findByText("Track 7")).toBeInTheDocument();
});
