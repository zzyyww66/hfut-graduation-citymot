import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { HistoryDetailSummary } from "../history/HistoryDetailSummary";
import {
  HistoryPlaybackCard,
  HistoryPlaybackPanel,
} from "../history/HistoryPlaybackPanel";
import { HistorySelectionBar } from "../history/HistorySelectionBar";
import { getHistoryWorkspace } from "../history/historyApi";
import type {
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

function getReplayMode(cameraIds: number[]): HistoryReplayMode {
  return cameraIds.length > 1 ? "synchronized" : "single";
}

function getOverlayByCameraId(
  workspace: HistoryWorkspaceSnapshot,
  cameraId: number,
) {
  return workspace.overlays.find((overlay) => overlay.camera_id === cameraId) ?? null;
}

export function HistoryPage({ accessToken }: HistoryPageProps) {
  const [searchParams] = useSearchParams();
  const requestedCameraId = parsePositiveInt(searchParams.get("camera_id"));
  const requestedAnchorAt = searchParams.get("anchor_at") ?? undefined;

  const [workspace, setWorkspace] = useState<HistoryWorkspaceSnapshot | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [replayMode, setReplayMode] = useState<HistoryReplayMode>("single");
  const requestSequenceRef = useRef(0);

  const loadWorkspace = useCallback(
    async (request: HistoryWorkspaceRequest, options?: { clearWorkspace?: boolean }) => {
      const clearWorkspace = options?.clearWorkspace ?? false;
      const requestId = requestSequenceRef.current + 1;

      requestSequenceRef.current = requestId;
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
    [accessToken],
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
          : Array.from(
              new Set([
                cameraId,
                ...workspace.selection.camera_ids.filter(
                  (selectedCameraId) => selectedCameraId !== workspace.selection.primary_camera_id,
                ),
              ]),
            );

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
        </aside>
      </div>
    </section>
  );
}
