import { HistoryAnalysisJobsPanel } from "../history/HistoryAnalysisJobsPanel";
import { HistoryDetailSummary } from "../history/HistoryDetailSummary";
import { HistoryExportPanel } from "../history/HistoryExportPanel";
import {
  HistoryPlaybackCard,
  HistoryPlaybackPanel,
} from "../history/HistoryPlaybackPanel";
import { HistoryResultVersionPanel } from "../history/HistoryResultVersionPanel";
import { HistorySelectionBar } from "../history/HistorySelectionBar";
import { HistoryTrackSearchPanel } from "../history/HistoryTrackSearchPanel";
import { useHistoryWorkspace } from "../history/useHistoryWorkspace";
import type { HistoryWorkspaceSnapshot } from "../history/types";

type HistoryPageProps = {
  accessToken: string;
};

function getOverlayByCameraId(
  workspace: HistoryWorkspaceSnapshot,
  cameraId: number,
) {
  return workspace.overlays.find((overlay) => overlay.camera_id === cameraId) ?? null;
}

export function HistoryPage({ accessToken }: HistoryPageProps) {
  const {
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
  } = useHistoryWorkspace(accessToken);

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
        <p>Loading Phase 8 history analysis workspace...</p>
      </section>
    );
  }

  return (
    <section className="page history-page">
      <div className="history-page__lead">
        <div>
          <p className="page__eyebrow">Phase 8 history analysis workspace</p>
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
          <HistoryResultVersionPanel
            disabled={isRefreshing}
            onChange={handleResultVersionChange}
            options={workspace.available_result_versions}
            selectedResultVersionId={workspace.selected_result_version?.id ?? null}
          />
          <HistoryAnalysisJobsPanel
            controlsDisabled={
              isRefreshing ||
              isAnalysisJobBusy ||
              !workspace.analysis_job_capabilities.create
            }
            jobs={analysisJobs}
            message={analysisJobMessage}
            onRun={handleRunOfflineReanalysis}
          />
          <HistoryTrackSearchPanel
            controlsDisabled={
              isRefreshing ||
              !workspace.track_search_capabilities.search ||
              workspace.selected_result_version === null
            }
            coverageState={trackSearchCoverageState}
            error={trackSearchError}
            hasSearched={hasTrackSearchRun}
            isSearching={isTrackSearchBusy}
            minDurationSeconds={trackSearchMinDurationSeconds}
            onMinDurationSecondsChange={setTrackSearchMinDurationSeconds}
            onSearch={handleTrackSearch}
            onSummaryStateChange={setTrackSearchSummaryState}
            results={trackSearchResults}
            summaryState={trackSearchSummaryState}
            total={trackSearchTotal}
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
