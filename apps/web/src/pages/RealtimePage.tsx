import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  Expand,
  Lock,
  Pause,
  Play,
  Repeat,
  Square,
  Target,
  Video,
  Volume2,
  VolumeX,
} from "lucide-react";

import { HlsVideo } from "../realtime/HlsVideo";
import type { HlsPlaybackState } from "../realtime/HlsVideo";
import { RealtimeOverlayLayer } from "../realtime/RealtimeOverlayLayer";
import { useRealtimeDashboard } from "../realtime/useRealtimeDashboard";
import { useRealtimeOverlayStore } from "../realtime/useRealtimeOverlayStore";
import type {
  RealtimeAnalysisState,
  RealtimeChannelSummary,
  RealtimeEvent,
  RealtimeFocusState,
  RealtimeMediaDescriptor,
  RealtimeOverlay,
  RealtimePublicationPolicy,
} from "../realtime/types";

import {
  Badge,
  Donut,
  EmptyState,
  EventTypeChip,
  FocusModePill,
  HealthTrafficLight,
  KbdHint,
  PageHeader,
  PolicyShield,
  RelativeTime,
  StatusDot,
  Tooltip,
} from "../ui";
import { EChart } from "../ui/chart/EChart";

import styles from "./RealtimePage.module.css";

type RealtimePageProps = {
  accessToken: string;
};

// ---------------------------------------------------------------
// Constants kept for any legacy callers that still import these
// (purely string look-ups; no UI consumes them here anymore).
// ---------------------------------------------------------------
export const REALTIME_FOCUS_LABELS = {
  manual_locked: "手动锁定",
  manual_with_auto_follow: "手动聚焦（自动跟随）",
  auto_follow: "自动跟随",
  syncing: "同步中",
};

export const REALTIME_POLICY_LABELS = {
  full_grid: "全网格",
  bounded_grid: "有界网格",
  focus_only: "仅聚焦",
};

// ---------------------------------------------------------------
// Key assignments for 14 channels + modal shortcuts.
// ---------------------------------------------------------------
const CHANNEL_HOTKEYS = [
  "1", "2", "3", "4", "5", "6", "7", "8", "9",
  "0", "Q", "W", "E", "R",
];

const TILE_CAMERA_DOT_PALETTE = [
  "var(--c-chart-1)",
  "var(--c-chart-2)",
  "var(--c-chart-3)",
  "var(--c-chart-4)",
  "var(--c-chart-5)",
  "var(--c-chart-6)",
  "var(--c-chart-7)",
  "var(--c-chart-8)",
];

// ---------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------
function parseTimestampMs(timestamp: string | null | undefined) {
  if (timestamp === null || timestamp === undefined) return null;
  const parsed = Date.parse(timestamp);
  return Number.isNaN(parsed) ? null : parsed;
}

function findChannel(
  channels: RealtimeChannelSummary[],
  cameraId: number | null,
) {
  if (cameraId === null) return null;
  return channels.find((c) => c.camera_id === cameraId) ?? null;
}

function findMedia(
  media: RealtimeMediaDescriptor[],
  cameraId: number | null,
  profile: "primary" | "tile",
) {
  if (cameraId === null) return null;
  return (
    media.find(
      (d) => d.camera_id === cameraId && d.profile === profile,
    ) ?? null
  );
}

function mapStreamStateToSeg(value: string | null | undefined) {
  if (value == null) return "off" as const;
  if (value === "running" || value === "ready" || value === "healthy") return "on" as const;
  if (value === "starting" || value === "degraded" || value.startsWith("stale")) return "warn" as const;
  if (value === "failed" || value === "error") return "error" as const;
  return "warn" as const;
}

function mapRecordingHealthToSeg(value: string | null | undefined) {
  if (value == null) return "off" as const;
  if (value === "healthy" || value === "ok") return "on" as const;
  if (value === "warning" || value === "degraded") return "warn" as const;
  if (value === "error" || value === "failed") return "error" as const;
  return "warn" as const;
}

function mapAnalysisStateToSeg(state: RealtimeAnalysisState | null | undefined) {
  if (state === "ready_with_overlay") return "on" as const;
  if (state === "starting_analysis") return "warn" as const;
  if (state === "video_only_degraded") return "error" as const;
  return "off" as const;
}

function mapFocusMode(focus: RealtimeFocusState | null | undefined) {
  switch (focus?.mode) {
    case "manual_locked":
      return "manual_locked" as const;
    case "manual_with_auto_follow":
      return "manual_follow" as const;
    case "auto_follow":
      return "auto" as const;
    default:
      return "syncing" as const;
  }
}

function mapPolicy(policy: RealtimePublicationPolicy | null | undefined) {
  switch (policy) {
    case "full_grid":
      return "full" as const;
    case "bounded_grid":
      return "bounded" as const;
    case "focus_only":
      return "focus" as const;
    default:
      return "sync" as const;
  }
}

function surfaceBorderTone(params: {
  isStale: boolean;
  isDegraded: boolean;
  analysisState: RealtimeAnalysisState | null | undefined;
  alertCount: number;
}): "neutral" | "info" | "warn" | "danger" {
  if (params.isDegraded) return "danger";
  if (params.alertCount > 0) return "danger";
  if (params.isStale) return "warn";
  if (params.analysisState === "starting_analysis") return "info";
  if (params.analysisState === "video_only_degraded") return "warn";
  return "neutral";
}

function getLatestFrame(overlay: RealtimeOverlay | null) {
  if (!overlay || overlay.frames.length === 0) return null;
  return overlay.frames[overlay.frames.length - 1] ?? null;
}

