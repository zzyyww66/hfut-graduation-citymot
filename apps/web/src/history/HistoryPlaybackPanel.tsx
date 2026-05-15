import { useEffect, useRef, useState } from "react";
import { Star } from "lucide-react";

import { HlsVideo } from "../realtime/HlsVideo";
import type { HlsPlaybackState } from "../realtime/HlsVideo";
import { RealtimeOverlayLayer } from "../realtime/RealtimeOverlayLayer";
import type { RealtimeMediaDescriptor } from "../realtime/types";
import { resolveRuntimeUrl } from "../lib/api";
import { Alert, Badge, IconButton } from "../ui";

import styles from "./HistoryPlaybackPanel.module.css";
import type {
  HistoryMediaDescriptor,
  HistoryOverlay,
  HistoryWorkspaceChannel,
} from "./types";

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

function toRealtimeMediaDescriptor(
  media: HistoryMediaDescriptor,
): RealtimeMediaDescriptor {
  return {
    ...media,
    latency_class: "history",
    status: media.status as RealtimeMediaDescriptor["status"],
  };
}

function HistoryVideo({
  ariaLabel,
  className,
  media,
  onPlaybackStateChange,
}: {
  ariaLabel: string;
  className: string;
  media: HistoryMediaDescriptor;
  onPlaybackStateChange: (state: HlsPlaybackState | null) => void;
}) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [resolvedMp4Url, setResolvedMp4Url] = useState<string | null>(null);
  const mp4Url = media.mp4_url ?? null;

  useEffect(() => {
    let cancelled = false;
    if (mp4Url === null) {
      setResolvedMp4Url(null);
      return () => {
        cancelled = true;
      };
    }
    void resolveRuntimeUrl(mp4Url).then((nextUrl) => {
      if (!cancelled) setResolvedMp4Url(nextUrl);
    });
    return () => {
      cancelled = true;
    };
  }, [mp4Url]);

  useEffect(() => {
    const video = videoRef.current;
    if (video === null || resolvedMp4Url === null) return undefined;

    const emitPlaybackState = () => {
      onPlaybackStateChange({
        currentTimeSeconds: video.currentTime,
        durationSeconds:
          Number.isFinite(video.duration) && video.duration > 0
            ? video.duration
            : null,
        videoWidth: video.videoWidth > 0 ? video.videoWidth : null,
        videoHeight: video.videoHeight > 0 ? video.videoHeight : null,
      });
    };
    const resetPlaybackState = () => onPlaybackStateChange(null);

    video.addEventListener("durationchange", emitPlaybackState);
    video.addEventListener("loadedmetadata", emitPlaybackState);
    video.addEventListener("timeupdate", emitPlaybackState);
    video.addEventListener("emptied", resetPlaybackState);
    return () => {
      video.removeEventListener("durationchange", emitPlaybackState);
      video.removeEventListener("loadedmetadata", emitPlaybackState);
      video.removeEventListener("timeupdate", emitPlaybackState);
      video.removeEventListener("emptied", resetPlaybackState);
      resetPlaybackState();
    };
  }, [onPlaybackStateChange, resolvedMp4Url]);

  if (resolvedMp4Url !== null && media.status === "ready") {
    return (
      <video
        ref={videoRef}
        aria-label={ariaLabel}
        autoPlay
        className={className}
        controls
        muted
        playsInline
        src={resolvedMp4Url}
      />
    );
  }

  return (
    <HlsVideo
      aria-label={ariaLabel}
      autoPlay
      className={className}
      controls
      media={toRealtimeMediaDescriptor(media)}
      muted
      onPlaybackStateChange={onPlaybackStateChange}
      playsInline
    />
  );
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
    latestFrame !== null &&
    (channel.overlay_state === "ready" || channel.overlay_state === "unaligned")
  );
}

type StatusAlert = { tone: "warning" | "danger" | "neutral"; text: string };

