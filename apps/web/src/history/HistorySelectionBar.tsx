import { useCallback, useEffect, useRef, useState } from "react";

import { HistoryTimeline } from "./HistoryTimeline";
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

function formatTime(timestampMs: number) {
  const d = new Date(timestampMs);
  return `${String(d.getUTCHours()).padStart(2, "0")}:${String(d.getUTCMinutes()).padStart(2, "0")}:${String(d.getUTCSeconds()).padStart(2, "0")}`;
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
  return Math.max(1, Math.round((Date.parse(windowEnd) - Date.parse(windowStart)) / 1000));
}

function buildAnchorFromOffset(windowStart: string, offsetSeconds: number) {
  return formatIsoTimestamp(Date.parse(windowStart) + offsetSeconds * 1000);
}

function buildTickMarks(durationSeconds: number) {
  const ticks: { offset: number; label: string }[] = [];
  const step = durationSeconds <= 30 ? 5 : durationSeconds <= 120 ? 15 : 30;
  for (let s = step; s < durationSeconds; s += step) {
    ticks.push({ offset: s, label: `+${s}s` });
  }
  return ticks;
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

  const windowStartMs = Date.parse(windowStart);
  const currentTimeLabel = formatTime(windowStartMs + localOffset * 1000);
  const ticks = buildTickMarks(durationSeconds);

  return (
    <section className="history-selection" data-testid="history-selection-region">
      <div className="history-selection__lead">
        <div>
          <p className="page__eyebrow">时间选择</p>
          <h3 className="history-selection__title">回放起始点</h3>
        </div>
        <p
          className="history-selection__anchor"
          data-testid="history-current-anchor-marker"
        >
          {anchorAt}
        </p>
      </div>

      <div className="history-selection__control-grid">
        <fieldset className="history-selection__fieldset">
          <legend className="history-selection__legend">回放模式</legend>
          <label className="history-selection__choice">
            <input
              checked={replayMode === "single"}
              disabled={controlsDisabled}
              name="history-replay-mode"
              onChange={() => {
                onReplayModeChange("single");
              }}
              type="radio"
            />
            <span>单路回放</span>
          </label>
          <label className="history-selection__choice">
            <input
              checked={replayMode === "synchronized"}
              disabled={controlsDisabled}
              name="history-replay-mode"
              onChange={() => {
                onReplayModeChange("synchronized");
              }}
              type="radio"
            />
            <span>多路同步</span>
          </label>
        </fieldset>

        <fieldset className="history-selection__fieldset">
          <legend className="history-selection__legend">主摄像头</legend>
          {availableCameras.map((camera) => (
            <label key={`primary-${camera.camera_id}`} className="history-selection__choice">
              <input
                checked={primaryCameraId === camera.camera_id}
                disabled={controlsDisabled}
                name="history-primary-camera"
                onChange={() => {
                  onReplayCameraChange(camera.camera_id);
                }}
                type="radio"
              />
              <span>{camera.display_name}</span>
            </label>
          ))}
        </fieldset>

        <fieldset className="history-selection__fieldset">
          <legend className="history-selection__legend">同步摄像头</legend>
          {availableCameras.map((camera) => {
            const isPrimary = camera.camera_id === primaryCameraId;
            const isIncluded = selectedCameraIds.includes(camera.camera_id);

            return (
              <label key={`include-${camera.camera_id}`} className="history-selection__choice">
                <input
                  checked={isPrimary || isIncluded}
                  disabled={controlsDisabled || replayMode !== "synchronized" || isPrimary}
                  onChange={(event) => {
                    onSynchronizedCameraToggle(camera.camera_id, event.target.checked);
                  }}
                  type="checkbox"
                />
                <span>{camera.display_name}</span>
              </label>
            );
          })}
        </fieldset>
      </div>

      <div className="history-selection__controls">
        <label className="history-selection__slider-label" htmlFor="history-anchor-slider">
          回放起始点
        </label>

        <div className="history-slider-wrap">
          {isDragging && (
            <div
              className="history-slider-tooltip"
              style={{ left: `${(localOffset / durationSeconds) * 100}%` }}
            >
              {currentTimeLabel}
            </div>
          )}
          <input
            aria-label="回放起始点"
            className="history-selection__slider"
            id="history-anchor-slider"
            max={durationSeconds}
            min={0}
            onInput={(event) => {
              const v = Number.parseInt((event.target as HTMLInputElement).value, 10);
              setLocalOffset(v);
            }}
            onPointerDown={() => {
              setIsDragging(true);
            }}
            onPointerUp={(event) => {
              setIsDragging(false);
              commitAnchor(Number.parseInt((event.target as HTMLInputElement).value, 10));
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
          <div className="history-slider-ticks">
            {ticks.map((tick) => (
              <span
                key={tick.offset}
                className="history-slider-tick"
                style={{ left: `${(tick.offset / durationSeconds) * 100}%` }}
              >
                {tick.label}
              </span>
            ))}
          </div>
        </div>

        <div className="history-selection__meta">
          <span>{formatTime(Date.parse(windowStart))}</span>
          <span className="history-selection__meta-current">{currentTimeLabel}</span>
          <span>{formatTime(Date.parse(windowEnd))}</span>
        </div>
      </div>

      {isRefreshing ? (
        <p className="history-selection__status">加载中...</p>
      ) : null}

      <div className="history-selection__timelines">
        {timelines.map((timeline) => (
          <HistoryTimeline
            key={timeline.camera_id}
            anchorAt={anchorAt}
            cameraLabel={
              availableCameras.find((camera) => camera.camera_id === timeline.camera_id)
                ?.display_name ?? `摄像头 ${timeline.camera_id}`
            }
            timeline={timeline}
            windowEnd={windowEnd}
            windowStart={windowStart}
          />
        ))}
      </div>
    </section>
  );
}