function getClosestFrameBySourceMs(
  overlay: RealtimeOverlay,
  targetSourceMs: number,
) {
  let selected = overlay.frames[0] ?? null;
  let bestDelta = Number.POSITIVE_INFINITY;
  for (const frame of overlay.frames) {
    const ms = frame.source_timestamp_ms;
    if (ms == null) continue;
    const delta = Math.abs(ms - targetSourceMs);
    if (delta < bestDelta) {
      bestDelta = delta;
      selected = frame;
    }
  }
  return selected;
}

function getClosestFrameByAbsolute(overlay: RealtimeOverlay, targetMs: number) {
  let selected = overlay.frames[overlay.frames.length - 1] ?? null;
  let bestDelta = Number.POSITIVE_INFINITY;
  for (const frame of overlay.frames) {
    const ms = parseTimestampMs(frame.absolute_timestamp);
    if (ms === null) continue;
    const delta = Math.abs(ms - targetMs);
    if (delta < bestDelta) {
      bestDelta = delta;
      selected = frame;
    }
  }
  return selected;
}

function getLivePlaybackMs(
  media: RealtimeMediaDescriptor | null | undefined,
  playbackState: HlsPlaybackState | null | undefined,
) {
  const latestEndMs = parseTimestampMs(media?.latest_segment_end);
  const dur = playbackState?.durationSeconds ?? null;
  const cur = playbackState?.currentTimeSeconds ?? null;
  if (
    latestEndMs === null ||
    dur === null ||
    !Number.isFinite(dur) ||
    dur <= 0 ||
    cur === null ||
    !Number.isFinite(cur)
  ) {
    return null;
  }
  const normalizedCur = Math.min(Math.max(cur, 0), dur);
  const remaining = Math.max(dur - normalizedCur, 0);
  return latestEndMs - remaining * 1_000;
}

function pickOverlayFrame(
  overlay: RealtimeOverlay | null,
  playbackState: HlsPlaybackState | null | undefined,
  media: RealtimeMediaDescriptor | null | undefined,
) {
  if (overlay === null || overlay.frames.length === 0) return null;
  const cur = playbackState?.currentTimeSeconds ?? null;
  const hasSourceMs =
    overlay.frames.length > 0 &&
    overlay.frames[0]?.source_timestamp_ms != null;

  if (cur !== null && Number.isFinite(cur) && hasSourceMs) {
    return getClosestFrameBySourceMs(overlay, cur * 1_000);
  }
  const absMs = getLivePlaybackMs(media, playbackState);
  if (absMs !== null) {
    return getClosestFrameByAbsolute(overlay, absMs);
  }
  return getLatestFrame(overlay);
}

function isManualLockActive(focus: RealtimeFocusState | null | undefined) {
  return focus?.mode === "manual_locked" && focus.locked_camera_id !== null;
}

// ---------------------------------------------------------------
// Demo overlays hook (kept for legacy demo dataset endpoint)
// ---------------------------------------------------------------
function useDemoOverlays(
  accessToken: string,
  channels: RealtimeChannelSummary[],
) {
  const [overlays, setOverlays] = useState<Record<number, RealtimeOverlay>>({});
  const fetched = useRef<Set<number>>(new Set());

  useEffect(() => {
    const ids = channels
      .filter((c) => c.video_url !== null)
      .map((c) => c.camera_id);
    for (const id of ids) {
      if (fetched.current.has(id)) continue;
      fetched.current.add(id);
      try {
        fetch(
          `/api/v1/demo/cameras/${id}/overlay?source_ms_start=0&source_ms_end=999999`,
          {
            headers: {
              Authorization: `Bearer ${accessToken}`,
              Accept: "application/json",
            },
          },
        )
          .then((r) => (r.ok ? r.json() : null))
          .then((ov: RealtimeOverlay | null) => {
            if (ov && ov.frames) {
              setOverlays((prev) => ({ ...prev, [id]: ov }));
            }
          })
          .catch(() => {});
      } catch {
        // ignore
      }
    }
  }, [accessToken, channels]);

  return overlays;
}

// ---------------------------------------------------------------
// Plain MP4 video (falls back to <video> when `video_url` present)
// ---------------------------------------------------------------
function DirectMp4Video({
  videoUrl,
  className,
  onPlaybackStateChange,
  muted = true,
  ariaLabel,
}: {
  videoUrl: string | null;
  className?: string;
  onPlaybackStateChange?: (state: HlsPlaybackState | null) => void;
  muted?: boolean;
  ariaLabel?: string;
}) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [src, setSrc] = useState<string | null>(null);

  useEffect(() => {
    setSrc(videoUrl ?? null);
  }, [videoUrl]);

  useEffect(() => {
    const v = videoRef.current;
    if (!v || !src) return;
    const emit = () => {
      onPlaybackStateChange?.({
        currentTimeSeconds: v.currentTime,
        durationSeconds:
          Number.isFinite(v.duration) && v.duration > 0 ? v.duration : null,
        videoWidth: v.videoWidth > 0 ? v.videoWidth : null,
        videoHeight: v.videoHeight > 0 ? v.videoHeight : null,
      });
    };
    v.addEventListener("timeupdate", emit);
    v.addEventListener("loadedmetadata", emit);
    return () => {
      v.removeEventListener("timeupdate", emit);
      v.removeEventListener("loadedmetadata", emit);
    };
  }, [src, onPlaybackStateChange]);

  if (!src) {
    return <video ref={videoRef} className={className} aria-label={ariaLabel} />;
  }
  return (
    <video
      ref={videoRef}
      aria-label={ariaLabel}
      autoPlay
      className={className}
      loop
      muted={muted}
      playsInline
      src={src}
    />
  );
}