function getChannelAlerts(
  channel: HistoryWorkspaceChannel,
  overlay: HistoryOverlay | null,
): StatusAlert[] {
  const alerts: StatusAlert[] = [];
  const latestFrame = getLatestOverlayFrame(overlay);

  if (channel.recording_state === "gap") {
    alerts.push({ tone: "danger", text: "当前时间点无录像" });
  }
  if (channel.recording_state === "degraded") {
    alerts.push({ tone: "warning", text: "录像质量异常" });
  }
  if (
    channel.overlay_state === "no_overlay" ||
    (channel.overlay_state === "ready" && latestFrame === null)
  ) {
    alerts.push({ tone: "neutral", text: "无分析数据" });
  }
  if (
    channel.overlay_state === "unaligned" ||
    latestFrame?.alignment_status === "unaligned"
  ) {
    alerts.push({ tone: "warning", text: "分析时间与录像存在轻微偏差，已按视频时间匹配叠加框" });
  }
  if (channel.overlay_state === "degraded") {
    alerts.push({ tone: "warning", text: "分析数据质量异常" });
  }

  return alerts;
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

  const firstFrame = overlay.frames[0] as {
    source_timestamp_ms?: number | null;
  };
  if (
    firstFrame.source_timestamp_ms !== null &&
    firstFrame.source_timestamp_ms !== undefined
  ) {
    const targetSourceMs = currentTimeSeconds * 1_000;
    let nearestFrame = overlay.frames[0];
    let nearestDistance = Number.POSITIVE_INFINITY;
    for (const frame of overlay.frames) {
      const sourceMs = (frame as { source_timestamp_ms?: number | null })
        .source_timestamp_ms;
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

  if (overlay.frames.length >= 2) {
    const firstTimestampMs = Date.parse(overlay.frames[0].absolute_timestamp);
    const lastTimestampMs = Date.parse(
      overlay.frames[overlay.frames.length - 1].absolute_timestamp,
    );
    if (!Number.isNaN(firstTimestampMs) && !Number.isNaN(lastTimestampMs)) {
      const durationSeconds = playbackState.durationSeconds;
      if (durationSeconds !== null && durationSeconds > 0) {
        const progress = Math.min(
          Math.max(currentTimeSeconds / durationSeconds, 0),
          1,
        );
        return (
          firstTimestampMs + progress * (lastTimestampMs - firstTimestampMs)
        );
      }
    }
  }

  return null;
}

function formatClock(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return `${String(d.getUTCHours()).padStart(2, "0")}:${String(d.getUTCMinutes()).padStart(2, "0")}:${String(d.getUTCSeconds()).padStart(2, "0")}`;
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
  const alerts = getChannelAlerts(channel, overlay);
  const [playbackState, setPlaybackState] = useState<HlsPlaybackState | null>(
    null,
  );

  const frameTimestampMs = getHistoryOverlayFrameTimestampMs(
    overlay,
    playbackState,
  );
  const ready = channel.channel_state === "ready";

  return (
    <article className={styles.card} data-testid={playbackTestId}>
      <div className={styles.cardHead}>
        <div className={styles.cardHeadMeta}>
          <h3 className={styles.cardTitle}>{channel.display_name}</h3>
          <span
            className={styles.cardClock}
            data-testid={`history-channel-anchor-${channel.camera_id}`}
          >
            {formatClock(anchorAt)}
          </span>
          <Badge
            tone={ready ? "success" : "neutral"}
            variant="soft"
          >
            {channel.anchor_label}
          </Badge>
        </div>

        {onPromote && promoteLabel ? (
          <IconButton
            icon={<Star size={14} strokeWidth={2} />}
            label={promoteLabel}
            variant="ghost"
            size="sm"
            disabled={promoteDisabled}
            onClick={onPromote}
          />
        ) : null}
      </div>

      <div className={styles.surface}>
        <HistoryVideo
          ariaLabel={mediaLabel}
          className={[styles.videoPrimary, videoClassName].filter(Boolean).join(" ")}
          media={channel.media}
          onPlaybackStateChange={setPlaybackState}
        />

        {shouldRenderOverlay(channel, overlay) && overlay !== null ? (
          <RealtimeOverlayLayer
            ariaLabel={
              onPromote === undefined
                ? "主历史叠加层"
                : `历史叠加层 ${channel.display_name}`
            }
            className={styles.overlay}
            frameTimestampMs={frameTimestampMs}
            frameWidth={overlay?.frame_width ?? playbackState?.videoWidth}
            frameHeight={overlay?.frame_height ?? playbackState?.videoHeight}
            overlay={overlay}
          />
        ) : null}
      </div>

      {alerts.length > 0 ? (
        <div className={styles.alertStack}>
          {alerts.map((alert) => (
            <Alert
              key={`${channel.camera_id}-${alert.text}`}
              tone={alert.tone === "neutral" ? "info" : alert.tone}
            >
              {alert.text}
            </Alert>
          ))}
        </div>
      ) : null}
    </article>
  );
}

export function HistoryPlaybackPanel({
  anchorAt,
  overlay,
  primaryChannel,
}: HistoryPlaybackPanelProps) {
  return (
    <section className={styles.root} data-testid="history-main-region">
      <HistoryPlaybackCard
        anchorAt={anchorAt}
        channel={primaryChannel}
        mediaLabel="历史回放视频"
        overlay={overlay}
        playbackTestId="history-primary-playback"
        videoClassName={styles.videoPrimary}
      />
    </section>
  );
}
