import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";

import {
  createAnalysisJob,
  createHistoryExport,
  fetchHistoryExportAsset,
  getAnalysisJob,
  getHistoryExport,
  getHistoryWorkspace,
  searchHistoryTracks,
} from "./historyApi";
import type {
  HistoryAnalysisJob,
  HistoryAnalysisJobSummary,
  HistoryExportAssetPayload,
  HistoryExportJob,
  HistoryExportKind,
  HistoryReplayMode,
  HistoryTrackCoverageState,
  HistoryTrackSearchItem,
  HistoryTrackSummaryState,
  HistoryWorkspaceSnapshot,
} from "./types";

export type HistoryWorkspaceRequest = {
  anchorAt?: string;
  cameraIds: number[];
  primaryCameraId?: number | null;
  resultVersionId?: number | null;
};

type HistoryExportState = {
  isBusy: boolean;
  message: string | null;
  tone: "neutral" | "success" | "error";
};

type HistoryExportStateMap = Record<HistoryExportKind, HistoryExportState>;

const HISTORY_EXPORT_POLL_INTERVAL_MS = 1_000;
const HISTORY_ANALYSIS_JOB_POLL_INTERVAL_MS = 1_000;

function parsePositiveInt(value: string | null) {
  if (value === null) {
    return null;
  }

  const parsed = Number.parseInt(value, 10);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : null;
}

function parsePositiveIntList(values: string[]) {
  return Array.from(
    new Set(
      values
        .map((value) => parsePositiveInt(value))
        .filter((value): value is number => value !== null),
    ),
  );
}

function formatErrorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Failed to load history workspace.";
}

function formatExportErrorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Failed to export history evidence.";
}

function formatAnalysisJobErrorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Failed to start offline re-analysis.";
}

function formatTrackSearchErrorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Failed to search historical tracks.";
}

function getReplayMode(cameraIds: number[]): HistoryReplayMode {
  return cameraIds.length > 1 ? "synchronized" : "single";
}

function createEmptyExportState(): HistoryExportStateMap {
  return {
    clip: {
      isBusy: false,
      message: null,
      tone: "neutral",
    },
    snapshot: {
      isBusy: false,
      message: null,
      tone: "neutral",
    },
  };
}

function isHistoryExportPending(status: HistoryExportJob["status"]) {
  return status === "pending" || status === "processing";
}

function getExportProgressMessage(
  kind: HistoryExportKind,
  status: HistoryExportJob["status"],
) {
  if (status === "processing") {
    return kind === "snapshot"
      ? "Rendering snapshot export..."
      : "Rendering clip export...";
  }

  return kind === "snapshot"
    ? "Preparing snapshot export..."
    : "Preparing clip export...";
}

function delayExportPoll(milliseconds: number) {
  return new Promise<void>((resolve) => {
    window.setTimeout(resolve, milliseconds);
  });
}

function getWorkspaceIdentity(workspace: HistoryWorkspaceSnapshot | null) {
  if (workspace === null) {
    return null;
  }

  return [
    workspace.selection.anchor_at,
    workspace.selection.primary_camera_id,
    workspace.selection.result_version_id ?? "live",
    workspace.selection.camera_ids.join(","),
  ].join("|");
}

function buildWorkspaceSearchParams(
  searchParams: URLSearchParams,
  request: HistoryWorkspaceRequest,
) {
  const nextSearchParams = new URLSearchParams(searchParams);
  const nextPrimaryCameraId =
    request.primaryCameraId ?? request.cameraIds.at(0) ?? null;

  if (nextPrimaryCameraId === null) {
    nextSearchParams.delete("camera_id");
  } else {
    nextSearchParams.set("camera_id", String(nextPrimaryCameraId));
  }

  nextSearchParams.delete("camera_ids");
  for (const cameraId of request.cameraIds) {
    nextSearchParams.append("camera_ids", String(cameraId));
  }

  if (request.anchorAt === undefined) {
    nextSearchParams.delete("anchor_at");
  } else {
    nextSearchParams.set("anchor_at", request.anchorAt);
  }

  if (
    request.resultVersionId === undefined ||
    request.resultVersionId === null
  ) {
    nextSearchParams.delete("result_version_id");
  } else {
    nextSearchParams.set("result_version_id", String(request.resultVersionId));
  }

  return nextSearchParams;
}

