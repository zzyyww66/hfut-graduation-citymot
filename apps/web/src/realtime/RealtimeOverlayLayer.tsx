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

    if (absoluteTimestampMs === null) {
      return;
    }

    const distance = Math.abs(absoluteTimestampMs - frameTimestampMs);
    if (distance < nearestDistance) {
      nearestDistance = distance;
      nearestIndex = index;
    }
  });

  return nearestIndex;
}

function getBoxCenter([x1, y1, x2, y2]: RealtimeOverlayBox): OverlayPoint {
  return {
    x: x1 + (x2 - x1) / 2,
    y: y1 + (y2 - y1) / 2,
  };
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
    ...frame.detections.map((detection) => detection.bbox),
    ...frame.tracks.map((track) => track.bbox),
  ]);

  if (boxes.length === 0) {
    return `0 0 ${DEFAULT_OVERLAY_WIDTH} ${DEFAULT_OVERLAY_HEIGHT}`;
  }

  const maxX = Math.max(...boxes.map((box) => box[2]));
  const maxY = Math.max(...boxes.map((box) => box[3]));
  const width = Math.max(DEFAULT_OVERLAY_WIDTH, Math.ceil(maxX));
  const height = Math.max(DEFAULT_OVERLAY_HEIGHT, Math.ceil(maxY));

  return `0 0 ${width} ${height}`;
}

function buildTrackTailPoints(overlay: RealtimeOverlay, frameIndex: number) {
  const pointsByTrackId = new Map<number, OverlayPoint[]>();
  const TAIL_WINDOW = 3;
  const startIndex = Math.max(0, frameIndex - TAIL_WINDOW + 1);

  overlay.frames.slice(startIndex, frameIndex + 1).forEach((frame) => {
    frame.tracks.forEach((track) => {
      const currentPoints = pointsByTrackId.get(track.track_id) ?? [];
      currentPoints.push(getBoxCenter(track.bbox));
      pointsByTrackId.set(track.track_id, currentPoints.slice(-TAIL_WINDOW));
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

  if (latestFrame === null) {
    return null;
  }

  const trackTailPoints = buildTrackTailPoints(overlay, Math.max(frameIndex, 0));

  return (
    <svg
      aria-label={ariaLabel}
      className={className}
      preserveAspectRatio="xMidYMid meet"
      role="img"
      viewBox={getViewBox(overlay, frameWidth, frameHeight)}
    >
      {Array.from(trackTailPoints.entries()).map(([trackId, points]) => {
        if (points.length < 2) {
          return null;
        }

        return (
          <polyline
            key={`tail-${trackId}`}
            data-overlay-kind="track-tail"
            fill="none"
            points={points.map((point) => `${point.x},${point.y}`).join(" ")}
            stroke="rgba(45, 212, 191, 0.68)"
            strokeLinecap="round"
            strokeLinejoin="round"
            strokeWidth="6"
          />
        );
      })}

      {latestFrame.detections.map((detection, index) => (
        <rect
          key={`detection-${latestFrame.id}-${index}`}
          data-overlay-kind="detection-box"
          fill="none"
          height={detection.bbox[3] - detection.bbox[1]}
          stroke="rgba(251, 191, 36, 0.9)"
          strokeWidth="6"
          width={detection.bbox[2] - detection.bbox[0]}
          x={detection.bbox[0]}
          y={detection.bbox[1]}
        />
      ))}

      {latestFrame.tracks.map((track) => (
        <g key={`track-${track.track_id}`}>
          <rect
            data-overlay-kind="track-box"
            fill="none"
            height={track.bbox[3] - track.bbox[1]}
            stroke="rgba(45, 212, 191, 0.95)"
            strokeWidth="6"
            width={track.bbox[2] - track.bbox[0]}
            x={track.bbox[0]}
            y={track.bbox[1]}
          />
          <text
            data-overlay-label={`track-${track.track_id}`}
            fill="rgba(231, 255, 251, 0.98)"
            fontSize="18"
            fontWeight="700"
            x={track.bbox[0]}
            y={Math.max(18, track.bbox[1] - 8)}
          >
            {`Track ${track.track_id}`}
          </text>
        </g>
      ))}
    </svg>
  );
}
