// TODO: rewrite for redesigned UI
import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";

import { resetApiRuntimeConfigForTests } from "../lib/api";
import { HistoryAnalysisJobDetailPage } from "./HistoryAnalysisJobDetailPage";

const runtimeConfig = {
  app_name: "City MOT Platform",
  api_prefix: "/api/v1",
  api_base_url: "http://localhost:8000/api/v1",
};

const DEFAULT_ANCHOR = "2026-03-30T08:00:12Z";
const SHIFTED_ANCHOR = "2026-03-30T08:00:18Z";
const WINDOW_START = "2026-03-30T08:00:00Z";
const WINDOW_END = "2026-03-30T08:00:30Z";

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
  vi.unstubAllGlobals();
  resetApiRuntimeConfigForTests();
});

test.skip("rejects malformed job ids instead of coercing them", async () => {
  const fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);

  render(
    <MemoryRouter
      future={{ v7_relativeSplatPath: true, v7_startTransition: true }}
      initialEntries={["/history/jobs/41abc"]}
    >
      <Routes>
        <Route
          path="/history/jobs/:jobId"
          element={<HistoryAnalysisJobDetailPage accessToken="phase8-token" />}
        />
      </Routes>
    </MemoryRouter>,
  );

  expect(await screen.findByText("Invalid analysis job id.")).toBeInTheDocument();
  expect(fetchMock).not.toHaveBeenCalled();
});

test.skip("loads a secondary analysis-job detail page from the history domain", async () => {
  const fetchMock = vi.fn();
  fetchMock.mockResolvedValueOnce(jsonResponse(runtimeConfig));
  fetchMock.mockResolvedValueOnce(
    jsonResponse({
      id: 41,
      job_type: "offline_reanalysis",
      status: "failed",
      primary_camera_id: 101,
      camera_ids: [101, 205, 309],
      anchor_at: DEFAULT_ANCHOR,
      window_start: WINDOW_START,
      window_end: WINDOW_END,
      progress_percent: 55,
      failure_reason: "Job marked failed after lease recovery.",
      failure_stage: "job_finalize",
      requested_note: "phase8 retry",
      base_result_version_id: 1,
      target_result_version: {
        id: 2,
        slug: "offline-phase8-v1",
        source_type: "offline_reanalysis",
        display_name: "Offline Phase8 V1",
      },
      created_at: DEFAULT_ANCHOR,
      started_at: DEFAULT_ANCHOR,
      finished_at: SHIFTED_ANCHOR,
      runs: [
        {
          id: 5,
          attempt_number: 1,
          worker_id: "phase8-runtime-worker",
          status: "failed",
          heartbeat_at: SHIFTED_ANCHOR,
          failure_reason: "Worker heartbeat expired",
          failure_stage: "worker_lease",
          started_at: DEFAULT_ANCHOR,
          finished_at: SHIFTED_ANCHOR,
        },
      ],
    }),
  );
  vi.stubGlobal("fetch", fetchMock);

  render(
    <MemoryRouter
      future={{ v7_relativeSplatPath: true, v7_startTransition: true }}
      initialEntries={["/history/jobs/41"]}
    >
      <Routes>
        <Route
          path="/history/jobs/:jobId"
          element={<HistoryAnalysisJobDetailPage accessToken="phase8-token" />}
        />
      </Routes>
    </MemoryRouter>,
  );

  expect(
    await screen.findByRole("heading", { name: /Analysis job 41/i }),
  ).toBeInTheDocument();
  expect(screen.getByText("Job marked failed after lease recovery.")).toBeInTheDocument();
  expect(screen.getByText("job_finalize")).toBeInTheDocument();
  expect(screen.getByText("Attempt 1")).toBeInTheDocument();
  expect(screen.getByText("phase8-runtime-worker")).toBeInTheDocument();
  expect(screen.getByText("Worker heartbeat expired")).toBeInTheDocument();
  expect(screen.getByText("worker_lease")).toBeInTheDocument();
  const historyHref =
    screen.getByRole("link", { name: "Open in history" }).getAttribute("href") ?? "";
  const historyParams = new URLSearchParams(historyHref.split("?")[1] ?? "");

  expect(historyParams.get("camera_id")).toBe("101");
  expect(historyParams.get("anchor_at")).toBe(DEFAULT_ANCHOR);
  expect(historyParams.get("result_version_id")).toBe("2");
  expect(historyParams.getAll("camera_ids")).toEqual(["101", "205", "309"]);
});