function triggerHistoryExportDownload(
  assetPayload: HistoryExportAssetPayload,
  fileName: string,
) {
  const objectUrl = URL.createObjectURL(assetPayload.blob);
  const link = document.createElement("a");

  link.download = fileName;
  link.href = objectUrl;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(objectUrl);
}

function isHistoryAnalysisJobPending(status: HistoryAnalysisJob["status"]) {
  return status === "queued" || status === "processing";
}

function getAnalysisJobProgressMessage(status: HistoryAnalysisJob["status"]) {
  return status === "processing"
    ? "Running offline re-analysis..."
    : "Queueing offline re-analysis...";
}

function buildAnalysisJobSummary(job: HistoryAnalysisJob): HistoryAnalysisJobSummary {
  return {
    created_at: job.created_at,
    failure_reason: job.failure_reason,
    failure_stage: job.failure_stage,
    id: job.id,
    primary_camera_id: job.primary_camera_id,
    progress_percent: job.progress_percent,
    status: job.status,
    target_result_version_id: job.target_result_version.id,
    target_result_version_slug: job.target_result_version.slug,
    updated_at: job.finished_at ?? job.started_at ?? job.created_at,
  };
}

function mergeRecentAnalysisJobs(
  currentJobs: HistoryAnalysisJobSummary[],
  nextJobs: HistoryAnalysisJobSummary[],
) {
  const jobsById = new Map<number, HistoryAnalysisJobSummary>();

  for (const job of [...currentJobs, ...nextJobs]) {
    jobsById.set(job.id, job);
  }

  return Array.from(jobsById.values()).sort((left, right) => {
    if (left.updated_at === right.updated_at) {
      return right.id - left.id;
    }

    return right.updated_at.localeCompare(left.updated_at);
  });
}

function parseNonNegativeNumber(value: string) {
  const parsed = Number.parseFloat(value);

  return Number.isFinite(parsed) && parsed >= 0 ? parsed : 0;
}