// ---------------------------------------------------------------
// Channel icon cell (left column)
// ---------------------------------------------------------------
type ChannelIconCellProps = {
  channel: RealtimeChannelSummary;
  hotkey: string;
  isActive: boolean;
  onSelect: (cameraId: number) => void;
  disabled?: boolean;
  overlay: RealtimeOverlay | null;
  mediaDescriptor: RealtimeMediaDescriptor | null;
  onPlaybackStateChange: (id: number, state: HlsPlaybackState | null) => void;
  playbackState: HlsPlaybackState | null;
};

function ChannelIconCell({
  channel,
  hotkey,
  isActive,
  onSelect,
  disabled,
  overlay,
  mediaDescriptor,
  onPlaybackStateChange,
  playbackState,
}: ChannelIconCellProps) {
  const streamTone = mapStreamStateToSeg(channel.stream_status);
  const recTone = mapRecordingHealthToSeg(channel.recording_health);
  const analTone = mapAnalysisStateToSeg(channel.analysis_state);
  const frame = pickOverlayFrame(overlay, playbackState, mediaDescriptor);

  return (
    <button
      type="button"
      className={styles.iconCell}
      data-active={isActive}
      onClick={() => onSelect(channel.camera_id)}
      disabled={disabled}
      title={`${channel.display_name} · ${hotkey}`}
    >
      {channel.video_url ? (
        <DirectMp4Video
          videoUrl={channel.video_url}
          className={styles.iconThumb}
          ariaLabel={`Thumbnail ${channel.display_name}`}
          onPlaybackStateChange={(s) =>
            onPlaybackStateChange(channel.camera_id, s)
          }
        />
      ) : (
        <HlsVideo
          aria-label={`Thumbnail ${channel.display_name}`}
          autoPlay
          className={styles.iconThumb}
          media={mediaDescriptor}
          muted
          onPlaybackStateChange={(s) =>
            onPlaybackStateChange(channel.camera_id, s)
          }
          playsInline
        />
      )}
      {overlay && frame ? (
        <RealtimeOverlayLayer
          ariaLabel={`Thumbnail overlay ${channel.display_name}`}
          className={styles.stripOverlay}
          frameTimestampMs={parseTimestampMs(frame.absolute_timestamp)}
          frameWidth={overlay.frame_width ?? playbackState?.videoWidth}
          frameHeight={overlay.frame_height ?? playbackState?.videoHeight}
          overlay={overlay}
        />
      ) : null}

      <span className={styles.iconKbd}>{hotkey}</span>
      <span className={styles.iconHealthCluster} aria-hidden>
        <span className={styles.iconHealthDot} data-tone={streamTone} />
        <span className={styles.iconHealthDot} data-tone={recTone} />
        <span className={styles.iconHealthDot} data-tone={analTone} />
      </span>
      {channel.alert_count > 0 ? (
        <span className={styles.iconAlertBadge}>{channel.alert_count}</span>
      ) : null}
      <span className={styles.iconName}>{channel.display_name}</span>
    </button>
  );
}

