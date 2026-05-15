import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { Video } from "lucide-react";

import { HlsVideo } from "../realtime/HlsVideo";
import type { HlsPlaybackState } from "../realtime/HlsVideo";
import { RealtimeOverlayLayer } from "../realtime/RealtimeOverlayLayer";
import { useRealtimeDashboard } from "../realtime/useRealtimeDashboard";
import { useRealtimeOverlayStore } from "../realtime/useRealtimeOverlayStore";
import type {
  RealtimeAnalysisState,
  RealtimeChannelSummary,
  RealtimeMediaDescriptor,
  RealtimeOverlay,
  RealtimePublicationPolicy,
} from "../realtime/types";

import {
  Badge,
  Donut,
  EmptyState,
  EventTypeChip,
  HealthTrafficLight,
  PageHeader,
  PolicyShield,
  RelativeTime,
  StatusDot,
  Tooltip,
  getEventTypeMeta,
} from "../ui";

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

// ---------------------------------------------------------------
// Demo overlays hook (kept for legacy demo dataset endpoint)
// ---------------------------------------------------------------
function useDemoOverlays(
  accessToken: string,
  activeCameraId: number | null,
  channels: RealtimeChannelSummary[],
) {
  const [overlays, setOverlays] = useState<Record<number, RealtimeOverlay>>({});
  const fetched = useRef<Set<number>>(new Set());

  useEffect(() => {
    if (activeCameraId === null || fetched.current.has(activeCameraId)) {
      return;
    }

    const activeChannel = channels.find(
      (channel) => channel.camera_id === activeCameraId,
    );

    if (activeChannel?.video_url == null) {
      return;
    }

    fetched.current.add(activeCameraId);
    try {
      fetch(
        `/api/v1/demo/cameras/${activeCameraId}/overlay?source_ms_start=0&source_ms_end=999999`,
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
            setOverlays((prev) => ({ ...prev, [activeCameraId]: ov }));
          }
        })
        .catch(() => {});
    } catch {
      // ignore
    }
  }, [accessToken, activeCameraId, channels]);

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
    if (!v || !src || !onPlaybackStateChange) return;
    const emit = () => {
      onPlaybackStateChange({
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
    if (activeCameraId === null) {
      return [];
    }

    const activeChannelHasDirectVideo = channels.some(
      (channel) =>
        channel.camera_id === activeCameraId && channel.video_url !== null,
    );

    if (activeChannelHasDirectVideo) {
      return [];
    }

    const hasReadyActiveMedia = (dashboard?.media ?? []).some(
      (media) => media.camera_id === activeCameraId && media.status === "ready",
    );

    return hasReadyActiveMedia ? [activeCameraId] : [];
  }, [activeCameraId, channels, dashboard?.media]);

  const {
    overlayErrorsByCameraId,
    overlaysByCameraId: realtimeOverlaysByCameraId,
  } = useRealtimeOverlayStore({
    accessToken,
    dashboard,
    liveCameraIds,
    overlayUpdateSignal,
  });

  const demoOverlaysByCameraId = useDemoOverlays(
    accessToken,
    activeCameraId,
    channels,
  );
  const overlaysByCameraId = useMemo(
    () => ({ ...realtimeOverlaysByCameraId, ...demoOverlaysByCameraId }),
    [demoOverlaysByCameraId, realtimeOverlaysByCameraId],
  );

  const [playbackStateByCameraId, setPlaybackStateByCameraId] = useState<
    Record<number, HlsPlaybackState | null>
  >({});
  const [focusedEventId, setFocusedEventId] = useState<string | null>(null);
  const [mediaFailures, setMediaFailures] = useState<Record<string, true>>({});

  const handlePlaybackStateChange = (
    cameraId: number,
    state: HlsPlaybackState | null,
  ) => {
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
  };

  const handlePromoteCamera = (cameraId: number) => {
    void submitFocusUpdate({
      auto_follow_enabled: true,
      camera_id: cameraId,
      mode: "manual_with_auto_follow",
    });
  };

  const markMediaFailure = (
    cameraId: number | null,
    profile: "primary" | "tile",
  ) => {
    if (cameraId == null) return;
    const key = `${cameraId}:${profile}`;
    setMediaFailures((prev) =>
      prev[key] ? prev : { ...prev, [key]: true },
    );
  };

  const clearMediaFailure = (
    cameraId: number | null,
    profile: "primary" | "tile",
  ) => {
    if (cameraId == null) return;
    const key = `${cameraId}:${profile}`;
    setMediaFailures((prev) => {
      if (!prev[key]) return prev;
      const next = { ...prev };
      delete next[key];
      return next;
    });
  };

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
  const rawDetectionCount = effectiveFrame?.detections.length ?? 0;
  const effectiveTargetCount =
    rawDetectionCount > 0 ? rawDetectionCount : effectiveTrackCount;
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

  const events = dashboard?.events ?? [];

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
              <HealthTrafficLight
                stream={mapStreamStateToSeg(activeChannel?.stream_status)}
                recording={mapRecordingHealthToSeg(activeChannel?.recording_health)}
                analysis={mapAnalysisStateToSeg(activeChannel?.analysis_state)}
              />
            </span>
          </div>

          {/* video surface */}
          <div
            className={styles.surface}
            data-tone={borderTone}
          >
            {activeChannel?.video_url ? (
              <DirectMp4Video
                ariaLabel="Primary analysis video"
                className={styles.video}
                videoUrl={activeChannel.video_url}
                muted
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
                muted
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
            {effectiveOverlay ? (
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
            <Tooltip label="当前帧目标数">
              <span className={styles.hudItem}>
                <Donut
                  size={24}
                  thickness={3}
                  value={Math.min(effectiveTargetCount / 20, 1)}
                />
                <span className={styles.hudItemValue}>
                  {effectiveTargetCount}
                </span>
                <span>目</span>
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

                return (
                  <button
                    key={channel.camera_id}
                    type="button"
                    aria-label={`Promote ${channel.display_name}`}
                    className={styles.stripTile}
                    disabled={isFocusUpdating}
                    onClick={() => handlePromoteCamera(channel.camera_id)}
                  >
                    {channel.video_url ? (
                      <DirectMp4Video
                        ariaLabel={`Secondary channel video ${channel.display_name}`}
                        className={styles.stripVideo}
                        videoUrl={channel.video_url}
                      />
                    ) : (
                      <HlsVideo
                        aria-label={`Secondary channel video ${channel.display_name}`}
                        autoPlay
                        className={styles.stripVideo}
                        enabled={isTileLive}
                        media={tileMedia}
                        muted
                        playsInline
                      />
                    )}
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
            <span className={styles.feedHeadTitle}>最近告警</span>
          </div>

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
                      setFocusedEventId(event.event_id);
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
                        {formatRealtimeEventTitle(event)}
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

const PLATFORM_EVENT_LABELS: Record<string, string> = {
  alignment_warning: "分析与录像时间存在偏差",
  device_offline: "设备离线",
  device_unhealthy: "设备状态异常",
  realtime_media_unavailable: "实时视频暂不可用",
  recorder_degraded: "录像质量异常",
  recorder_stale: "录像写入延迟",
  result_freshness_missing: "暂无分析结果",
  result_freshness_stale: "分析结果延迟",
  result_ingest_degraded: "分析结果写入异常",
};

function formatRealtimeEventTitle(event: { event_type: string; title: string }) {
  if (PLATFORM_EVENT_LABELS[event.event_type]) {
    return PLATFORM_EVENT_LABELS[event.event_type];
  }
  const meta = getEventTypeMeta(event.event_type);
  if (meta.label !== event.event_type) {
    return meta.label;
  }
  return event.title;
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