export function useHistoryWorkspace(accessToken: string) {
  const [searchParams, setSearchParams] = useSearchParams();
  const searchParamsKey = searchParams.toString();
  const requestedCameraId = parsePositiveInt(searchParams.get("camera_id"));
  const requestedCameraIdsFromSearch = parsePositiveIntList(
    searchParams.getAll("camera_ids"),
  );
  const requestedAnchorAt = searchParams.get("anchor_at") ?? undefined;
  const requestedResultVersionId = parsePositiveInt(
    searchParams.get("result_version_id"),
  );
  const requestedCameraIds =
    requestedCameraIdsFromSearch.length > 0
      ? requestedCameraId !== null &&
        !requestedCameraIdsFromSearch.includes(requestedCameraId)
        ? [requestedCameraId, ...requestedCameraIdsFromSearch]
        : requestedCameraIdsFromSearch
      : requestedCameraId === null
        ? []
        : [requestedCameraId];
  const requestedCameraIdsKey = requestedCameraIds.join(",");
  const requestedPrimaryCameraId =
    requestedCameraId ?? requestedCameraIds.at(0) ?? null;

  const [workspace, setWorkspace] = useState<HistoryWorkspaceSnapshot | null>(null);
  const [analysisJobMessage, setAnalysisJobMessage] = useState<string | null>(null);
  const [analysisJobs, setAnalysisJobs] = useState<HistoryAnalysisJobSummary[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [exportStates, setExportStates] = useState<HistoryExportStateMap>(
    createEmptyExportState,
  );
  const [hasTrackSearchRun, setHasTrackSearchRun] = useState(false);
  const [isAnalysisJobBusy, setIsAnalysisJobBusy] = useState(false);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [isTrackSearchBusy, setIsTrackSearchBusy] = useState(false);
  const [replayMode, setReplayMode] = useState<HistoryReplayMode>("single");
  const [trackSearchCoverageState, setTrackSearchCoverageState] =
    useState<HistoryTrackCoverageState | null>(null);
  const [trackSearchError, setTrackSearchError] = useState<string | null>(null);
  const [trackSearchMinDurationSeconds, setTrackSearchMinDurationSeconds] =
    useState("0");
  const [trackSearchResults, setTrackSearchResults] = useState<HistoryTrackSearchItem[]>(
    [],
  );
  const [trackSearchTotal, setTrackSearchTotal] = useState(0);
  const [trackSearchSummaryState, setTrackSearchSummaryState] = useState<
    HistoryTrackSummaryState | ""
  >("");
  const analysisJobSequenceRef = useRef(0);
  const preserveWorkspaceSearchParamsRef = useRef<string | null>(null);
  const requestSequenceRef = useRef(0);
  const trackSearchSequenceRef = useRef(0);
  const skippedWorkspaceSearchParamsRef = useRef<string | null>(null);
  const exportSequenceRef = useRef<Record<HistoryExportKind, number>>({
    clip: 0,
    snapshot: 0,
  });
  const workspaceIdentity = getWorkspaceIdentity(workspace);

  const updateExportState = useCallback(
    (kind: HistoryExportKind, nextState: Partial<HistoryExportState>) => {
      setExportStates((currentState) => ({
        ...currentState,
        [kind]: {
          ...currentState[kind],
          ...nextState,
        },
      }));
    },
    [],
  );

  const isCurrentExportRequest = useCallback(
    (kind: HistoryExportKind, requestId: number) =>
      exportSequenceRef.current[kind] === requestId,
    [],
  );

  const invalidateExportRequests = useCallback(() => {
    exportSequenceRef.current = {
      clip: exportSequenceRef.current.clip + 1,
      snapshot: exportSequenceRef.current.snapshot + 1,
    };
  }, []);

  const invalidateAnalysisJobRequests = useCallback(() => {
    analysisJobSequenceRef.current += 1;
    setAnalysisJobMessage(null);
    setIsAnalysisJobBusy(false);
  }, []);

  const invalidateTrackSearchRequests = useCallback(() => {
    trackSearchSequenceRef.current += 1;
    setIsTrackSearchBusy(false);
  }, []);

  const loadWorkspace = useCallback(
    async (
      request: HistoryWorkspaceRequest,
      options?: { clearWorkspace?: boolean },
    ) => {
      const clearWorkspace = options?.clearWorkspace ?? false;
      const requestId = requestSequenceRef.current + 1;

      requestSequenceRef.current = requestId;
      invalidateExportRequests();
      invalidateAnalysisJobRequests();
      invalidateTrackSearchRequests();
      setExportStates(createEmptyExportState());
      setError(null);
      setIsRefreshing(true);
      if (clearWorkspace) {
        setWorkspace(null);
      }

      try {
        const nextWorkspace = await getHistoryWorkspace(accessToken, {
          anchorAt: request.anchorAt,
          cameraIds: request.cameraIds,
          primaryCameraId: request.primaryCameraId,
          resultVersionId: request.resultVersionId,
        });

        if (requestSequenceRef.current !== requestId) {
          return;
        }

        setWorkspace(nextWorkspace);
        setReplayMode(getReplayMode(nextWorkspace.selection.camera_ids));
      } catch (requestError: unknown) {
        if (requestSequenceRef.current !== requestId) {
          return;
        }

        setError(formatErrorMessage(requestError));
      } finally {
        if (requestSequenceRef.current === requestId) {
          setIsRefreshing(false);
        }
      }
    },
    [
      accessToken,
      invalidateAnalysisJobRequests,
      invalidateExportRequests,
      invalidateTrackSearchRequests,
    ],
  );

  const updateWorkspaceSearchParams = useCallback(
    (
      request: HistoryWorkspaceRequest,
      options?: { replace?: boolean },
    ) => {
      const nextSearchParams = buildWorkspaceSearchParams(searchParams, request);
      const nextSearchParamsKey = nextSearchParams.toString();

      if (nextSearchParamsKey === searchParamsKey) {
        return;
      }

      preserveWorkspaceSearchParamsRef.current = nextSearchParamsKey;
      setSearchParams(nextSearchParams, { replace: options?.replace });
    },
    [searchParams, searchParamsKey, setSearchParams],
  );

  useEffect(() => {
    if (skippedWorkspaceSearchParamsRef.current === searchParamsKey) {
      skippedWorkspaceSearchParamsRef.current = null;
      return;
    }

    const shouldPreserveWorkspace =
      preserveWorkspaceSearchParamsRef.current === searchParamsKey;
    if (shouldPreserveWorkspace) {
      preserveWorkspaceSearchParamsRef.current = null;
    }

    void loadWorkspace(
      {
        anchorAt: requestedAnchorAt,
        cameraIds: requestedCameraIds,
        primaryCameraId: requestedPrimaryCameraId,
        resultVersionId: requestedResultVersionId,
      },
      { clearWorkspace: !shouldPreserveWorkspace },
    );
  }, [
    loadWorkspace,
    requestedAnchorAt,
    requestedCameraIdsKey,
    requestedPrimaryCameraId,
    requestedResultVersionId,
    searchParamsKey,
  ]);

  useEffect(() => {
    if (workspace === null) {
      return;
    }

    const nextSearchParams = buildWorkspaceSearchParams(searchParams, {
      anchorAt: workspace.selection.anchor_at,
      cameraIds: workspace.selection.camera_ids,
      primaryCameraId: workspace.selection.primary_camera_id,
      resultVersionId: workspace.selection.result_version_id,
    });
    const nextSearchParamsKey = nextSearchParams.toString();

    if (nextSearchParamsKey === searchParamsKey) {
      return;
    }

    skippedWorkspaceSearchParamsRef.current = nextSearchParamsKey;
    setSearchParams(nextSearchParams, { replace: true });
  }, [searchParams, searchParamsKey, setSearchParams, workspace]);

  useEffect(() => {
    setExportStates(createEmptyExportState());
    setAnalysisJobMessage(null);
    setTrackSearchCoverageState(null);
    setTrackSearchError(null);
    setTrackSearchResults([]);
    setTrackSearchTotal(0);
    setTrackSearchSummaryState("");
    setTrackSearchMinDurationSeconds("0");
    setHasTrackSearchRun(false);
  }, [workspaceIdentity]);

  useEffect(() => {
    if (workspace !== null) {
      setAnalysisJobs(workspace.recent_analysis_jobs);
    }
  }, [workspace]);

  const waitForHistoryExport = useCallback(
    async (
      kind: HistoryExportKind,
      initialJob: HistoryExportJob,
      requestId: number,
    ) => {
      let currentJob = initialJob;

      while (isHistoryExportPending(currentJob.status)) {
        updateExportState(kind, {
          isBusy: true,
          message: getExportProgressMessage(kind, currentJob.status),
          tone: "neutral",
        });

        currentJob = await getHistoryExport(accessToken, currentJob.id);

        if (!isCurrentExportRequest(kind, requestId)) {
          return null;
        }

        if (!isHistoryExportPending(currentJob.status)) {
          return currentJob;
        }

        await delayExportPoll(HISTORY_EXPORT_POLL_INTERVAL_MS);

        if (!isCurrentExportRequest(kind, requestId)) {
          return null;
        }
      }

      return currentJob;
    },
    [accessToken, isCurrentExportRequest, updateExportState],
  );

  const waitForAnalysisJob = useCallback(
    async (initialJob: HistoryAnalysisJob, requestId: number) => {
      let currentJob = initialJob;

      while (isHistoryAnalysisJobPending(currentJob.status)) {
        setAnalysisJobMessage(getAnalysisJobProgressMessage(currentJob.status));

        currentJob = await getAnalysisJob(accessToken, currentJob.id);

        if (analysisJobSequenceRef.current !== requestId) {
          return null;
        }

        if (!isHistoryAnalysisJobPending(currentJob.status)) {
          return currentJob;
        }

        await delayExportPoll(HISTORY_ANALYSIS_JOB_POLL_INTERVAL_MS);

        if (analysisJobSequenceRef.current !== requestId) {
          return null;
        }
      }

      return currentJob;
    },
    [accessToken],
  );

  const handleResultVersionChange = useCallback(
    (resultVersionId: number) => {
      if (
        workspace === null ||
        resultVersionId === (workspace.selected_result_version?.id ?? null)
      ) {
        return;
      }

      setTrackSearchCoverageState(null);
      setTrackSearchError(null);
      setTrackSearchResults([]);
      setTrackSearchTotal(0);
      setHasTrackSearchRun(false);
      updateWorkspaceSearchParams({
        anchorAt: workspace.selection.anchor_at,
        cameraIds: workspace.selection.camera_ids,
        primaryCameraId: workspace.selection.primary_camera_id,
        resultVersionId,
      });
    },
    [updateWorkspaceSearchParams, workspace],
  );

  const handleAnchorChange = useCallback(
    (anchorAt: string) => {
      if (workspace === null || anchorAt === workspace.selection.anchor_at) {
        return;
      }

      updateWorkspaceSearchParams({
        anchorAt,
        cameraIds: workspace.selection.camera_ids,
        primaryCameraId: workspace.selection.primary_camera_id,
        resultVersionId: workspace.selection.result_version_id,
      });
    },
    [updateWorkspaceSearchParams, workspace],
  );

  const handleRunOfflineReanalysis = useCallback(async (trackerType?: string) => {
    if (workspace === null || !workspace.analysis_job_capabilities.create) {
      return;
    }

    const requestId = analysisJobSequenceRef.current + 1;

    analysisJobSequenceRef.current = requestId;
    setAnalysisJobMessage("正在排队分析任务...");
    setIsAnalysisJobBusy(true);

    try {
      const createdJob = await createAnalysisJob(accessToken, {
        anchor_at: workspace.selection.anchor_at,
        base_result_version_id:
          workspace.selected_result_version?.id ??
          workspace.selection.result_version_id ??
          null,
        camera_ids: workspace.selection.camera_ids,
        primary_camera_id: workspace.selection.primary_camera_id,
        window_end: workspace.selection.window_end,
        window_start: workspace.selection.window_start,
        requested_note: trackerType ? `tracker:${trackerType}` : null,
      });

      if (analysisJobSequenceRef.current !== requestId) {
        return;
      }

      setAnalysisJobs((currentJobs) =>
        mergeRecentAnalysisJobs(currentJobs, [buildAnalysisJobSummary(createdJob)]),
      );

      const settledJob = await waitForAnalysisJob(createdJob, requestId);

      if (settledJob === null || analysisJobSequenceRef.current !== requestId) {
        return;
      }

      setAnalysisJobs((currentJobs) =>
        mergeRecentAnalysisJobs(currentJobs, [buildAnalysisJobSummary(settledJob)]),
      );

      if (settledJob.status === "failed") {
        setAnalysisJobMessage(
          settledJob.failure_stage !== null && settledJob.failure_stage !== undefined
            ? `${settledJob.failure_stage}: ${settledJob.failure_reason ?? "Offline re-analysis failed."}`
            : (settledJob.failure_reason ?? "Offline re-analysis failed."),
        );
        return;
      }

      setAnalysisJobMessage(
        `${settledJob.target_result_version.slug} ${settledJob.status}`,
      );
      void loadWorkspace({
        anchorAt: workspace.selection.anchor_at,
        cameraIds: workspace.selection.camera_ids,
        primaryCameraId: workspace.selection.primary_camera_id,
        resultVersionId: workspace.selection.result_version_id,
      });
    } catch (analysisJobError: unknown) {
      if (analysisJobSequenceRef.current !== requestId) {
        return;
      }

      setAnalysisJobMessage(formatAnalysisJobErrorMessage(analysisJobError));
    } finally {
      if (analysisJobSequenceRef.current === requestId) {
        setIsAnalysisJobBusy(false);
      }
    }
  }, [accessToken, loadWorkspace, waitForAnalysisJob, workspace]);

  const handlePromote = useCallback(
    (cameraId: number) => {
      if (workspace === null) {
        return;
      }

      updateWorkspaceSearchParams({
        anchorAt: workspace.selection.anchor_at,
        cameraIds: workspace.selection.camera_ids,
        primaryCameraId: cameraId,
        resultVersionId: workspace.selection.result_version_id,
      });
    },
    [updateWorkspaceSearchParams, workspace],
  );

  const handleExport = useCallback(
    async (kind: HistoryExportKind) => {
      if (workspace === null) {
        return;
      }

      const requestId = exportSequenceRef.current[kind] + 1;
      exportSequenceRef.current[kind] = requestId;

      updateExportState(kind, {
        isBusy: true,
        message: getExportProgressMessage(kind, "pending"),
        tone: "neutral",
      });

      try {
        const createdJob = await createHistoryExport(accessToken, {
          anchor_at: workspace.selection.anchor_at,
          camera_ids: workspace.selection.camera_ids,
          export_kind: kind,
          include_overlays: true,
          primary_camera_id: workspace.selection.primary_camera_id,
          result_version_id: workspace.selection.result_version_id,
          window_end: workspace.selection.window_end,
          window_start: workspace.selection.window_start,
        });

        if (!isCurrentExportRequest(kind, requestId)) {
          return;
        }

        const settledJob = await waitForHistoryExport(kind, createdJob, requestId);

        if (settledJob === null || !isCurrentExportRequest(kind, requestId)) {
          return;
        }

        if (settledJob.status === "failed") {
          updateExportState(kind, {
            isBusy: false,
            message:
              settledJob.failure_reason ?? "History export could not be completed.",
            tone: "error",
          });
          return;
        }

        if (settledJob.status !== "ready" || settledJob.asset === null) {
          updateExportState(kind, {
            isBusy: false,
            message: "History export finished without a downloadable asset.",
            tone: "error",
          });
          return;
        }

        updateExportState(kind, {
          isBusy: true,
          message: `Downloading ${settledJob.asset.file_name}...`,
          tone: "neutral",
        });

        const assetPayload = await fetchHistoryExportAsset(
          accessToken,
          settledJob.id,
          settledJob.asset,
        );

        if (!isCurrentExportRequest(kind, requestId)) {
          return;
        }

        triggerHistoryExportDownload(assetPayload, settledJob.asset.file_name);

        updateExportState(kind, {
          isBusy: false,
          message: `${settledJob.asset.file_name} ready`,
          tone: "success",
        });
      } catch (exportError: unknown) {
        if (!isCurrentExportRequest(kind, requestId)) {
          return;
        }

        updateExportState(kind, {
          isBusy: false,
          message: formatExportErrorMessage(exportError),
          tone: "error",
        });
      }
    },
    [
      accessToken,
      isCurrentExportRequest,
      updateExportState,
      waitForHistoryExport,
      workspace,
    ],
  );

  const handleTrackSearch = useCallback(async () => {
    if (workspace === null || workspace.selected_result_version === null) {
      return;
    }

    const requestId = trackSearchSequenceRef.current + 1;

    trackSearchSequenceRef.current = requestId;
    setIsTrackSearchBusy(true);
    setTrackSearchCoverageState(null);
    setTrackSearchError(null);
    setTrackSearchResults([]);
    setTrackSearchTotal(0);
    setHasTrackSearchRun(false);

    try {
      const response = await searchHistoryTracks(accessToken, {
        cameraIds: workspace.selection.camera_ids,
        limit: 20,
        minDurationSeconds: parseNonNegativeNumber(trackSearchMinDurationSeconds),
        offset: 0,
        resultVersionId: workspace.selected_result_version.id,
        summaryState:
          trackSearchSummaryState === "" ? null : trackSearchSummaryState,
        windowEnd: workspace.selection.window_end,
        windowStart: workspace.selection.window_start,
      });

      if (trackSearchSequenceRef.current !== requestId) {
        return;
      }

      setTrackSearchResults(response.items);
      setTrackSearchTotal(response.total);
      setTrackSearchCoverageState(response.coverage_state);
      setHasTrackSearchRun(true);
    } catch (trackSearchRequestError: unknown) {
      if (trackSearchSequenceRef.current !== requestId) {
        return;
      }

      setTrackSearchCoverageState(null);
      setTrackSearchResults([]);
      setTrackSearchTotal(0);
      setHasTrackSearchRun(false);
      setTrackSearchError(formatTrackSearchErrorMessage(trackSearchRequestError));
    } finally {
      if (trackSearchSequenceRef.current === requestId) {
        setIsTrackSearchBusy(false);
      }
    }
  }, [
    accessToken,
    trackSearchMinDurationSeconds,
    trackSearchSummaryState,
    workspace,
  ]);

  const handleReplayModeChange = useCallback(
    (mode: HistoryReplayMode) => {
      if (workspace === null || mode === replayMode) {
        return;
      }

      setReplayMode(mode);

      if (mode === "single") {
        updateWorkspaceSearchParams({
          anchorAt: workspace.selection.anchor_at,
          cameraIds: [workspace.selection.primary_camera_id],
          primaryCameraId: workspace.selection.primary_camera_id,
          resultVersionId: workspace.selection.result_version_id,
        });
      }
    },
    [replayMode, updateWorkspaceSearchParams, workspace],
  );

  const handleReplayCameraChange = useCallback(
    (cameraId: number) => {
      if (workspace === null) {
        return;
      }

      const nextCameraIds =
        replayMode === "single"
          ? [cameraId]
          : workspace.selection.camera_ids.includes(cameraId)
            ? workspace.selection.camera_ids
            : [...workspace.selection.camera_ids, cameraId];

      updateWorkspaceSearchParams({
        anchorAt: workspace.selection.anchor_at,
        cameraIds: nextCameraIds,
        primaryCameraId: cameraId,
        resultVersionId: workspace.selection.result_version_id,
      });
    },
    [replayMode, updateWorkspaceSearchParams, workspace],
  );

  const handleSynchronizedCameraToggle = useCallback(
    (cameraId: number, included: boolean) => {
      if (workspace === null) {
        return;
      }

      const currentIds = new Set(workspace.selection.camera_ids);

      if (included) {
        currentIds.add(cameraId);
      } else {
        currentIds.delete(cameraId);
      }

      currentIds.add(workspace.selection.primary_camera_id);

      const nextCameraIds = Array.from(currentIds).sort(
        (left, right) => left - right,
      );

      if (
        nextCameraIds.length === workspace.selection.camera_ids.length &&
        nextCameraIds.every(
          (cameraIdAtIndex, index) =>
            cameraIdAtIndex === workspace.selection.camera_ids[index],
        )
      ) {
        return;
      }

      updateWorkspaceSearchParams({
        anchorAt: workspace.selection.anchor_at,
        cameraIds: nextCameraIds,
        primaryCameraId: workspace.selection.primary_camera_id,
        resultVersionId: workspace.selection.result_version_id,
      });
    },
    [updateWorkspaceSearchParams, workspace],
  );

  return {
    analysisJobMessage,
    analysisJobs,
    error,
    exportStates,
    handleAnchorChange,
    handleExport,
    handlePromote,
    handleReplayCameraChange,
    handleReplayModeChange,
    handleResultVersionChange,
    handleRunOfflineReanalysis,
    handleSynchronizedCameraToggle,
    handleTrackSearch,
    hasTrackSearchRun,
    isAnalysisJobBusy,
    isRefreshing,
    isTrackSearchBusy,
    replayMode,
    setTrackSearchMinDurationSeconds,
    setTrackSearchSummaryState,
    trackSearchCoverageState,
    trackSearchError,
    trackSearchMinDurationSeconds,
    trackSearchResults,
    trackSearchSummaryState,
    trackSearchTotal,
    workspace,
  };
}
