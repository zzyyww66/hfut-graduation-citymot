import type {
  RealtimeOverlay,
  RealtimeOverlayBox,
} from "./types";

type RealtimeOverlayLayerProps = {
  ariaLabel: string;
  className?: string;
  frameTimestampMs?: number | null;
  frameWidth?: number | null;
  frameHeight?: number | null;
  overlay: RealtimeOverlay;
};

type OverlayPoint = {
  x: number;
  y: number;
};

const DEFAULT_OVERLAY_WIDTH = 1280;
const DEFAULT_OVERLAY_HEIGHT = 720;

const COLOR_NORMAL = "rgba(45, 212, 191, 0.9)";
const COLOR_NORMAL_TAIL = "rgba(45, 212, 191, 0.5)";
const COLOR_ALERT = "rgba(239, 68, 68, 0.95)";
const COLOR_ALERT_TAIL = "rgba(239, 68, 68, 0.6)";
const COLOR_SPATIAL = "rgba(96, 165, 250, 0.85)";
const COLOR_SPATIAL_TAIL = "rgba(96, 165, 250, 0.5)";
const COLOR_DETECTION = "rgba(251, 191, 36, 0.7)";
const COLOR_LABEL = "rgba(231, 255, 251, 0.98)";
const COLOR_ALERT_LABEL = "rgba(255, 230, 230, 0.98)";
const COLOR_SPATIAL_LABEL = "rgba(220, 235, 255, 0.98)";

const EVENT_LABEL_MAP: Record<string, string> = {
  wandering: "徘徊",
  sudden_running: "突然奔跑",
  panic_dispersal: "恐慌逃窜",
  abnormal_gathering: "异常聚集",
  region_entry: "进入区域",
  region_exit: "离开区域",
  line_crossing: "越线",
  dwell: "滞留",
};

// Only behavioral anomaly events trigger red alert boxes.
// Spatial rule events (entry/exit/crossing/dwell) are routine and use a subtle style.
const ALERT_EVENT_TYPES = new Set([
  "wandering",
  "sudden_running",
  "panic_dispersal",
  "abnormal_gathering",
]);

function getLatestFrame(overlay: RealtimeOverlay) {
  return overlay.frames[overlay.frames.length - 1] ?? null;
}

function parseTimestampMs(timestamp: string) {
  const parsed = Date.parse(timestamp);
  return Number.isNaN(parsed) ? null : parsed;
}

function getFrameIndexForTimestamp(
  overlay: RealtimeOverlay,
  frameTimestampMs: number | null | undefined,
) {
  if (
    frameTimestampMs === null ||
    frameTimestampMs === undefined ||
    Number.isNaN(frameTimestampMs) ||
    overlay.frames.length === 0
  ) {
    return overlay.frames.length - 1;
  }

  let nearestIndex = overlay.frames.length - 1;
  let nearestDistance = Number.POSITIVE_INFINITY;

  overlay.frames.forEach((frame, index) => {
    const absoluteTimestampMs = parseTimestampMs(frame.absolute_timestamp);
    if (absoluteTimestampMs === null) return;
    const distance = Math.abs(absoluteTimestampMs - frameTimestampMs);
    if (distance < nearestDistance) {
      nearestDistance = distance;
      nearestIndex = index;
    }
  });

  return nearestIndex;
}

function getBoxCenter([x1, y1, x2, y2]: RealtimeOverlayBox): OverlayPoint {
  return { x: x1 + (x2 - x1) / 2, y: y1 + (y2 - y1) / 2 };
}

function getViewBox(
  overlay: RealtimeOverlay,
  frameWidth?: number | null,
  frameHeight?: number | null,
) {
  if (frameWidth && frameHeight && frameWidth > 0 && frameHeight > 0) {
    return `0 0 ${frameWidth} ${frameHeight}`;
  }
  const boxes = overlay.frames.flatMap((frame) => [
    ...frame.detections.map((d) => d.bbox),
    ...frame.tracks.map((t) => t.bbox),
  ]);
  if (boxes.length === 0) {
    return `0 0 ${DEFAULT_OVERLAY_WIDTH} ${DEFAULT_OVERLAY_HEIGHT}`;
  }
  const maxX = Math.max(...boxes.map((b) => b[2]));
  const maxY = Math.max(...boxes.map((b) => b[3]));
  return `0 0 ${Math.max(DEFAULT_OVERLAY_WIDTH, Math.ceil(maxX))} ${Math.max(DEFAULT_OVERLAY_HEIGHT, Math.ceil(maxY))}`;
}