// ---------------------------------------------------------------
// Page
// ---------------------------------------------------------------
export function RealtimePage({ accessToken }: RealtimePageProps) {
  const {
    activeCameraId,
    dashboard,
    dashboardError,
    focusError,
    focusNotice,
    isDashboardLoading,
    isFocusUpdating,
    isSocketStale,
    isStaleSurfaceVisible,
    overlayUpdateSignal,
    setFocusNotice,
    socketError,
    submitFocusUpdate,
  } = useRealtimeDashboard(accessToken);

  const channels = dashboard?.channels ?? [];
  const publicationPolicy = dashboard?.publication_policy ?? null;

  const liveCameraIds = useMemo(() => {
    return [
      ...new Set(
        (dashboard?.media ?? [])
          .filter((m) => m.status === "ready")
          .map((m) => m.camera_id),
      ),
    ];
  }, [dashboard?.media]);

  const {
    overlayErrorsByCameraId,
    overlayLoadingByCameraId,
    overlaysByCameraId: realtimeOverlaysByCameraId,
  } = useRealtimeOverlayStore({
    accessToken,
    dashboard,
    liveCameraIds,
    overlayUpdateSignal,
  });

  const demoOverlaysByCameraId = useDemoOverlays(accessToken, channels);
  const overlaysByCameraId = useMemo(
    () => ({ ...demoOverlaysByCameraId, ...realtimeOverlaysByCameraId }),
    [demoOverlaysByCameraId, realtimeOverlaysByCameraId],
  );

  const [playbackStateByCameraId, setPlaybackStateByCameraId] = useState<
    Record<number, HlsPlaybackState | null>
  >({});
  const [isEventDrawerOpen, setIsEventDrawerOpen] = useState(false);
  const [isOverlayVisible, setIsOverlayVisible] = useState(true);
  const [isPaused, setIsPaused] = useState(false);
  const [isMuted, setIsMuted] = useState(true);
  const [showOverlayDebug, setShowOverlayDebug] = useState(false);
  const [highlightedTrackId, setHighlightedTrackId] = useState<number | null>(
    null,
  );
  const [focusedEventId, setFocusedEventId] = useState<string | null>(null);
  const [mediaFailures, setMediaFailures] = useState<Record<string, true>>({});
  const surfaceRef = useRef<HTMLDivElement>(null);

  const handlePlaybackStateChange = useCallback(
    (cameraId: number, state: HlsPlaybackState | null) => {
      setPlaybackStateByCameraId((prev) => {
        const existing = prev[cameraId] ?? null;
        if (
          existing?.currentTimeSeconds === state?.currentTimeSeconds &&
          existing?.durationSeconds === state?.durationSeconds
        ) {
          return prev;
        }
        return { ...prev, [cameraId]: state };
      });
    },
    [],
  );

  const handlePromoteCamera = useCallback(
    (cameraId: number) => {
      void submitFocusUpdate({
        auto_follow_enabled: true,
        camera_id: cameraId,
        mode: "manual_with_auto_follow",
      });
    },
    [submitFocusUpdate],
  );

  const handleLockMainChannel = useCallback(() => {
    if (activeCameraId === null) return;
    void submitFocusUpdate({
      auto_follow_enabled: false,
      camera_id: activeCameraId,
      mode: "manual_locked",
    });
  }, [activeCameraId, submitFocusUpdate]);

  const handleResumeAutoFollow = useCallback(() => {
    if (activeCameraId === null) return;
    void submitFocusUpdate({
      auto_follow_enabled: true,
      mode: "auto_follow",
    });
  }, [activeCameraId, submitFocusUpdate]);

  const handleManualFollow = useCallback(() => {
    if (activeCameraId === null) return;
    void submitFocusUpdate({
      auto_follow_enabled: true,
      camera_id: activeCameraId,
      mode: "manual_with_auto_follow",
    });
  }, [activeCameraId, submitFocusUpdate]);

  const markMediaFailure = useCallback(
    (cameraId: number | null, profile: "primary" | "tile") => {
      if (cameraId == null) return;
      const key = `${cameraId}:${profile}`;
      setMediaFailures((prev) =>
        prev[key] ? prev : { ...prev, [key]: true },
      );
    },
    [],
  );

  const clearMediaFailure = useCallback(
    (cameraId: number | null, profile: "primary" | "tile") => {
      if (cameraId == null) return;
      const key = `${cameraId}:${profile}`;
      setMediaFailures((prev) => {
        if (!prev[key]) return prev;
        const next = { ...prev };
        delete next[key];
        return next;
      });
    },
    [],
  );

  // ── Keyboard shortcuts ──────────────────────────────────
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.isContentEditable)
      ) {
        return;
      }
      const k = e.key.toUpperCase();

      // Channel hotkeys
      const idx = CHANNEL_HOTKEYS.indexOf(k);
      if (idx !== -1 && channels[idx]) {
        e.preventDefault();
        handlePromoteCamera(channels[idx].camera_id);
        return;
      }

      if (e.key === " ") {
        e.preventDefault();
        setIsOverlayVisible((v) => !v);
        return;
      }
      if (k === "F") {
        e.preventDefault();
        handleManualFollow();
        return;
      }
      if (k === "L") {
        e.preventDefault();
        handleLockMainChannel();
        return;
      }
      if (k === "A") {
        e.preventDefault();
        handleResumeAutoFollow();
        return;
      }
      if (k === "B") {
        e.preventDefault();
        setIsEventDrawerOpen((v) => !v);
        return;
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [
    channels,
    handleLockMainChannel,
    handleManualFollow,
    handlePromoteCamera,
    handleResumeAutoFollow,
  ]);

  // ── Active-channel derived data ─────────────────────────
  const activeChannel = findChannel(channels, activeCameraId);
  const primaryMedia = findMedia(
    dashboard?.media ?? [],
    activeCameraId,
    "primary",
  );
  const activeOverlay =
    activeCameraId === null
      ? null
      : overlaysByCameraId[activeCameraId] ?? null;
  const activePlaybackState =
    activeCameraId === null
      ? null
      : playbackStateByCameraId[activeCameraId] ?? null;

  const activeOverlayError =
    activeCameraId === null
      ? null
      : overlayErrorsByCameraId[activeCameraId] ?? null;
  const activeOverlayStatus = activeChannel?.overlay_status ?? "no_active_result_version";
  const hasDemoOverlay =
    activeCameraId !== null &&
    demoOverlaysByCameraId[activeCameraId] !== undefined;
  const effectiveOverlay =
    activeOverlayStatus === "ready" || hasDemoOverlay ? activeOverlay : null;
  const effectiveFrame = pickOverlayFrame(
    effectiveOverlay,
    activePlaybackState,
    primaryMedia,
  );

  const effectiveTrackCount = effectiveFrame?.tracks.length ?? 0;
  const effectiveDetectionCount = effectiveFrame?.detections.length ?? 0;
  const eventCount = activeChannel?.latest_event_count ?? 0;
  const alignmentWarnings = effectiveOverlay?.alignment_warning_count_total ?? 0;

  const activeKey =
    activeMediaFailureKey(primaryMedia, activeCameraId) ?? "";
  const isActiveMediaDegraded =
    activeKey !== "" && mediaFailures[activeKey] === true;

  // Border tone of video surface
  const borderTone = surfaceBorderTone({
    isStale: isStaleSurfaceVisible,
    isDegraded: isActiveMediaDegraded || activeChannel?.analysis_state === "video_only_degraded",
    analysisState: activeChannel?.analysis_state ?? null,
    alertCount: activeChannel?.alert_count ?? 0,
  });

  // ── Status tag (top-left of video) ──────────────────────
  let statusTag: {
    tone: "success" | "warning" | "danger" | "info" | "muted";
    label: string;
    tooltip: string;
  } | null = null;
  if (activeChannel) {
    if (activeChannel.analysis_state === "video_only_degraded") {
      statusTag = {
        tone: "warning",
        label: "仅视频",
        tooltip: activeChannel.overlay_status_reason ?? "仅视频播放降级",
      };
    } else if (activeChannel.analysis_state === "starting_analysis") {
      statusTag = {
        tone: "info",
        label: "启动中",
        tooltip: activeChannel.overlay_status_reason ?? "分析启动中",
      };
    } else if (isActiveMediaDegraded) {
      statusTag = {
        tone: "danger",
        label: "播放降级",
        tooltip: "当前通道播放降级，其他通道仍在直播",
      };
    } else if (activeOverlayError) {
      statusTag = {
        tone: "warning",
        label: "叠加延迟",
        tooltip: `刷新叠加层失败：${activeOverlayError}`,
      };
    } else if (activeOverlayStatus !== "ready" && !hasDemoOverlay) {
      statusTag = {
        tone: "muted",
        label: "无叠加",
        tooltip: activeChannel.overlay_status_reason ?? "当前没有叠加层数据",
      };
    }
  }

  // ── Feed timeline option (24h event density by minute) ──
  const events = dashboard?.events ?? [];
  const timelineOption = useMemo(() => buildTimelineOption(events), [events]);

  // ── Empty state ─────────────────────────────────────────
  if (!isDashboardLoading && channels.length === 0) {
    return (
      <section className={styles.page}>
        <PageHeader
          eyebrow="实时监控"
          title="监控中心"
          description="14 路实时分析"
        />
        <div className={styles.empty}>
          <EmptyState
            icon={<Video size={32} strokeWidth={1.5} />}
            title="暂无可用通道"
            hint="前往设备页启用摄像头后返回此处"
          />
        </div>
      </section>
    );
  }

  // ── Render ──────────────────────────────────────────────
  return (
    <section className={styles.page}>
      <PageHeader
        eyebrow="实时监控"
        title="监控中心"
        actions={
          <div style={{ display: "inline-flex", gap: 8, alignItems: "center" }}>
            <PolicyShield policy={mapPolicy(publicationPolicy)} />
            <StatusDot
              tone={isSocketStale ? "warning" : "success"}
              size="sm"
              label={isSocketStale ? "连接过期" : "连接正常"}
            />
          </div>
        }
      />

      {dashboardError ? (
        <div className={styles.alertBanner} role="alert">
          加载失败：{dashboardError}
        </div>
      ) : null}
      {socketError ? (
        <div className={styles.alertBanner} role="alert">
          实时连接已断开：{socketError}
        </div>
      ) : null}
      {focusError ? (
        <div className={styles.alertBanner} role="alert">
          聚焦更新失败：{focusError}
        </div>
      ) : null}

      <div className={styles.grid}>
        {/* ── Left: channel icon grid ── */}
        <div
          className={styles.icons}
          role="region"
          aria-label="Channel icon grid"
        >
          {channels.map((channel, index) => {
            const hotkey = CHANNEL_HOTKEYS[index] ?? "";
            const isActive = channel.camera_id === activeCameraId;
            const tileMedia = findMedia(
              dashboard?.media ?? [],
              channel.camera_id,
              "tile",
            );
            const primaryM = findMedia(
              dashboard?.media ?? [],
              channel.camera_id,
              "primary",
            );
            const mediaDescriptor = isActive ? primaryM : tileMedia;
            const channelOverlay =
              overlaysByCameraId[channel.camera_id] ?? null;
            const playback =
              playbackStateByCameraId[channel.camera_id] ?? null;
            return (
              <ChannelIconCell
                key={channel.camera_id}
                channel={channel}
                hotkey={hotkey}
                isActive={isActive}
                onSelect={handlePromoteCamera}
                disabled={isFocusUpdating}
                overlay={channelOverlay}
                mediaDescriptor={mediaDescriptor}
                onPlaybackStateChange={handlePlaybackStateChange}
                playbackState={playback}
              />
            );
          })}
        </div>

        {/* ── Center: primary stage ── */}
        <div
          className={styles.stage}
          role="region"
          aria-label="Primary analysis stage"
        >
          {/* header */}
          <div className={styles.stageHeader}>
            <span className={styles.stageHeaderName}>
              {activeChannel?.display_name ?? "—"}
            </span>
            <span className={styles.stageHeaderMid}>
              <FocusModePill mode={mapFocusMode(dashboard?.focus)} compact />
              <HealthTrafficLight
                stream={mapStreamStateToSeg(activeChannel?.stream_status)}
                recording={mapRecordingHealthToSeg(activeChannel?.recording_health)}
                analysis={mapAnalysisStateToSeg(activeChannel?.analysis_state)}
              />
            </span>

            {/* focus-mode trio (icon-only) */}
            <span className={styles.iconBtnRow}>
              <Tooltip label="手动锁定 (L)">
                <button
                  type="button"
                  className={styles.iconBtn}
                  data-active={dashboard?.focus.mode === "manual_locked"}
                  onClick={handleLockMainChannel}
                  disabled={activeCameraId === null || isFocusUpdating}
                  aria-label="手动锁定"
                >
                  <Lock size={14} strokeWidth={2} />
                </button>
              </Tooltip>
              <Tooltip label="手动聚焦 · 自动跟随 (F)">
                <button
                  type="button"
                  className={styles.iconBtn}
                  data-active={
                    dashboard?.focus.mode === "manual_with_auto_follow"
                  }
                  onClick={handleManualFollow}
                  disabled={activeCameraId === null || isFocusUpdating}
                  aria-label="手动跟随"
                >
                  <Target size={14} strokeWidth={2} />
                </button>
              </Tooltip>
              <Tooltip label="自动跟随 (A)">
                <button
                  type="button"
                  className={styles.iconBtn}
                  data-active={dashboard?.focus.mode === "auto_follow"}
                  onClick={handleResumeAutoFollow}
                  disabled={activeCameraId === null || isFocusUpdating}
                  aria-label="自动跟随"
                >
                  <Repeat size={14} strokeWidth={2} />
                </button>
              </Tooltip>
            </span>

            {/* right: pause/debug/mute/fullscreen */}
            <span className={styles.stageHeaderActions}>
              <Tooltip label={isPaused ? "继续" : "暂停"}>
                <button
                  type="button"
                  className={styles.iconBtn}
                  onClick={() => setIsPaused((v) => !v)}
                  aria-label={isPaused ? "继续播放" : "暂停播放"}
                >
                  {isPaused ? (
                    <Play size={14} strokeWidth={2} />
                  ) : (
                    <Pause size={14} strokeWidth={2} />
                  )}
                </button>
              </Tooltip>
              <Tooltip label="叠加调试">
                <button
                  type="button"
                  className={styles.iconBtn}
                  data-active={showOverlayDebug}
                  onClick={() => setShowOverlayDebug((v) => !v)}
                  aria-label="叠加调试"
                >
                  <Square size={14} strokeWidth={2} />
                </button>
              </Tooltip>
              <Tooltip label={isMuted ? "取消静音" : "静音"}>
                <button
                  type="button"
                  className={styles.iconBtn}
                  onClick={() => setIsMuted((v) => !v)}
                  aria-label={isMuted ? "取消静音" : "静音"}
                >
                  {isMuted ? (
                    <VolumeX size={14} strokeWidth={2} />
                  ) : (
                    <Volume2 size={14} strokeWidth={2} />
                  )}
                </button>
              </Tooltip>
              <Tooltip label="全屏">
                <button
                  type="button"
                  className={styles.iconBtn}
                  onClick={() => {
                    const el = surfaceRef.current;
                    if (el && document.fullscreenEnabled) {
                      void el.requestFullscreen?.();
                    }
                  }}
                  aria-label="全屏"
                >
                  <Expand size={14} strokeWidth={2} />
                </button>
              </Tooltip>
            </span>
          </div>

          {/* video surface */}
          <div
            ref={surfaceRef}
            className={styles.surface}
            data-tone={borderTone}
          >
            {activeChannel?.video_url ? (
              <DirectMp4Video
                ariaLabel="Primary analysis video"
                className={styles.video}
                videoUrl={activeChannel.video_url}
                muted={isMuted}
                onPlaybackStateChange={(s) => {
                  if (activeCameraId === null) return;
                  handlePlaybackStateChange(activeCameraId, s);
                }}
              />
            ) : (
              <HlsVideo
                aria-label="Primary analysis video"
                autoPlay
                className={styles.video}
                media={primaryMedia}
                muted={isMuted}
                onPlaybackStateChange={(s) => {
                  if (activeCameraId === null) return;
                  handlePlaybackStateChange(activeCameraId, s);
                }}
                onError={() => {
                  markMediaFailure(
                    primaryMedia?.camera_id ?? activeCameraId,
                    primaryMedia?.profile ?? "tile",
                  );
                }}
                onLoadedData={() => {
                  clearMediaFailure(
                    primaryMedia?.camera_id ?? activeCameraId,
                    primaryMedia?.profile ?? "tile",
                  );
                }}
                playsInline
              />
            )}
            {isOverlayVisible && effectiveOverlay ? (
              <RealtimeOverlayLayer
                ariaLabel="Primary overlay layer"
                className={styles.overlay}
                frameTimestampMs={
                  effectiveFrame
                    ? parseTimestampMs(effectiveFrame.absolute_timestamp)
                    : null
                }
                frameWidth={
                  effectiveOverlay.frame_width ??
                  activePlaybackState?.videoWidth
                }
                frameHeight={
                  effectiveOverlay.frame_height ??
                  activePlaybackState?.videoHeight
                }
                overlay={effectiveOverlay}
              />
            ) : null}

            {statusTag ? (
              <Tooltip label={statusTag.tooltip}>
                <span className={styles.surfaceStatusTag}>
                  <StatusDot tone={statusTag.tone} size="sm" />
                  {statusTag.label}
                </span>
              </Tooltip>
            ) : null}

            {activeChannel == null ? (
              <div className={styles.surfaceEmpty}>等待通道聚焦</div>
            ) : null}
          </div>

          {/* HUD */}
          <div className={styles.hud}>
            <Tooltip label="检测数">
              <span className={styles.hudItem}>
                <Donut
                  size={24}
                  thickness={3}
                  value={Math.min(effectiveDetectionCount / 20, 1)}
                />
                <span className={styles.hudItemValue}>
                  {effectiveDetectionCount}
                </span>
                <span>检</span>
              </span>
            </Tooltip>
            <Tooltip label="轨迹数">
              <span className={styles.hudItem}>
                <Donut
                  size={24}
                  thickness={3}
                  value={Math.min(effectiveTrackCount / 20, 1)}
                  color="var(--c-chart-3)"
                />
                <span className={styles.hudItemValue}>
                  {effectiveTrackCount}
                </span>
                <span>轨</span>
              </span>
            </Tooltip>
            <Tooltip label="事件数">
              <span className={styles.hudItem}>
                <Donut
                  size={24}
                  thickness={3}
                  value={Math.min(eventCount / 10, 1)}
                  color="var(--c-chart-4)"
                />
                <span className={styles.hudItemValue}>{eventCount}</span>
                <span>事</span>
              </span>
            </Tooltip>
            <Tooltip label="对齐警告">
              <span className={styles.hudItem}>
                <Donut
                  size={24}
                  thickness={3}
                  value={Math.min(alignmentWarnings / 10, 1)}
                  color="var(--c-chart-5)"
                />
                <span className={styles.hudItemValue}>
                  {alignmentWarnings}
                </span>
                <span>警</span>
              </span>
            </Tooltip>
            <PhaseBar
              overlay={effectiveOverlay}
              playbackState={activePlaybackState}
              media={primaryMedia}
            />
          </div>

          {/* Secondary strip */}
          <div className={styles.strip}>
            {channels
              .filter((c) => c.camera_id !== activeCameraId)
              .map((channel) => {
                const tileMedia = findMedia(
                  dashboard?.media ?? [],
                  channel.camera_id,
                  "tile",
                );
                const hasDirect = !!channel.video_url;
                const isTileLive = hasDirect || tileMedia?.status === "ready";
                const tileKey = `${channel.camera_id}:tile`;
                const isTileDegraded =
                  isTileLive && mediaFailures[tileKey] === true;
                const isReady = channel.overlay_status === "ready";
                const hasDemo =
                  demoOverlaysByCameraId[channel.camera_id] !== undefined;
                const overlay =
                  overlaysByCameraId[channel.camera_id] ?? null;
                const effOverlay = isReady || hasDemo ? overlay : null;
                const effFrame = pickOverlayFrame(
                  effOverlay,
                  playbackStateByCameraId[channel.camera_id] ?? null,
                  tileMedia,
                );

                const streamTone = mapStreamStateToSeg(channel.stream_status);
                const recTone = mapRecordingHealthToSeg(channel.recording_health);
                const analTone = mapAnalysisStateToSeg(channel.analysis_state);

                return (
                  <button
                    key={channel.camera_id}
                    type="button"
                    aria-label={`Promote ${channel.display_name}`}
                    className={styles.stripTile}
                    disabled={isFocusUpdating}
                    onClick={() => handlePromoteCamera(channel.camera_id)}
                    data-tone={isTileDegraded ? "danger" : undefined}
                  >
                    {channel.video_url ? (
                      <DirectMp4Video
                        ariaLabel={`Secondary channel video ${channel.display_name}`}
                        className={styles.stripVideo}
                        videoUrl={channel.video_url}
                        onPlaybackStateChange={(s) =>
                          handlePlaybackStateChange(channel.camera_id, s)
                        }
                      />
                    ) : (
                      <HlsVideo
                        aria-label={`Secondary channel video ${channel.display_name}`}
                        autoPlay
                        className={styles.stripVideo}
                        enabled={isTileLive}
                        media={tileMedia}
                        muted
                        onPlaybackStateChange={(s) =>
                          handlePlaybackStateChange(channel.camera_id, s)
                        }
                        onError={() =>
                          markMediaFailure(channel.camera_id, "tile")
                        }
                        onLoadedData={() =>
                          clearMediaFailure(channel.camera_id, "tile")
                        }
                        playsInline
                      />
                    )}
                    {effOverlay && effFrame ? (
                      <RealtimeOverlayLayer
                        ariaLabel={`Secondary overlay layer ${channel.display_name}`}
                        className={styles.stripOverlay}
                        frameTimestampMs={parseTimestampMs(
                          effFrame.absolute_timestamp,
                        )}
                        frameWidth={effOverlay.frame_width}
                        frameHeight={effOverlay.frame_height}
                        overlay={effOverlay}
                      />
                    ) : null}
                    {channel.alert_count > 0 ? (
                      <span className={styles.stripAlert}>
                        {channel.alert_count}
                      </span>
                    ) : null}
                    <span className={styles.stripHealth} aria-hidden>
                      <span
                        className={styles.iconHealthDot}
                        data-tone={streamTone}
                      />
                      <span
                        className={styles.iconHealthDot}
                        data-tone={recTone}
                      />
                      <span
                        className={styles.iconHealthDot}
                        data-tone={analTone}
                      />
                    </span>
                  </button>
                );
              })}
          </div>
        </div>

        {/* ── Right: event feed ── */}
        <aside
          className={styles.feed}
          role="region"
          aria-label="Realtime event feed"
        >
          <div className={styles.feedHead}>
            <span className={styles.feedHeadTitle}>事件流</span>
            <span className={styles.feedKbd}>
              <KbdHint>Space</KbdHint>
              <KbdHint>F</KbdHint>
              <KbdHint>L</KbdHint>
              <KbdHint>A</KbdHint>
              <KbdHint>B</KbdHint>
            </span>
          </div>

          <EChart
            option={timelineOption}
            height={56}
            className={styles.feedTimeline}
          />

          {focusNotice ? (
            <p
              className={styles.notice}
              role="status"
              onClick={() => setFocusNotice(null)}
            >
              {focusNotice}
            </p>
          ) : null}

          <ol className={styles.feedList}>
            {events.length === 0 ? (
              <EmptyState
                icon={<Video size={20} strokeWidth={1.5} />}
                title="暂无事件"
                hint="新事件将在此处实时显示"
              />
            ) : null}
            {events.map((event) => {
              const eventChannel = findChannel(channels, event.camera_id);
              const chipColor =
                eventChannel && event.camera_id != null
                  ? TILE_CAMERA_DOT_PALETTE[
                      channels.findIndex((c) => c.camera_id === event.camera_id) %
                        TILE_CAMERA_DOT_PALETTE.length
                    ]
                  : "var(--c-neutral)";
              const severityTone =
                event.severity === "critical"
                  ? "danger"
                  : event.severity === "warning"
                    ? "warning"
                    : "info";
              const isSelected = focusedEventId === event.event_id;

              return (
                <li key={event.event_id}>
                  <button
                    type="button"
                    className={styles.feedItem}
                    data-active={isSelected}
                    disabled={isFocusUpdating || event.camera_id === null}
                    onClick={() => {
                      if (event.camera_id === null) return;
                      if (isManualLockActive(dashboard?.focus)) {
                        setFocusNotice(
                          "手动锁定已激活，请先恢复自动跟随再从事件流中聚焦。",
                        );
                        return;
                      }
                      setFocusedEventId(event.event_id);
                      setHighlightedTrackId(null);
                      void submitFocusUpdate({
                        auto_follow_enabled: true,
                        camera_id: event.camera_id,
                        mode: "manual_with_auto_follow",
                      });
                    }}
                  >
                    <EventTypeChip type={event.event_type} variant="icon-only" />
                    <Badge
                      tone={severityTone as BadgeTone}
                      variant="soft"
                      title={`severity ${event.severity}`}
                    >
                      {event.severity === "critical"
                        ? "严重"
                        : event.severity === "warning"
                          ? "警告"
                          : "提示"}
                    </Badge>
                    <span
                      className={styles.camChip}
                      style={{ backgroundColor: chipColor }}
                      aria-hidden
                    />
                    <span className={styles.feedItemTitle}>
                      <span className={styles.feedItemHeadline}>
                        {event.title}
                      </span>
                      <span className={styles.feedItemMeta}>
                        {eventChannel?.display_name ?? "平台"}
                        {" · "}
                        <RelativeTime value={event.occurred_at} />
                      </span>
                    </span>
                  </button>
                </li>
              );
            })}
          </ol>
        </aside>
      </div>

      {/* Small indicators for highlighted track / overlay debug are silent */}
      <span className={styles.srOnly} aria-hidden>
        {highlightedTrackId ? `track-${highlightedTrackId}` : null}
        {showOverlayDebug ? " overlay-debug" : null}
        {isPaused ? " paused" : null}
        {isEventDrawerOpen ? " drawer-open" : null}
      </span>
    </section>
  );
}

