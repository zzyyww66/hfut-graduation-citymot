import type { CSSProperties } from "react";

import type { HistoryTimeline as HistoryTimelineModel, HistoryTimelineItem } from "./types";

type HistoryTimelineProps = {
  anchorAt: string;
  cameraLabel: string;
  timeline: HistoryTimelineModel;
  windowEnd: string;
  windowStart: string;
};

type MergedSpan = {
  kind: string;
  startMs: number;
  endMs: number;
};

const RECORDING_KINDS = new Set(["recording_segment", "playback_gap", "degraded_segment"]);
const RESULT_KINDS = new Set(["result_coverage", "result_gap"]);

const KIND_LABELS: Record<string, string> = {
  recording_segment: "录像覆盖",
  playback_gap: "录像间隙",
  degraded_segment: "降级录像",
  result_coverage: "分析覆盖",
  result_gap: "分析间隙",
};

function getTimestampMs(timestamp: string) {
  return Date.parse(timestamp);
}

function clampPercent(value: number) {
  return Math.min(100, Math.max(0, value));
}

function mergeItems(items: HistoryTimelineItem[], kindFilter: Set<string>): MergedSpan[] {
  const filtered = items
    .filter((item) => kindFilter.has(item.kind))
    .sort((a, b) => getTimestampMs(a.start_timestamp) - getTimestampMs(b.start_timestamp));

  const merged: MergedSpan[] = [];
  for (const item of filtered) {
    const startMs = getTimestampMs(item.start_timestamp);
    const endMs = getTimestampMs(item.end_timestamp);
    const last = merged.length > 0 ? merged[merged.length - 1] : null;

    if (last !== null && last.kind === item.kind && startMs <= last.endMs + 500) {
      last.endMs = Math.max(last.endMs, endMs);
    } else {
      merged.push({ kind: item.kind, startMs, endMs });
    }
  }
  return merged;
}

function spanStyle(span: MergedSpan, windowStartMs: number, windowEndMs: number): CSSProperties | null {
  const totalMs = Math.max(1, windowEndMs - windowStartMs);
  if (span.endMs <= windowStartMs || span.startMs >= windowEndMs) {
    return null;
  }
  const clippedStart = Math.max(span.startMs, windowStartMs);
  const clippedEnd = Math.min(span.endMs, windowEndMs);
  const left = clampPercent(((clippedStart - windowStartMs) / totalMs) * 100);
  const right = clampPercent(((clippedEnd - windowStartMs) / totalMs) * 100);
  return {
    left: `${left}%`,
    width: `${Math.max(0.5, right - left)}%`,
  };
}

function anchorStyle(anchorAt: string, windowStartMs: number, windowEndMs: number): CSSProperties {
  const totalMs = Math.max(1, windowEndMs - windowStartMs);
  const anchorMs = getTimestampMs(anchorAt);
  const left = clampPercent(((anchorMs - windowStartMs) / totalMs) * 100);
  return { left: `${left}%` };
}

function collectVisibleKinds(recordingSpans: MergedSpan[], resultSpans: MergedSpan[]): string[] {
  const seen = new Set<string>();
  for (const s of recordingSpans) seen.add(s.kind);
  for (const s of resultSpans) seen.add(s.kind);
  return ["recording_segment", "playback_gap", "degraded_segment", "result_coverage", "result_gap"].filter(
    (k) => seen.has(k),
  );
}

export function HistoryTimeline({
  anchorAt,
  cameraLabel,
  timeline,
  windowEnd,
  windowStart,
}: HistoryTimelineProps) {
  const windowStartMs = getTimestampMs(windowStart);
  const windowEndMs = getTimestampMs(windowEnd);

  const recordingSpans = mergeItems(timeline.items, RECORDING_KINDS);
  const resultSpans = mergeItems(timeline.items, RESULT_KINDS);
  const visibleKinds = collectVisibleKinds(recordingSpans, resultSpans);

  return (
    <article className="history-timeline">
      <h3 className="history-timeline__title">{cameraLabel}</h3>

      <div className="history-timeline__track">
        <div
          aria-hidden="true"
          className="history-timeline__anchor-line"
          style={anchorStyle(anchorAt, windowStartMs, windowEndMs)}
        />

        {recordingSpans.map((span, i) => {
          const style = spanStyle(span, windowStartMs, windowEndMs);
          if (style === null) return null;
          return (
            <div
              key={`rec-${i}`}
              className={`history-timeline__bar history-timeline__bar--${span.kind}`}
              style={{ ...style, top: "4px", height: "14px" }}
              title={KIND_LABELS[span.kind] ?? span.kind}
            />
          );
        })}

        {resultSpans.map((span, i) => {
          const style = spanStyle(span, windowStartMs, windowEndMs);
          if (style === null) return null;
          return (
            <div
              key={`res-${i}`}
              className={`history-timeline__bar history-timeline__bar--${span.kind}`}
              style={{ ...style, bottom: "4px", height: "14px" }}
              title={KIND_LABELS[span.kind] ?? span.kind}
            />
          );
        })}
      </div>

      {visibleKinds.length > 0 && (
        <div className="history-timeline__legend">
          {visibleKinds.map((kind) => (
            <span key={kind} className="history-timeline__legend-item">
              <span className={`history-timeline__legend-dot history-timeline__legend-dot--${kind}`} />
              {KIND_LABELS[kind] ?? kind}
            </span>
          ))}
        </div>
      )}
    </article>
  );
}
