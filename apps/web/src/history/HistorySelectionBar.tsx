import { HistoryTimeline } from "./HistoryTimeline";
import type { HistoryTimeline as HistoryTimelineModel } from "./types";

type HistorySelectionBarProps = {
  anchorAt: string;
  availableCameras: Array<{
    camera_id: number;
    display_name: string;
  }>;
  isRefreshing: boolean;
  onAnchorChange: (anchorAt: string) => void;
  timelines: HistoryTimelineModel[];
  windowEnd: string;
  windowStart: string;
};

function formatIsoTimestamp(timestampMs: number) {
  return new Date(timestampMs).toISOString().replace(".000Z", "Z");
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

export function HistorySelectionBar({
  anchorAt,
  availableCameras,
  isRefreshing,
  onAnchorChange,
  timelines,
  windowEnd,
  windowStart,
}: HistorySelectionBarProps) {
  const durationSeconds = getDurationSeconds(windowStart, windowEnd);
  const anchorOffsetSeconds = getSecondsOffset(anchorAt, windowStart, windowEnd);

  return (
    <section className="history-selection">
      <div className="history-selection__lead">
        <div>
          <p className="page__eyebrow">Selection and timeline</p>
          <h3 className="history-selection__title">Shared replay anchor</h3>
        </div>
        <p
          className="history-selection__anchor"
          data-testid="history-current-anchor-marker"
        >
          {anchorAt}
        </p>
      </div>

      <div className="history-selection__controls">
        <label className="history-selection__slider-label" htmlFor="history-anchor-slider">
          Shared replay anchor
        </label>
        <input
          aria-label="Shared replay anchor"
          className="history-selection__slider"
          id="history-anchor-slider"
          max={durationSeconds}
          min={0}
          onChange={(event) => {
            onAnchorChange(
              buildAnchorFromOffset(windowStart, Number.parseInt(event.target.value, 10)),
            );
          }}
          step={1}
          type="range"
          value={anchorOffsetSeconds}
        />
        <div className="history-selection__meta">
          <span>{windowStart}</span>
          <span>{windowEnd}</span>
        </div>
      </div>

      {isRefreshing ? (
        <p className="history-selection__status">Refreshing synchronized replay...</p>
      ) : null}

      <div className="history-selection__timelines">
        {timelines.map((timeline) => (
          <HistoryTimeline
            key={timeline.camera_id}
            anchorAt={anchorAt}
            cameraLabel={
              availableCameras.find((camera) => camera.camera_id === timeline.camera_id)
                ?.display_name ?? `Camera ${timeline.camera_id}`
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
