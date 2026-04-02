import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { HistoryDetailSummary } from "../history/HistoryDetailSummary";
import { HistoryExportPanel } from "../history/HistoryExportPanel";
import {
  HistoryPlaybackCard,
  HistoryPlaybackPanel,
} from "../history/HistoryPlaybackPanel";
import { HistorySelectionBar } from "../history/HistorySelectionBar";
import {
  createHistoryExport,
  fetchHistoryExportAsset,
  getHistoryExport,
  getHistoryWorkspace,
} from "../history/historyApi";
import type {
  HistoryExportAssetPayload,
  HistoryExportJob,
  HistoryExportKind,
  HistoryReplayMode,
  HistoryWorkspaceSnapshot,
} from "../history/types";

type HistoryPageProps = {
  accessToken: string;
};

type HistoryWorkspaceRequest = {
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

function parsePositiveInt(value: string | null) {
  if (value === null) {
    return null;
  }

  const parsed = Number.parseInt(value, 10);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : null;
}

function formatErrorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Failed to load history workspace.";
}

function formatExportErrorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Failed to export history evidence.";
}

function getReplayMode(cameraIds: number[]): HistoryReplayMode {
  return cameraIds.length > 1 ? "synchronized" : "single";
}

function getOverlayByCameraId(
  workspace: HistoryWorkspaceSnapshot,
  cameraId: number,
) {
  return workspace.overlays.find((overlay) => overlay.camera_id === cameraId) ?? null;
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

export function HistoryPage({ accessToken }: HistoryPageProps) {
  const [searchParams] = useSearchParams();
  const requestedCameraId = parsePositiveInt(searchParams.get("camera_id"));
  const requestedAnchorAt = searchParams.get("anchor_at") ?? undefined;

  const [workspace, setWorkspace] = useState<HistoryWorkspaceSnapshot | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [exportStates, setExportStates] = useState<HistoryExportStateMap>(
    createEmptyExportState,
  );
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [replayMode, setReplayMode] = useState<HistoryReplayMode>("single");
  const requestSequenceRef = useRef(0);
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

  const loadWorkspace = useCallback(
    async (request: HistoryWorkspaceRequest, options?: { clearWorkspace?: boolean }) => {
      const clearWorkspace = options?.clearWorkspace ?? false;
      const requestId = requestSequenceRef.current + 1;

      requestSequenceRef.current = requestId;
      invalidateExportRequests();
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
    [accessToken, invalidateExportRequests],
  );

  useEffect(() => {
    void loadWorkspace(
      {
        anchorAt: requestedAnchorAt,
        cameraIds: requestedCameraId === null ? [] : [requestedCameraId],
        primaryCameraId: requestedCameraId,
      },
      { clearWorkspace: true },
    );
  }, [loadWorkspace, requestedAnchorAt, requestedCameraId]);

  useEffect(() => {
    setExportStates(createEmptyExportState());
  }, [workspaceIdentity]);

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

  const handleAnchorChange = useCallback(
    (anchorAt: string) => {
      if (workspace === null || anchorAt === workspace.selection.anchor_at) {
        return;
      }

      void loadWorkspace({
        anchorAt,
        cameraIds: workspace.selection.camera_ids,
        primaryCameraId: workspace.selection.primary_camera_id,
        resultVersionId: workspace.selection.result_version_id,
      });
    },
    [loadWorkspace, workspace],
  );

  const handlePromote = useCallback(
    (cameraId: number) => {
      if (workspace === null) {
        return;
      }

      void loadWorkspace({
        anchorAt: workspace.selection.anchor_at,
        cameraIds: workspace.selection.camera_ids,
        primaryCameraId: cameraId,
        resultVersionId: workspace.selection.result_version_id,
      });
    },
    [loadWorkspace, workspace],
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
    [accessToken, isCurrentExportRequest, updateExportState, waitForHistoryExport, workspace],
  );

  const handleReplayModeChange = useCallback(
    (mode: HistoryReplayMode) => {
      if (workspace === null || mode === replayMode) {
        return;
      }

      setReplayMode(mode);

      if (mode === "single") {
        void loadWorkspace({
          anchorAt: workspace.selection.anchor_at,
          cameraIds: [workspace.selection.primary_camera_id],
          primaryCameraId: workspace.selection.primary_camera_id,
          resultVersionId: workspace.selection.result_version_id,
        });
      }
    },
    [loadWorkspace, replayMode, workspace],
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

      void loadWorkspace({
        anchorAt: workspace.selection.anchor_at,
        cameraIds: nextCameraIds,
        primaryCameraId: cameraId,
        resultVersionId: workspace.selection.result_version_id,
      });
    },
    [loadWorkspace, replayMode, workspace],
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

      const nextCameraIds = Array.from(currentIds).sort((left, right) => left - right);

      if (
        nextCameraIds.length === workspace.selection.camera_ids.length &&
        nextCameraIds.every(
          (cameraIdAtIndex, index) =>
            cameraIdAtIndex === workspace.selection.camera_ids[index],
        )
      ) {
        return;
      }

      void loadWorkspace({
        anchorAt: workspace.selection.anchor_at,
        cameraIds: nextCameraIds,
        primaryCameraId: workspace.selection.primary_camera_id,
        resultVersionId: workspace.selection.result_version_id,
      });
    },
    [loadWorkspace, workspace],
  );

  if (error !== null) {
    return (
      <section className="page">
        <h2 className="page__title">Historical Analysis</h2>
        <p>{error}</p>
      </section>
    );
  }

  if (workspace === null) {
    return (
      <section className="page">
        <h2 className="page__title">Historical Analysis</h2>
        <p>Loading replay workspace...</p>
      </section>
    );
  }

  return (
    <section className="page history-page">
      <div className="history-page__lead">
        <div>
          <p className="page__eyebrow">Phase 7 history workspace</p>
          <h2 className="page__title">Historical Analysis</h2>
        </div>
        <p className="history-page__anchor" data-testid="history-anchor">
          {workspace.selection.anchor_at}
        </p>
      </div>

      <HistorySelectionBar
        anchorAt={workspace.selection.anchor_at}
        availableCameras={workspace.available_cameras}
        controlsDisabled={isRefreshing}
        isRefreshing={isRefreshing}
        onAnchorChange={handleAnchorChange}
        onReplayCameraChange={handleReplayCameraChange}
        onReplayModeChange={handleReplayModeChange}
        onSynchronizedCameraToggle={handleSynchronizedCameraToggle}
        primaryCameraId={workspace.selection.primary_camera_id}
        replayMode={replayMode}
        selectedCameraIds={workspace.selection.camera_ids}
        timelines={workspace.timelines}
        windowEnd={workspace.selection.window_end}
        windowStart={workspace.selection.window_start}
      />

      <div className="history-page__workspace">
        <HistoryPlaybackPanel
          anchorAt={workspace.selection.anchor_at}
          overlay={getOverlayByCameraId(workspace, workspace.primary_channel.camera_id)}
          primaryChannel={workspace.primary_channel}
        />

        <aside
          className="history-secondary-detail"
          data-testid="history-secondary-detail-region"
        >
          {replayMode === "synchronized" && workspace.secondary_channels.length > 0 ? (
            <section className="history-secondary-detail__channels">
              <div className="history-secondary-detail__lead">
                <div>
                  <p className="page__eyebrow">Synchronized channels</p>
                  <h2 className="history-secondary-detail__title">Secondary replays</h2>
                </div>
              </div>

              <div className="history-secondary-detail__list">
                {workspace.secondary_channels.map((channel) => (
                  <HistoryPlaybackCard
                    key={channel.camera_id}
                    anchorAt={workspace.selection.anchor_at}
                    channel={channel}
                    mediaLabel={`History video ${channel.display_name}`}
                    onPromote={() => {
                      handlePromote(channel.camera_id);
                    }}
                    overlay={getOverlayByCameraId(workspace, channel.camera_id)}
                    playbackTestId={`history-secondary-playback-${channel.camera_id}`}
                    promoteDisabled={isRefreshing}
                    promoteLabel={`Promote ${channel.display_name} to primary replay`}
                    videoClassName="history-playback__video history-playback__video--secondary"
                  />
                ))}
              </div>
            </section>
          ) : null}

          <HistoryDetailSummary
            detailSummary={workspace.detail_summary}
            exportCapabilities={workspace.export_capabilities}
            serverTime={workspace.server_time}
          />
          <HistoryExportPanel
            controlsDisabled={isRefreshing}
            exportCapabilities={workspace.export_capabilities}
            exportStates={exportStates}
            onExport={handleExport}
            primaryCameraId={workspace.selection.primary_camera_id}
            primaryCameraName={workspace.detail_summary.primary_camera_name}
          />
        </aside>
      </div>
    </section>
  );
}
