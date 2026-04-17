import type { CSSProperties, MouseEvent } from "react";

import { StatusDot } from "../ui";

import styles from "./HistoryTimeline.module.css";
import type {
  HistoryTimeline as HistoryTimelineModel,
  HistoryTimelineItem,
} from "./types";

type HistoryTimelineProps = {
  anchorAt: string;
  cameraLabel: string;
  timeline: HistoryTimelineModel;
  windowEnd: string;
  windowStart: string;
  onAnchorPick?: (anchorIso: string) => void;
  showLegend?: boolean;
};

type MergedSpan = {
  kind: string;
  startMs: number;
  endMs: number;
};

const RECORDING_KINDS = new Set([
  "recording_segment",
  "playback_gap",
  "degraded_segment",
]);
const RESULT_KINDS = new Set(["result_coverage", "result_gap"]);

function getTimestampMs(timestamp: string) {
  return Date.parse(timestamp);
}

function clampPercent(value: number) {
  return Math.min(100, Math.max(0, value));
}

function mergeItems(
  items: HistoryTimelineItem[],
  kindFilter: Set<string>,
): MergedSpan[] {
  const filtered = items
    .filter((item) => kindFilter.has(item.kind))
    .sort(
      (a, b) =>
        getTimestampMs(a.start_timestamp) - getTimestampMs(b.start_timestamp),
    );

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

function spanStyle(
  span: MergedSpan,
  windowStartMs: number,
  windowEndMs: number,
): CSSProperties | null {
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

function anchorStyle(
  anchorAt: string,
  windowStartMs: number,
  windowEndMs: number,
): CSSProperties {
  const totalMs = Math.max(1, windowEndMs - windowStartMs);
  const anchorMs = getTimestampMs(anchorAt);
  const left = clampPercent(((anchorMs - windowStartMs) / totalMs) * 100);
  return { left: `${left}%` };
}

type Tick = { pct: number; label: string; major: "major" | "minor" };

function buildTicks(windowStartMs: number, windowEndMs: number): Tick[] {
  const totalMs = Math.max(1, windowEndMs - windowStartMs);
  const durationS = Math.round(totalMs / 1000);
  const out: Tick[] = [];

  // Choose reasonable step: roughly 8 ticks across the window
  const approxStep = Math.max(15, Math.round(durationS / 8));
  // Snap to common buckets
  const stepBuckets = [15, 30, 60, 120, 300, 600, 900, 1800, 3600];
  const step = stepBuckets.find((b) => b >= approxStep) ?? 3600;

  // Find first tick ≥ windowStartMs on a "round" boundary
  const startSec = Math.ceil(windowStartMs / 1000 / step) * step;
  const endSec = Math.floor(windowEndMs / 1000);

  for (let sec = startSec; sec <= endSec; sec += step) {
    const ms = sec * 1000;
    const pct = ((ms - windowStartMs) / totalMs) * 100;
    const d = new Date(ms);
    const h = String(d.getUTCHours()).padStart(2, "0");
    const m = String(d.getUTCMinutes()).padStart(2, "0");
    const ss = String(d.getUTCSeconds()).padStart(2, "0");
    const label = step >= 60 ? `${h}:${m}` : `${h}:${m}:${ss}`;
    const atMinute = sec % 60 === 0;
    const atThirty = sec % 1800 === 0;
    const major: Tick["major"] = atThirty ? "major" : atMinute ? "major" : "minor";
    out.push({ pct, label, major });
  }
  return out;
}

export function HistoryTimeline({
  anchorAt,
  cameraLabel,
  timeline,
  windowEnd,
  windowStart,
  onAnchorPick,
  showLegend = true,
}: HistoryTimelineProps) {
  const windowStartMs = getTimestampMs(windowStart);
  const windowEndMs = getTimestampMs(windowEnd);

  const recordingSpans = mergeItems(timeline.items, RECORDING_KINDS);
  const resultSpans = mergeItems(timeline.items, RESULT_KINDS);
  const ticks = buildTicks(windowStartMs, windowEndMs);

  const handleBandClick = (event: MouseEvent<HTMLDivElement>) => {
    if (onAnchorPick === undefined) return;
    const rect = event.currentTarget.getBoundingClientRect();
    const ratio = Math.min(
      1,
      Math.max(0, (event.clientX - rect.left) / rect.width),
    );
    const ms = windowStartMs + ratio * (windowEndMs - windowStartMs);
    const iso = new Date(ms).toISOString().replace(".000Z", "Z");
    onAnchorPick(iso);
  };

  const recordingKind = (kind: string) => {
    if (kind === "recording_segment") return styles.segmentRec;
    if (kind === "degraded_segment") return styles.segmentDegraded;
    return styles.segmentGap;
  };

  const resultKind = (kind: string) =>
    kind === "result_coverage" ? styles.overlayResult : styles.overlayGap;

  return (
    <article className={styles.timeline}>
      <div className={styles.head}>
        <span className={styles.label}>{cameraLabel}</span>
        {showLegend ? (
          <span className={styles.legend}>
            <span className={styles.legendItem}>
              <StatusDot tone="success" size="sm" /> 录
            </span>
            <span className={styles.legendItem}>
              <StatusDot tone="muted" size="sm" /> 间
            </span>
            <span className={styles.legendItem}>
              <StatusDot tone="warning" size="sm" /> 降
            </span>
            <span className={styles.legendItem}>
              <StatusDot tone="info" size="sm" /> 析
            </span>
          </span>
        ) : null}
      </div>

      <div
        className={styles.band}
        role="row"
        onClick={handleBandClick}
        tabIndex={0}
      >
        <div
          aria-hidden="true"
          className={styles.anchorLine}
          style={anchorStyle(anchorAt, windowStartMs, windowEndMs)}
        />

        {recordingSpans.map((span, i) => {
          const style = spanStyle(span, windowStartMs, windowEndMs);
          if (style === null) return null;
          return (
            <div
              key={`rec-${i}`}
              className={`${styles.segment} ${recordingKind(span.kind)}`}
              style={style}
              aria-hidden
            />
          );
        })}

        {resultSpans.map((span, i) => {
          const style = spanStyle(span, windowStartMs, windowEndMs);
          if (style === null) return null;
          return (
            <div
              key={`res-${i}`}
              className={`${styles.overlay} ${resultKind(span.kind)}`}
              style={style}
              aria-hidden
            />
          );
        })}
      </div>

      <div className={styles.ticksRow} aria-hidden>
        {ticks.map((t, i) => (
          <span
            key={`${i}-${t.label}`}
            className={`${styles.tick} ${t.major === "major" ? styles.tickMajor : styles.tickMinor}`}
            style={{ left: `${t.pct}%` }}
          >
            {t.label}
          </span>
        ))}
      </div>
    </article>
  );
}
