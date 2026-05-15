import { Star, Video } from "lucide-react";

import {
  Card,
  CardBody,
  StatusDot,
  Tab,
  TabList,
} from "../ui";

import { HistoryTimeline } from "./HistoryTimeline";
import styles from "./HistorySelectionBar.module.css";
import type {
  HistoryAvailableCamera,
  HistoryReplayMode,
  HistoryTimeline as HistoryTimelineModel,
} from "./types";

type HistorySelectionBarProps = {
  anchorAt: string;
  availableCameras: HistoryAvailableCamera[];
  controlsDisabled: boolean;
  isRefreshing: boolean;
  onAnchorChange: (anchorAt: string) => void;
  onReplayCameraChange: (cameraId: number) => void;
  onReplayModeChange: (mode: HistoryReplayMode) => void;
  onSynchronizedCameraToggle: (cameraId: number, included: boolean) => void;
  primaryCameraId: number;
  replayMode: HistoryReplayMode;
  selectedCameraIds: number[];
  timelines: HistoryTimelineModel[];
  windowEnd: string;
  windowStart: string;
};

export function HistorySelectionBar({
  anchorAt,
  availableCameras,
  controlsDisabled,
  isRefreshing,
  onAnchorChange: _onAnchorChange,
  onReplayCameraChange,
  onReplayModeChange,
  onSynchronizedCameraToggle,
  primaryCameraId,
  replayMode,
  selectedCameraIds,
  timelines,
  windowEnd,
  windowStart,
}: HistorySelectionBarProps) {
  const isSync = replayMode === "synchronized";
  const selectedSet = new Set(selectedCameraIds);

  return (
    <Card data-testid="history-selection-region">
      <CardBody density="compact" className={styles.bar}>
        {/* Row 1: replay mode segment tabs */}
        <div className={styles.row}>
          <span className={styles.rowLabel}>回放</span>
          <TabList variant="segment" aria-label="回放模式">
            <Tab
              active={replayMode === "single"}
              onSelect={() => {
                if (!controlsDisabled) onReplayModeChange("single");
              }}
              variant="segment"
            >
              单路
            </Tab>
            <Tab
              active={replayMode === "synchronized"}
              onSelect={() => {
                if (!controlsDisabled) onReplayModeChange("synchronized");
              }}
              variant="segment"
            >
              多路同步
            </Tab>
          </TabList>

          <div style={{ flex: 1 }} />

          {isRefreshing ? (
            <span className={styles.refreshHint}>
              <StatusDot tone="primary" size="sm" pulse />
              加载中
            </span>
          ) : null}
        </div>

        {/* Row 2: camera chip wall */}
        <div className={styles.row}>
          <span className={styles.rowLabel}>相机</span>
          <div className={styles.chipWrap} role="group" aria-label="摄像头选择">
            {availableCameras.map((camera) => {
              const isPrimary = camera.camera_id === primaryCameraId;
              const isIncluded = selectedSet.has(camera.camera_id);
              const active = isPrimary || isIncluded;
              const toggleDisabled =
                controlsDisabled || (isSync && isPrimary);

              const handleChipClick = () => {
                if (toggleDisabled) return;
                if (!isSync) {
                  onReplayCameraChange(camera.camera_id);
                  return;
                }
                if (isPrimary) return;
                onSynchronizedCameraToggle(camera.camera_id, !isIncluded);
              };

              const handleContext = (event: React.MouseEvent) => {
                event.preventDefault();
                if (controlsDisabled) return;
                if (isPrimary) return;
                onReplayCameraChange(camera.camera_id);
              };

              const chipClasses = [
                styles.chip,
                active ? styles.chipActive : "",
              ]
                .filter(Boolean)
                .join(" ");

              return (
                <button
                  key={camera.camera_id}
                  type="button"
                  className={chipClasses}
                  disabled={toggleDisabled}
                  onClick={handleChipClick}
                  onContextMenu={handleContext}
                  title={isPrimary ? "主摄像头 · 右键保持" : "点击切换 · 右键设为主"}
                >
                  <Star
                    size={12}
                    strokeWidth={2}
                    className={
                      isPrimary ? styles.chipStarActive : styles.chipStar
                    }
                    style={isPrimary ? undefined : { opacity: 0.25 }}
                  />
                  <Video size={12} strokeWidth={1.8} />
                  <span>{camera.display_name}</span>
                </button>
              );
            })}
          </div>
        </div>

        {/* Timelines (hidden anchor marker for tests) */}
        <span
          data-testid="history-current-anchor-marker"
          style={{ display: "none" }}
          aria-hidden
        >
          {anchorAt}
        </span>

        <div className={styles.timelineStack}>
          {timelines.map((timeline, index) => (
            <HistoryTimeline
              key={timeline.camera_id}
              anchorAt={anchorAt}
              cameraLabel={
                availableCameras.find(
                  (camera) => camera.camera_id === timeline.camera_id,
                )?.display_name ?? `摄像头 ${timeline.camera_id}`
              }
              timeline={timeline}
              windowEnd={windowEnd}
              windowStart={windowStart}
              showLegend={index === 0}
            />
          ))}
        </div>
      </CardBody>
    </Card>
  );
}