// ---------------------------------------------------------------
// Helpers colocated after component for readability
// ---------------------------------------------------------------
type BadgeTone =
  | "neutral"
  | "primary"
  | "success"
  | "warning"
  | "danger"
  | "info";

function activeMediaFailureKey(
  primaryMedia: RealtimeMediaDescriptor | null,
  activeCameraId: number | null,
) {
  if (primaryMedia) {
    return `${primaryMedia.camera_id}:${primaryMedia.profile}`;
  }
  if (activeCameraId !== null) {
    return `${activeCameraId}:tile`;
  }
  return null;
}

type PhaseBarProps = {
  overlay: RealtimeOverlay | null;
  playbackState: HlsPlaybackState | null | undefined;
  media: RealtimeMediaDescriptor | null;
};

function PhaseBar({ overlay, playbackState, media }: PhaseBarProps): ReactNode {
  // Offset = abs(video current time vs. nearest overlay frame source_timestamp_ms)
  const frame = pickOverlayFrame(overlay, playbackState, media);
  const cur = playbackState?.currentTimeSeconds ?? null;
  let offsetMs = 0;
  if (cur !== null && frame?.source_timestamp_ms != null) {
    offsetMs = Math.abs(cur * 1_000 - frame.source_timestamp_ms);
  } else if (cur !== null && frame) {
    const latestEnd = parseTimestampMs(media?.latest_segment_end);
    const frameMs = parseTimestampMs(frame.absolute_timestamp);
    if (latestEnd !== null && frameMs !== null) {
      offsetMs = Math.abs(latestEnd - frameMs);
    }
  }
  // Bar width = 1 - min(offset/2000, 1): closer to 100% is better alignment
  const alignment = 1 - Math.min(offsetMs / 2_000, 1);
  const tone = offsetMs > 800 ? "warn" : undefined;

  return (
    <Tooltip label={`相位偏差 ${offsetMs.toFixed(0)}ms`}>
      <span
        className={styles.phaseBar}
        aria-label="overlay phase alignment"
      >
        <span
          className={styles.phaseFill}
          data-tone={tone}
          style={{ width: `${Math.round(alignment * 100)}%` }}
        />
      </span>
    </Tooltip>
  );
}

