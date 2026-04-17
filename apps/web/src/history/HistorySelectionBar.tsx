import { useCallback, useEffect, useRef, useState } from "react";
import { Minus, Plus, Star, Video } from "lucide-react";

import {
  Card,
  CardBody,
  IconButton,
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

function formatIsoTimestamp(timestampMs: number) {
  return new Date(timestampMs).toISOString().replace(".000Z", "Z");
}

function formatClockTime(timestampMs: number) {
  const d = new Date(timestampMs);
  const hh = String(d.getUTCHours()).padStart(2, "0");
  const mm = String(d.getUTCMinutes()).padStart(2, "0");
  const ss = String(d.getUTCSeconds()).padStart(2, "0");
  return `${hh}:${mm}:${ss}`;
}

function getSecondsOffset(
  anchorAt: string,
  windowStart: string,
  windowEnd: string,
) {
  const startMs = Date.parse(windowStart);
  const endMs = Date.parse(windowEnd);
  const anchorMs = Date.parse(anchorAt);
  const durationSeconds = Math.max(1, Math.round((endMs - startMs) / 1000));
  const offsetSeconds = Math.round((anchorMs - startMs) / 1000);

  return Math.min(durationSeconds, Math.max(0, offsetSeconds));
}

function getDurationSeconds(windowStart: string, windowEnd: string) {
  return Math.max(
    1,
    Math.round((Date.parse(windowEnd) - Date.parse(windowStart)) / 1000),
  );
}

function buildAnchorFromOffset(windowStart: string, offsetSeconds: number) {
  return formatIsoTimestamp(Date.parse(windowStart) + offsetSeconds * 1000);
}

export function HistorySelectionBar({
  anchorAt,
  availableCameras,
  controlsDisabled,
  isRefreshing,
  onAnchorChange,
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
  const durationSeconds = getDurationSeconds(windowStart, windowEnd);
  const anchorOffsetSeconds = getSecondsOffset(anchorAt, windowStart, windowEnd);
  const [localOffset, setLocalOffset] = useState(anchorOffsetSeconds);
  const [isDragging, setIsDragging] = useState(false);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    if (!isDragging) {
      setLocalOffset(anchorOffsetSeconds);
    }
  }, [anchorOffsetSeconds, isDragging]);

  const commitAnchor = useCallback(
    (offset: number) => {
      onAnchorChange(buildAnchorFromOffset(windowStart, offset));
    },
    [onAnchorChange, windowStart],
  );

  const debouncedCommit = useCallback(
    (offset: number) => {
      if (debounceRef.current !== null) {
        clearTimeout(debounceRef.current);
      }
      debounceRef.current = setTimeout(() => {
        commitAnchor(offset);
        debounceRef.current = null;
      }, 400);
    },
    [commitAnchor],
  );

  const nudgeAnchor = useCallback(
    (deltaSeconds: number) => {
      const next = Math.min(
        durationSeconds,
        Math.max(0, localOffset + deltaSeconds),
      );
      setLocalOffset(next);
      commitAnchor(next);
    },
    [commitAnchor, durationSeconds, localOffset],
  );

  const windowStartMs = Date.parse(windowStart);
  const currentClock = formatClockTime(windowStartMs + localOffset * 1000);
  const fillPercent = (localOffset / durationSeconds) * 100;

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

        {/* Row 3: anchor slider with clock meta */}
        <div className={styles.row}>
          <span className={styles.rowLabel}>锚点</span>
          <div className={styles.rangeMeta} aria-hidden>
            <span>{formatClockTime(Date.parse(windowStart))}</span>
          </div>

          <div
            className={styles.sliderWrap}
            style={{ ["--sliderFill" as string]: `${fillPercent}%` }}
          >
            {isDragging && (
              <div
                className={styles.sliderTooltip}
                style={{ left: `${fillPercent}%` }}
              >
                {currentClock}
              </div>
            )}
            <input
              aria-label="回放起始点"
              className={styles.slider}
              data-testid="history-anchor-slider"
              disabled={controlsDisabled}
              id="history-anchor-slider"
              max={durationSeconds}
              min={0}
              onInput={(event) => {
                const v = Number.parseInt(
                  (event.target as HTMLInputElement).value,
                  10,
                );
                setLocalOffset(v);
              }}
              onPointerDown={() => {
                setIsDragging(true);
              }}
              onPointerUp={(event) => {
                setIsDragging(false);
                commitAnchor(
                  Number.parseInt(
                    (event.target as HTMLInputElement).value,
                    10,
                  ),
                );
              }}
              onChange={(event) => {
                const v = Number.parseInt(event.target.value, 10);
                setLocalOffset(v);
                debouncedCommit(v);
              }}
              step={1}
              type="range"
              value={localOffset}
            />
          </div>

          <div className={styles.rangeMeta}>
            <span className={styles.rangeMetaCurrent}>{currentClock}</span>
            <span>/</span>
            <span>{formatClockTime(Date.parse(windowEnd))}</span>
          </div>

          <div className={styles.nudgeGroup} role="group" aria-label="微调">
            <IconButton
              icon={<Minus size={12} strokeWidth={2.2} />}
              label="后退 5 秒"
              size="sm"
              disabled={controlsDisabled}
              onClick={() => nudgeAnchor(-5)}
            />
            <IconButton
              icon={<Plus size={12} strokeWidth={2.2} />}
              label="前进 5 秒"
              size="sm"
              disabled={controlsDisabled}
              onClick={() => nudgeAnchor(5)}
            />
            <IconButton
              icon={
                <>
                  <Plus size={10} strokeWidth={2.2} />
                  <span
                    style={{ fontSize: 10, marginLeft: 1, fontWeight: 600 }}
                  >
                    15
                  </span>
                </>
              }
              label="前进 15 秒"
              size="sm"
              disabled={controlsDisabled}
              onClick={() => nudgeAnchor(15)}
            />
            <IconButton
              icon={
                <>
                  <Plus size={10} strokeWidth={2.2} />
                  <span
                    style={{ fontSize: 10, marginLeft: 1, fontWeight: 600 }}
                  >
                    30
                  </span>
                </>
              }
              label="前进 30 秒"
              size="sm"
              disabled={controlsDisabled}
              onClick={() => nudgeAnchor(30)}
            />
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
              onAnchorPick={controlsDisabled ? undefined : onAnchorChange}
            />
          ))}
        </div>
      </CardBody>
    </Card>
  );
}
