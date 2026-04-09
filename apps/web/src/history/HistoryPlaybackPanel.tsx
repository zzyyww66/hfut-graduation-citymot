import { useState } from "react";

import { HlsVideo } from "../realtime/HlsVideo";
import type { HlsPlaybackState } from "../realtime/HlsVideo";
import { RealtimeOverlayLayer } from "../realtime/RealtimeOverlayLayer";
import type { RealtimeMediaDescriptor } from "../realtime/types";

import type { HistoryMediaDescriptor, HistoryOverlay, HistoryWorkspaceChannel } from "./types";

type HistoryPlaybackPanelProps = {
  anchorAt: string;
  overlay: HistoryOverlay | null;
  primaryChannel: HistoryWorkspaceChannel;
};

type HistoryPlaybackCardProps = {
  anchorAt: string;
  channel: HistoryWorkspaceChannel;
  mediaLabel: string;
  onPromote?: (() => void) | undefined;
  overlay: HistoryOverlay | null;
  playbackTestId: string;
  promoteDisabled?: boolean | undefined;
  promoteLabel?: string | undefined;
  videoClassName: string;
};

function toRealtimeMediaDescriptor(media: HistoryMediaDescriptor): RealtimeMediaDescriptor {
  return {
    ...media,
    latency_class: "history",
    status: media.status as RealtimeMediaDescriptor["status"],
  };
}

function getLatestOverlayFrame(overlay: HistoryOverlay | null) {
  return overlay?.frames[overlay.frames.length - 1] ?? null;
}

function shouldRenderOverlay(
  channel: HistoryWorkspaceChannel,
  overlay: HistoryOverlay | null,
) {
  const latestFrame = getLatestOverlayFrame(overlay);

  return (
    channel.overlay_state === "ready" &&
    latestFrame !== null &&
    latestFrame.alignment_status === "aligned"
  );
}

function getChannelStatuses(
  channel: HistoryWorkspaceChannel,
  overlay: HistoryOverlay | null,
) {
  const statuses: string[] = [];
  const latestFrame = getLatestOverlayFrame(overlay);

  if (channel.recording_state === "gap") {
    statuses.push("Recording gap at the shared anchor.");
  }
  if (channel.recording_state === "degraded") {
    statuses.push("Recording degraded at the shared anchor.");
  }
  if (channel.overlay_state === "no_overlay") {
    statuses.push("Overlay unavailable at the shared anchor.");
  }
  if (channel.overlay_state === "ready" && latestFrame === null) {
    statuses.push("Overlay unavailable at the shared anchor.");
  }
  if (
    channel.overlay_state === "unaligned" ||
    latestFrame?.alignment_status === "unaligned"
  ) {
    statuses.push("Overlay exists but is unaligned at the shared anchor.");
  }
  if (channel.overlay_state === "degraded") {
    statuses.push("Overlay degraded at the shared anchor.");
  }

  return statuses;
}

function getHistoryOverlayFrameTimestampMs(
  overlay: HistoryOverlay | null,
  playbackState: HlsPlaybackState | null,
): number | null {
  if (
    overlay === null ||
    overlay.frames.length === 0 ||
    playbackState === null ||
    !Number.isFinite(playbackState.currentTimeSeconds)
  ) {
    return null;
  }

  const currentTimeSeconds = playbackState.currentTimeSeconds;

  // For history overlays with source_timestamp_ms, match against video position
  const firstFrame = overlay.frames[0] as { source_timestamp_ms?: number | null };
  if (firstFrame.source_timestamp_ms !== null && firstFrame.source_timestamp_ms !== undefined) {
    const targetSourceMs = currentTimeSeconds * 1_000;
    let nearestFrame = overlay.frames[0];
    let nearestDistance = Number.POSITIVE_INFINITY;
    for (const frame of overlay.frames) {
      const sourceMs = (frame as { source_timestamp_ms?: number | null }).source_timestamp_ms;
      if (sourceMs === null || sourceMs === undefined) continue;
      const distance = Math.abs(sourceMs - targetSourceMs);
      if (distance < nearestDistance) {
        nearestDistance = distance;
        nearestFrame = frame;
      }
    }
    const parsed = Date.parse(nearestFrame.absolute_timestamp);
    return Number.isNaN(parsed) ? null : parsed;
  }

  // Fallback: interpolate between first and last frame absolute timestamps
  if (overlay.frames.length >= 2) {
    const firstTimestampMs = Date.parse(overlay.frames[0].absolute_timestamp);
    const lastTimestampMs = Date.parse(overlay.frames[overlay.frames.length - 1].absolute_timestamp);
    if (!Number.isNaN(firstTimestampMs) && !Number.isNaN(lastTimestampMs)) {
      const durationSeconds = playbackState.durationSeconds;
      if (durationSeconds !== null && durationSeconds > 0) {
        const progress = Math.min(Math.max(currentTimeSeconds / durationSeconds, 0), 1);
        return firstTimestampMs + progress * (lastTimestampMs - firstTimestampMs);
      }
    }
  }

  return null;
}