function buildTimelineOption(events: RealtimeEvent[]) {
  // 24 buckets, one per hour
  const now = Date.now();
  const buckets = new Array<number>(24).fill(0);
  const axis = new Array<string>(24);
  for (let i = 0; i < 24; i++) {
    const hourStart = new Date(now - (23 - i) * 3_600_000);
    hourStart.setMinutes(0, 0, 0);
    axis[i] = `${String(hourStart.getHours()).padStart(2, "0")}:00`;
  }
  const twentyFourHoursAgo = now - 24 * 3_600_000;
  for (const evt of events) {
    const ms = parseTimestampMs(evt.occurred_at);
    if (ms === null || ms < twentyFourHoursAgo) continue;
    const bucketIndex = Math.floor((ms - twentyFourHoursAgo) / 3_600_000);
    if (bucketIndex >= 0 && bucketIndex < 24) buckets[bucketIndex] += 1;
  }
  return {
    grid: { top: 4, right: 4, bottom: 16, left: 4 },
    xAxis: {
      type: "category",
      data: axis,
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: {
        fontSize: 9,
        color: "var(--c-text-4)",
        interval: 5,
      },
    },
    yAxis: {
      type: "value",
      show: false,
    },
    series: [
      {
        type: "bar",
        data: buckets,
        barWidth: "70%",
        itemStyle: { color: "var(--c-primary-soft)" },
        emphasis: { itemStyle: { color: "var(--c-primary)" } },
      },
    ],
    tooltip: {
      trigger: "axis",
      confine: true,
      formatter: (params: unknown) => {
        const list = params as Array<{ name: string; value: number }>;
        const it = list[0];
        return it ? `${it.name} · ${it.value} 事件` : "";
      },
    },
  };
}