function buildTrackTailPoints(overlay: RealtimeOverlay, frameIndex: number) {
  const pointsByTrackId = new Map<number, OverlayPoint[]>();
  const TAIL_WINDOW = 3;
  const startIndex = Math.max(0, frameIndex - TAIL_WINDOW + 1);
  overlay.frames.slice(startIndex, frameIndex + 1).forEach((frame) => {
    frame.tracks.forEach((track) => {
      const current = pointsByTrackId.get(track.track_id) ?? [];
      current.push(getBoxCenter(track.bbox));
      pointsByTrackId.set(track.track_id, current.slice(-TAIL_WINDOW));
    });
  });
  return pointsByTrackId;
}

export function RealtimeOverlayLayer({
  ariaLabel,
  className,
  frameTimestampMs,
  frameWidth,
  frameHeight,
  overlay,
}: RealtimeOverlayLayerProps) {
  const frameIndex = getFrameIndexForTimestamp(overlay, frameTimestampMs);
  const latestFrame =
    frameIndex < 0 ? getLatestFrame(overlay) : overlay.frames[frameIndex] ?? null;

  if (latestFrame === null) return null;

  const trackTailPoints = buildTrackTailPoints(overlay, Math.max(frameIndex, 0));

  // Build event label lookup from current frame tracks
  const eventByTrackId = new Map<number, string>();
  for (const track of latestFrame.tracks) {
    if (track.event_label) {
      eventByTrackId.set(track.track_id, track.event_label);
    }
  }

  return (
    <svg
      aria-label={ariaLabel}
      className={className}
      preserveAspectRatio="xMidYMid meet"
      role="img"
      viewBox={getViewBox(overlay, frameWidth, frameHeight)}
    >
      {/* Track tails */}
      {Array.from(trackTailPoints.entries()).map(([trackId, points]) => {
        if (points.length < 2) return null;
        const eventType = eventByTrackId.get(trackId);
        const isAlert = eventType != null && ALERT_EVENT_TYPES.has(eventType);
        const isSpatial = eventType != null && !isAlert;
        const tailColor = isAlert ? COLOR_ALERT_TAIL : isSpatial ? COLOR_SPATIAL_TAIL : COLOR_NORMAL_TAIL;
        return (
          <polyline
            key={`tail-${trackId}`}
            fill="none"
            points={points.map((p) => `${p.x},${p.y}`).join(" ")}
            stroke={tailColor}
            strokeLinecap="round"
            strokeLinejoin="round"
            strokeWidth="4"
          />
        );
      })}

      {/* Detection boxes */}
      {latestFrame.detections.map((detection, index) => (
        <rect
          key={`det-${latestFrame.id}-${index}`}
          fill="none"
          height={detection.bbox[3] - detection.bbox[1]}
          stroke={COLOR_DETECTION}
          strokeWidth="3.5"
          width={detection.bbox[2] - detection.bbox[0]}
          x={detection.bbox[0]}
          y={detection.bbox[1]}
        />
      ))}

      {/* Track boxes + labels */}
      {latestFrame.tracks.map((track) => {
        const eventLabel = track.event_label;
        const isAlert = eventLabel != null && ALERT_EVENT_TYPES.has(eventLabel);
        const isSpatial = eventLabel != null && !isAlert;
        const boxColor = isAlert ? COLOR_ALERT : isSpatial ? COLOR_SPATIAL : COLOR_NORMAL;
        const textColor = isAlert ? COLOR_ALERT_LABEL : isSpatial ? COLOR_SPATIAL_LABEL : COLOR_LABEL;
        const displayEventLabel = eventLabel ? (EVENT_LABEL_MAP[eventLabel] ?? eventLabel) : null;
        const label = displayEventLabel
          ? `ID ${track.track_id} · ${displayEventLabel}`
          : `ID ${track.track_id}`;

        return (
          <g key={`track-${track.track_id}`}>
            <rect
              fill="none"
              height={track.bbox[3] - track.bbox[1]}
              stroke={boxColor}
              strokeWidth={isAlert ? "4.5" : "4"}
              width={track.bbox[2] - track.bbox[0]}
              x={track.bbox[0]}
              y={track.bbox[1]}
            />
            <text
              fill={textColor}
              fontSize="14"
              fontWeight={isAlert ? "700" : "600"}
              x={track.bbox[0]}
              y={Math.max(14, track.bbox[1] - 5)}
            >
              {label}
            </text>
          </g>
        );
      })}
    </svg>
  );
}
