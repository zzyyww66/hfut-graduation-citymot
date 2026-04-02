import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { HistoryDetailSummary } from "../history/HistoryDetailSummary";
import { HistoryPlaybackPanel } from "../history/HistoryPlaybackPanel";
import { HistorySelectionBar } from "../history/HistorySelectionBar";
import { getHistoryWorkspace } from "../history/historyApi";
import type { HistoryWorkspaceSnapshot } from "../history/types";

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

export function HistoryPage({ accessToken }: HistoryPageProps) {
  const [searchParams] = useSearchParams();
  const requestedCameraId = parsePositiveInt(searchParams.get("camera_id"));
  const requestedAnchorAt = searchParams.get("anchor_at") ?? undefined;

  const [workspace, setWorkspace] = useState<HistoryWorkspaceSnapshot | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isRefreshing, setIsRefreshing] = useState(false);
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
        timelines={workspace.timelines}
        windowEnd={workspace.selection.window_end}
        windowStart={workspace.selection.window_start}
      />

      <div className="history-page__workspace">
        <HistoryPlaybackPanel
          anchorAt={workspace.selection.anchor_at}
          overlays={workspace.overlays}
          onPromote={handlePromote}
          primaryChannel={workspace.primary_channel}
          secondaryChannels={workspace.secondary_channels}
        />

        <HistoryDetailSummary
          detailSummary={workspace.detail_summary}
          exportCapabilities={workspace.export_capabilities}
          serverTime={workspace.server_time}
        />
      </div>
    </section>
  );
}
