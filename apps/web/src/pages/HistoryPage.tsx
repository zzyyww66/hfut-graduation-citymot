import { useState } from "react";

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
import {
  Alert,
  Card,
  CardBody,
  PageHeader,
  RelativeTime,
  Skeleton,
  Tab,
  TabList,
  TabPanel,
  Tabs,
} from "../ui";

import styles from "./HistoryPage.module.css";

type HistoryPageProps = {
  accessToken: string;
};

type SideTabKey = "versions" | "tracks" | "jobs" | "info" | "export";

function getOverlayByCameraId(
  workspace: HistoryWorkspaceSnapshot,
  cameraId: number,
) {
  return (
    workspace.overlays.find((overlay) => overlay.camera_id === cameraId) ??
    null
  );
}

function formatClock(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return `${String(d.getUTCHours()).padStart(2, "0")}:${String(d.getUTCMinutes()).padStart(2, "0")}:${String(d.getUTCSeconds()).padStart(2, "0")}`;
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

  const [activeSideTab, setActiveSideTab] = useState<SideTabKey>("info");

  if (error !== null) {
    return (
      <section className={styles.page}>
        <PageHeader
          eyebrow="History"
          title="历史分析"
          description="回放 · 重分析 · 轨迹搜索"
        />
        <Alert tone="danger" title="加载失败">
          {error}
        </Alert>
      </section>
    );
  }

  if (workspace === null) {
    return (
      <section className={styles.page}>
        <PageHeader
          eyebrow="History"
          title="历史分析"
          description="回放 · 重分析 · 轨迹搜索"
        />
        <div className={styles.loadingBlock}>
          <Skeleton height={72} radius={8} />
          <Skeleton height={320} radius={8} />
          <Skeleton height={180} radius={8} />
        </div>
      </section>
    );
  }

  const hasSyncChannels =
    replayMode === "synchronized" && workspace.secondary_channels.length > 0;
  const anchorClock = formatClock(workspace.selection.anchor_at);

  return (
    <section className={styles.page}>
      <PageHeader
        eyebrow="History"
        title="历史分析"
        description="回放 · 重分析 · 轨迹搜索"
        actions={
          <span className={styles.anchorBlock}>
            <span
              className={styles.anchorClock}
              data-testid="history-anchor"
            >
              {anchorClock}
            </span>
            <span className={styles.anchorRelative}>
              <RelativeTime value={workspace.selection.anchor_at} />
            </span>
          </span>
        }
      />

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

      <div className={styles.layout}>
        <div className={styles.mainCol}>
          <HistoryPlaybackPanel
            anchorAt={workspace.selection.anchor_at}
            overlay={getOverlayByCameraId(
              workspace,
              workspace.primary_channel.camera_id,
            )}
            primaryChannel={workspace.primary_channel}
          />

          {hasSyncChannels ? (
            <div
              className={styles.secondaryStrip}
              data-testid="history-secondary-detail-region"
            >
              <div className={styles.secondaryHeader}>
                <span className={styles.secondaryTitle}>副摄像头</span>
                <span className={styles.secondaryHint}>
                  {workspace.secondary_channels.length} 路同步
                </span>
              </div>
              <div className={styles.secondaryGrid}>
                {workspace.secondary_channels.map((channel) => (
                  <HistoryPlaybackCard
                    key={channel.camera_id}
                    anchorAt={workspace.selection.anchor_at}
                    channel={channel}
                    mediaLabel={`历史视频 ${channel.display_name}`}
                    onPromote={() => handlePromote(channel.camera_id)}
                    overlay={getOverlayByCameraId(workspace, channel.camera_id)}
                    playbackTestId={`history-secondary-playback-${channel.camera_id}`}
                    promoteDisabled={isRefreshing}
                    promoteLabel="设为主画面"
                    videoClassName=""
                  />
                ))}
              </div>
            </div>
          ) : null}
        </div>

        <aside className={styles.sideCol}>
          <Card>
            <CardBody density="compact">
              <HistoryDetailSummary
                detailSummary={workspace.detail_summary}
                exportCapabilities={workspace.export_capabilities}
                serverTime={workspace.server_time}
              />
            </CardBody>
          </Card>

          <Card>
            <CardBody density="compact">
              <Tabs variant="line">
                <TabList variant="line" aria-label="历史详情">
                  <Tab
                    active={activeSideTab === "versions"}
                    onSelect={() => setActiveSideTab("versions")}
                    variant="line"
                  >
                    版本
                  </Tab>
                  <Tab
                    active={activeSideTab === "tracks"}
                    onSelect={() => setActiveSideTab("tracks")}
                    variant="line"
                  >
                    轨迹
                  </Tab>
                  <Tab
                    active={activeSideTab === "jobs"}
                    onSelect={() => setActiveSideTab("jobs")}
                    variant="line"
                    count={analysisJobs.length}
                  >
                    任务
                  </Tab>
                  <Tab
                    active={activeSideTab === "export"}
                    onSelect={() => setActiveSideTab("export")}
                    variant="line"
                  >
                    导出
                  </Tab>
                </TabList>

                <TabPanel active={activeSideTab === "versions"}>
                  <HistoryResultVersionPanel
                    disabled={isRefreshing}
                    onChange={handleResultVersionChange}
                    options={workspace.available_result_versions}
                    selectedResultVersionId={
                      workspace.selected_result_version?.id ?? null
                    }
                  />
                </TabPanel>

                <TabPanel active={activeSideTab === "tracks"}>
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
                </TabPanel>

                <TabPanel active={activeSideTab === "jobs"}>
                  <HistoryAnalysisJobsPanel
                    accessToken={accessToken}
                    controlsDisabled={
                      isRefreshing ||
                      isAnalysisJobBusy ||
                      !workspace.analysis_job_capabilities.create
                    }
                    jobs={analysisJobs}
                    message={analysisJobMessage}
                    onRun={handleRunOfflineReanalysis}
                  />
                </TabPanel>

                <TabPanel active={activeSideTab === "export"}>
                  <HistoryExportPanel
                    controlsDisabled={isRefreshing}
                    exportCapabilities={workspace.export_capabilities}
                    exportStates={exportStates}
                    onExport={handleExport}
                    primaryCameraId={workspace.selection.primary_camera_id}
                    primaryCameraName={workspace.detail_summary.primary_camera_name}
                  />
                </TabPanel>
              </Tabs>
            </CardBody>
          </Card>
        </aside>
      </div>
    </section>
  );
}
