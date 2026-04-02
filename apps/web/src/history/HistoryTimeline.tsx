import type { CSSProperties } from "react";

import type { HistoryTimeline as HistoryTimelineModel } from "./types";

type HistoryTimelineProps = {
  anchorAt: string;
  cameraLabel: string;
  timeline: HistoryTimelineModel;
  windowEnd: string;
  windowStart: string;
};

function getTimestampMs(timestamp: string) {
  return Date.parse(timestamp);
}

function clampPercent(value: number) {
  return Math.min(100, Math.max(0, value));
}

function buildSegmentStyle(
  startTimestamp: string,
  endTimestamp: string,
  windowStart: string,
  windowEnd: string,
): CSSProperties | null {
  const startMs = getTimestampMs(windowStart);
  const endMs = getTimestampMs(windowEnd);
  const totalMs = Math.max(1, endMs - startMs);
  const itemStartMs = getTimestampMs(startTimestamp);
  const itemEndMs = getTimestampMs(endTimestamp);

  if (itemEndMs <= startMs || itemStartMs >= endMs) {
    return null;
  }

  const clippedStartMs = Math.max(itemStartMs, startMs);
  const clippedEndMs = Math.min(itemEndMs, endMs);
  const left = clampPercent(((clippedStartMs - startMs) / totalMs) * 100);
  const right = clampPercent(((clippedEndMs - startMs) / totalMs) * 100);

  return {
    left: `${left}%`,
    width: `${Math.max(1.5, right - left)}%`,
  };
}

function buildAnchorStyle(
  anchorAt: string,
  windowStart: string,
  windowEnd: string,
): CSSProperties {
  const startMs = getTimestampMs(windowStart);
  const endMs = getTimestampMs(windowEnd);
  const totalMs = Math.max(1, endMs - startMs);
  const anchorMs = getTimestampMs(anchorAt);
  const left = clampPercent(((anchorMs - startMs) / totalMs) * 100);

  return {
    left: `${left}%`,
  };
}

export function HistoryTimeline({
  anchorAt,
  cameraLabel,
  timeline,
  windowEnd,
  windowStart,
}: HistoryTimelineProps) {
  return (
    <article className="history-timeline">
      <div className="history-timeline__lead">
        <div>
          <h3 className="history-timeline__title">{cameraLabel}</h3>
          <p className="history-timeline__meta">
            {timeline.alignment_warning_count_total} alignment warnings
          </p>
        </div>
      </div>

      <div className="history-timeline__track">
        <div
          aria-hidden="true"
          className="history-timeline__anchor-line"
          style={buildAnchorStyle(anchorAt, windowStart, windowEnd)}
        />

        {timeline.items.map((item, index) => (
          (() => {
            const style = buildSegmentStyle(
              item.start_timestamp,
              item.end_timestamp,
              windowStart,
              windowEnd,
            );

            if (style === null) {
              return null;
            }

            return (
              <div
                key={`${timeline.camera_id}-${item.kind}-${item.start_timestamp}-${index}`}
                className={`history-timeline__layer history-timeline__layer--${item.kind}`}
                data-testid={`history-timeline-layer-${item.kind}-${timeline.camera_id}-${index}`}
                style={style}
              >
                <span className="history-timeline__layer-label">{item.label}</span>
              </div>
            );
          })()
        ))}
      </div>
    </article>
  );
}