export function HistoryPlaybackCard({
  anchorAt,
  channel,
  mediaLabel,
  onPromote,
  overlay,
  playbackTestId,
  promoteDisabled,
  promoteLabel,
  videoClassName,
}: HistoryPlaybackCardProps) {
  const statuses = getChannelStatuses(channel, overlay);
  const [playbackState, setPlaybackState] = useState<HlsPlaybackState | null>(null);

  const frameTimestampMs = getHistoryOverlayFrameTimestampMs(overlay, playbackState);

  return (
    <article className="history-playback__card" data-testid={playbackTestId}>
      <div className="history-playback__card-header">
        <div>
          <h3 className="history-playback__card-title">{channel.display_name}</h3>
          <p
            className="history-playback__card-anchor"
            data-testid={`history-channel-anchor-${channel.camera_id}`}
          >
            {anchorAt}
          </p>
        </div>

        {onPromote && promoteLabel ? (
          <button
            className="session-button session-button--secondary"
            disabled={promoteDisabled}
            onClick={onPromote}
            type="button"
          >
            {promoteLabel}
          </button>
        ) : null}
      </div>

      <div className="history-playback__surface">
        <HlsVideo
          aria-label={mediaLabel}
          autoPlay
          className={videoClassName}
          media={toRealtimeMediaDescriptor(channel.media)}
          muted
          onPlaybackStateChange={setPlaybackState}
          playsInline
        />

        {shouldRenderOverlay(channel, overlay) && overlay !== null ? (
          <RealtimeOverlayLayer
            ariaLabel={
              onPromote === undefined
                ? "Primary history overlay layer"
                : `History overlay layer ${channel.display_name}`
            }
            className="history-playback__overlay"
            frameTimestampMs={frameTimestampMs}
            frameWidth={overlay?.frame_width ?? playbackState?.videoWidth}
            frameHeight={overlay?.frame_height ?? playbackState?.videoHeight}
            overlay={overlay}
          />
        ) : null}
      </div>

      <div className="history-playback__copy">
        <p className="history-playback__anchor-label">{channel.anchor_label}</p>
        {statuses.length === 0 ? (
          <p className="history-playback__status history-playback__status--ready">
            Overlay and recording aligned to the shared anchor.
          </p>
        ) : (
          statuses.map((status) => (
            <p key={`${channel.camera_id}-${status}`} className="history-playback__status">
              {status}
            </p>
          ))
        )}
      </div>
    </article>
  );
}

export function HistoryPlaybackPanel({
  anchorAt,
  overlay,
  primaryChannel,
}: HistoryPlaybackPanelProps) {
  return (
    <section className="history-playback" data-testid="history-main-region">
      <div className="history-playback__lead">
        <div>
          <p className="page__eyebrow">Playback workspace</p>
          <h2 className="history-playback__title">Primary replay</h2>
        </div>
      </div>

      <HistoryPlaybackCard
        anchorAt={anchorAt}
        channel={primaryChannel}
        mediaLabel="Primary history video"
        overlay={overlay}
        playbackTestId="history-primary-playback"
        videoClassName="history-playback__video history-playback__video--primary"
      />
    </section>
  );
}
