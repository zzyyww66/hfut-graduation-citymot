import { HlsVideo } from "../realtime/HlsVideo";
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
