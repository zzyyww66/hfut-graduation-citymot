import { useEffect, useRef, useState } from "react";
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
  RealtimeOverlayStatus,
  RealtimePublicationPolicy,
} from "../realtime/types";
import { findDemoDatasetChannel } from "../system/demoDatasetApi";

type RealtimePageProps = {
  accessToken: string;
};

const DETAIL_DRAWER_BREAKPOINT_PX = 900;

function formatStatusValue(value: string | null | undefined) {
  if (value === null || value === undefined || value === "") {
    return "不可用";
  }

  return value.replace(/[_-]+/g, " ");
}

function formatAnalysisStateLabel(value: RealtimeAnalysisState | null | undefined) {
  switch (value) {
    case "ready_with_overlay":
      return "叠加层就绪";
    case "starting_analysis":
      return "分析中";
    case "video_only_degraded":
      return "仅视频（降级）";
    case "stopped":
      return "已停止";
    default:
      return "不可用";
  }
}

function formatTimestamp(timestamp: string | null | undefined) {
  if (timestamp === null || timestamp === undefined) {
    return "不可用";
  }

  const parsed = Date.parse(timestamp);

  if (Number.isNaN(parsed)) {
    return timestamp;
  }

  return new Intl.DateTimeFormat(undefined, {
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    month: "short",
    second: "2-digit",
  }).format(parsed);
}

function parseTimestampMs(timestamp: string | null | undefined) {
  if (timestamp === null || timestamp === undefined) {
    return null;
  }

  const parsed = Date.parse(timestamp);

  return Number.isNaN(parsed) ? null : parsed;
}

function getViewportWidth() {
  if (typeof window === "undefined") {
    return DETAIL_DRAWER_BREAKPOINT_PX + 1;
  }

  return window.innerWidth;
}

function formatPublicationPolicyLabel(
  publicationPolicy: RealtimePublicationPolicy | null | undefined,
) {
  switch (publicationPolicy) {
    case "full_grid":
      return "全网格";
    case "bounded_grid":
      return "有界网格";
    case "focus_only":
      return "仅聚焦";
    default:
      return "同步中";
  }
}

function isPublishedMediaDescriptor(
  media: RealtimeMediaDescriptor | null | undefined,
) {
  return media?.status === "ready";
}

function getPublishedLiveCameraIds(media: RealtimeMediaDescriptor[]) {
  return [...new Set(
    media
      .filter((descriptor) => isPublishedMediaDescriptor(descriptor))
      .map((descriptor) => descriptor.camera_id),
  )];
}

function getSecondaryMediaStatusText(
  media: RealtimeMediaDescriptor | null | undefined,
  publicationPolicy: RealtimePublicationPolicy | null | undefined,
) {
  if (publicationPolicy === "bounded_grid" && media?.status === "standby") {
    return "待机预览";
  }

  return null;
}

function isManualLockActive(focus: RealtimeFocusState | null | undefined) {
  return focus?.mode === "manual_locked" && focus.locked_camera_id !== null;
}

function getFocusModeLabel(focus: RealtimeFocusState | null | undefined) {
  switch (focus?.mode) {
    case "manual_locked":
      return "手动锁定";
    case "manual_with_auto_follow":
      return "手动聚焦（自动跟随）";
    case "auto_follow":
      return "自动跟随";
    default:
      return "聚焦同步中";
  }
}

function findChannel(
  channels: RealtimeChannelSummary[],
  cameraId: number | null,
) {
  if (cameraId === null) {
    return null;
  }

  return channels.find((channel) => channel.camera_id === cameraId) ?? null;
}

function findMedia(
  media: RealtimeMediaDescriptor[],
  cameraId: number | null,
  profile: "primary" | "tile",
) {
  if (cameraId === null) {
    return null;
  }

  return (
    media.find(
      (descriptor) =>
        descriptor.camera_id === cameraId && descriptor.profile === profile,
    ) ?? null
  );
}

function getMediaFailureKey(
  cameraId: number | null | undefined,
  profile: "primary" | "tile",
) {
  if (cameraId === null || cameraId === undefined) {
    return null;
  }

  return `${cameraId}:${profile}`;
}

function getLatestOverlayFrame(overlay: RealtimeOverlay | null) {
  if (overlay === null || overlay.frames.length === 0) {
    return null;
  }

  return overlay.frames[overlay.frames.length - 1] ?? null;
}

function getClosestOverlayFrame(
  overlay: RealtimeOverlay,
  targetTimestampMs: number,
) {
  let selectedFrame = overlay.frames[overlay.frames.length - 1] ?? null;
  let smallestDistance = Number.POSITIVE_INFINITY;

  for (const frame of overlay.frames) {
    const frameTimestampMs = parseTimestampMs(frame.absolute_timestamp);

    if (frameTimestampMs === null) {
      continue;
    }

    const distance = Math.abs(frameTimestampMs - targetTimestampMs);
    if (distance < smallestDistance) {
      smallestDistance = distance;
      selectedFrame = frame;
    }
  }

  return selectedFrame;
}

function getLivePlaybackTimestampMs(
  media: RealtimeMediaDescriptor | null | undefined,
  playbackState: HlsPlaybackState | null | undefined,
) {
  const latestSegmentEndMs = parseTimestampMs(media?.latest_segment_end);
  const durationSeconds = playbackState?.durationSeconds ?? null;
  const currentTimeSeconds = playbackState?.currentTimeSeconds ?? null;

  if (
    latestSegmentEndMs === null ||
    durationSeconds === null ||
    !Number.isFinite(durationSeconds) ||
    durationSeconds <= 0 ||
    currentTimeSeconds === null ||
    !Number.isFinite(currentTimeSeconds)
  ) {
    return null;
  }

  const normalizedCurrentTimeSeconds = Math.min(
    Math.max(currentTimeSeconds, 0),
    durationSeconds,
  );
  const remainingWindowSeconds = Math.max(
    durationSeconds - normalizedCurrentTimeSeconds,
    0,
  );

  return latestSegmentEndMs - remainingWindowSeconds * 1_000;
}

function getClosestFrameBySourceTimestamp(
  overlay: RealtimeOverlay,
  targetSourceMs: number,
) {
  let selectedFrame = overlay.frames[0] ?? null;
  let smallestDistance = Number.POSITIVE_INFINITY;

  for (const frame of overlay.frames) {
    const sourceMs = frame.source_timestamp_ms;
    if (sourceMs === null || sourceMs === undefined) {
      continue;
    }
    const distance = Math.abs(sourceMs - targetSourceMs);
    if (distance < smallestDistance) {
      smallestDistance = distance;
      selectedFrame = frame;
    }
  }

  return selectedFrame;
}

function hasSourceTimestamps(overlay: RealtimeOverlay): boolean {
  return overlay.frames.length > 0 &&
    overlay.frames[0]?.source_timestamp_ms !== null &&
    overlay.frames[0]?.source_timestamp_ms !== undefined;
}

function getOverlayFrameForPlayback(
  overlay: RealtimeOverlay | null,
  playbackState: HlsPlaybackState | null | undefined,
  media: RealtimeMediaDescriptor | null | undefined,
) {
  if (overlay === null || overlay.frames.length === 0) {
    return null;
  }

  const currentTimeSeconds = playbackState?.currentTimeSeconds ?? null;

  // Primary strategy: match video.currentTime (seconds in source video)
  // against overlay frame source_timestamp_ms (ms in source video).
  // This works because HLS segments are numbered from 0 matching the source.
  if (
    currentTimeSeconds !== null &&
    Number.isFinite(currentTimeSeconds) &&
    hasSourceTimestamps(overlay)
  ) {
    const targetSourceMs = currentTimeSeconds * 1_000;
    return getClosestFrameBySourceTimestamp(overlay, targetSourceMs);
  }

  // Fallback: try absolute timestamp matching.
  const livePlaybackTimestampMs = getLivePlaybackTimestampMs(media, playbackState);
  if (livePlaybackTimestampMs !== null) {
    return getClosestOverlayFrame(overlay, livePlaybackTimestampMs);
  }

  return getLatestOverlayFrame(overlay);
}

function getOverlayFrameTimestampMsForPlayback(
  overlay: RealtimeOverlay | null,
  playbackState: HlsPlaybackState | null | undefined,
  media: RealtimeMediaDescriptor | null | undefined,
) {
  return parseTimestampMs(
    getOverlayFrameForPlayback(overlay, playbackState, media)?.absolute_timestamp,
  );
}

function getFocusReasonText(focus: RealtimeFocusState | null | undefined) {
  if (focus?.last_switch_reason === null || focus?.last_switch_reason === undefined) {
    return "操作员聚焦稳定";
  }

  return focus.last_switch_reason.replace(":", " / ");
}

function getSummaryCount(value: number | null | undefined) {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return 0;
  }

  return Math.max(0, value);
}

function formatSummaryCount(
  value: number | null | undefined,
  singularLabel: string,
  pluralLabel: string,
) {
  const count = getSummaryCount(value);

  return `${count} ${count === 1 ? singularLabel : pluralLabel}`;
}

function useDemoOverlays(
  accessToken: string,
  channels: RealtimeChannelSummary[],
) {
  const [overlaysByCameraId, setOverlaysByCameraId] = useState<
    Record<number, RealtimeOverlay>
  >({});
  const fetchedRef = useRef<Set<number>>(new Set());

  useEffect(() => {
    const cameraIds = channels
      .filter((ch) => ch.video_url !== null)
      .map((ch) => ch.camera_id);

    for (const cameraId of cameraIds) {
      if (fetchedRef.current.has(cameraId)) continue;
      fetchedRef.current.add(cameraId);
      try {
        fetch(`/api/v1/demo/cameras/${cameraId}/overlay?source_ms_start=0&source_ms_end=999999`, {
          headers: { Authorization: `Bearer ${accessToken}`, Accept: "application/json" },
        })
          .then((res) => (res.ok ? res.json() : null))
          .then((overlay: RealtimeOverlay | null) => {
            if (overlay && overlay.frames) {
              setOverlaysByCameraId((prev) => ({ ...prev, [cameraId]: overlay }));
            }
          })
          .catch(() => {});
      } catch {
        // Ignore fetch errors in test environments.
      }
    }
  }, [accessToken, channels]);

  return overlaysByCameraId;
}

function DirectMp4Video({
  videoUrl,
  className,
  onPlaybackStateChange,
  ...rest
}: {
  videoUrl: string | null;
  className?: string;
  onPlaybackStateChange?: (state: HlsPlaybackState | null) => void;
  "aria-label"?: string;
}) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [resolvedSrc, setResolvedSrc] = useState<string | null>(null);

  useEffect(() => {
    if (!videoUrl) {
      setResolvedSrc(null);
      return;
    }
    // Use the relative path directly so Vite's dev proxy handles it,
    // avoiding cross-origin issues with <video> range requests.
    setResolvedSrc(videoUrl);
  }, [videoUrl]);

  useEffect(() => {
    const video = videoRef.current;
    if (!video || !resolvedSrc) return;

    const emitState = () => {
      onPlaybackStateChange?.({
        currentTimeSeconds: video.currentTime,
        durationSeconds: Number.isFinite(video.duration) && video.duration > 0 ? video.duration : null,
        videoWidth: video.videoWidth > 0 ? video.videoWidth : null,
        videoHeight: video.videoHeight > 0 ? video.videoHeight : null,
      });
    };

    video.addEventListener("timeupdate", emitState);
    video.addEventListener("loadedmetadata", emitState);
    return () => {
      video.removeEventListener("timeupdate", emitState);
      video.removeEventListener("loadedmetadata", emitState);
    };
  }, [resolvedSrc, onPlaybackStateChange]);

  if (!resolvedSrc) {
    return <video ref={videoRef} className={className} aria-label={rest["aria-label"]} />;
  }

  return (
    <video
      ref={videoRef}
      aria-label={rest["aria-label"]}
      autoPlay
      className={className}
      loop
      muted
      playsInline
      src={resolvedSrc}
    />
  );
}

export function RealtimePage({ accessToken }: RealtimePageProps) {
  const [viewportWidth, setViewportWidth] = useState(getViewportWidth());
  const [isEventDrawerOpen, setIsEventDrawerOpen] = useState(false);
  const [mediaFailures, setMediaFailures] = useState<Record<string, true>>({});
  const [playbackStateByCameraId, setPlaybackStateByCameraId] = useState<
    Record<number, HlsPlaybackState | null>
  >({});
  const {
    activeCameraId,
    dashboard,
    dashboardError,
    demoDatasetDiagnostics,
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
  const isCompactViewport = viewportWidth <= DETAIL_DRAWER_BREAKPOINT_PX;
  const channels = dashboard?.channels ?? [];
  const publicationPolicy = dashboard?.publication_policy ?? null;
  const secondaryChannels = channels.filter(
    (channel) => channel.camera_id !== activeCameraId,
  );
  const liveCameraIds = getPublishedLiveCameraIds(dashboard?.media ?? []);
  const liveCameraIdSet = new Set(liveCameraIds);
  const {
    overlayErrorsByCameraId,
    overlayLoadingByCameraId,
    overlayWindowEndMsByCameraRef,
    overlaysByCameraId: realtimeOverlaysByCameraId,
  } = useRealtimeOverlayStore({
    accessToken,
    dashboard,
    liveCameraIds,
    overlayUpdateSignal,
  });
  const demoOverlaysByCameraId = useDemoOverlays(accessToken, channels);
  const overlaysByCameraId = { ...demoOverlaysByCameraId, ...realtimeOverlaysByCameraId };

  useEffect(() => {
    const handleResize = () => {
      setViewportWidth(getViewportWidth());
    };

    handleResize();
    window.addEventListener("resize", handleResize);

    return () => {
      window.removeEventListener("resize", handleResize);
    };
  }, []);

  useEffect(() => {
    if (!isCompactViewport) {
      setIsEventDrawerOpen(false);
    }
  }, [isCompactViewport]);

  function markMediaFailure(cameraId: number | null, profile: "primary" | "tile") {
    const key = getMediaFailureKey(cameraId, profile);

    if (key === null) {
      return;
    }

    setMediaFailures((currentFailures) => {
      if (currentFailures[key] === true) {
        return currentFailures;
      }

      return {
        ...currentFailures,
        [key]: true,
      };
    });
  }

  function clearMediaFailure(cameraId: number | null, profile: "primary" | "tile") {
    const key = getMediaFailureKey(cameraId, profile);

    if (key === null) {
      return;
    }

    setMediaFailures((currentFailures) => {
      if (currentFailures[key] !== true) {
        return currentFailures;
      }

      const nextFailures = { ...currentFailures };
      delete nextFailures[key];
      return nextFailures;
    });
  }

  function handlePromoteCamera(cameraId: number) {
    void submitFocusUpdate({
      auto_follow_enabled: true,
      camera_id: cameraId,
      mode: "manual_with_auto_follow",
    });
  }

  function handleLockMainChannel() {
    if (activeCameraId === null) {
      return;
    }

    void submitFocusUpdate({
      auto_follow_enabled: false,
      camera_id: activeCameraId,
      mode: "manual_locked",
    });
  }

  function handleResumeAutoFollow() {
    if (activeCameraId === null) {
      return;
    }

    void submitFocusUpdate({
      auto_follow_enabled: true,
      mode: "auto_follow",
    });
  }

  function handleEventFocus(event: RealtimeEvent) {
    if (event.camera_id === null) {
      return;
    }

    if (isFocusUpdating) {
      return;
    }

    if (isManualLockActive(dashboard?.focus)) {
      setFocusNotice(
        "手动锁定已激活。请先恢复自动跟随，然后再从事件流中聚焦。",
      );
      return;
    }

    if (isCompactViewport) {
      setIsEventDrawerOpen(false);
    }

    void submitFocusUpdate({
      auto_follow_enabled: true,
      camera_id: event.camera_id,
      mode: "manual_with_auto_follow",
    });
  }

  function handleReturnToManualCamera() {
    const returnCameraId = dashboard?.focus.return_camera_id ?? null;

    if (returnCameraId === null) {
      return;
    }

    void submitFocusUpdate({
      auto_follow_enabled: true,
      camera_id: returnCameraId,
      mode: "manual_with_auto_follow",
    });
  }

  const activeChannel = findChannel(channels, activeCameraId);
  const primaryMedia = findMedia(dashboard?.media ?? [], activeCameraId, "primary");
  const activeOverlay =
    activeCameraId === null ? null : overlaysByCameraId[activeCameraId] ?? null;
  const activePlaybackState =
    activeCameraId === null ? null : playbackStateByCameraId[activeCameraId] ?? null;
  const activeOverlayError =
    activeCameraId === null ? null : overlayErrorsByCameraId[activeCameraId] ?? null;
  const isActiveOverlayLoading =
    activeCameraId !== null && overlayLoadingByCameraId[activeCameraId] === true;
  const latestOverlayFrame = getLatestOverlayFrame(activeOverlay);
  const focusLabel = getFocusModeLabel(dashboard?.focus);
  const focusReasonText = getFocusReasonText(dashboard?.focus);
  const latestTrackCount = latestOverlayFrame?.tracks.length ?? 0;
  const latestDetectionCount = latestOverlayFrame?.detections.length ?? 0;
  const latestEventForActiveChannel =
    dashboard?.events.find((event) => event.camera_id === activeCameraId) ?? null;
  const returnChannel = findChannel(
    channels,
    dashboard?.focus.return_camera_id ?? null,
  );
  const activeHistoryHandoffUrl = activeChannel?.history_handoff_url ?? null;
  const activeDemoDatasetChannel = findDemoDatasetChannel(
    demoDatasetDiagnostics,
    activeChannel?.camera_slug,
  );
  const activeReplaySourceLabel =
    activeDemoDatasetChannel === null || demoDatasetDiagnostics === null
      ? null
      : `回放数据集 ${demoDatasetDiagnostics.dataset_slug}`;
  const activeMediaFailureKey = getMediaFailureKey(
    primaryMedia?.camera_id ?? activeCameraId,
    primaryMedia?.profile ?? "tile",
  );
  const isActiveMediaDegraded =
    activeMediaFailureKey !== null && mediaFailures[activeMediaFailureKey] === true;
  const shouldShowReturnToManual =
    returnChannel !== null &&
    returnChannel.camera_id !== activeCameraId &&
    !isManualLockActive(dashboard?.focus);
  const showPersistentDetailStack = !isCompactViewport;
  const activeOverlayWindowEndMs =
    activeCameraId === null
      ? null
      : overlayWindowEndMsByCameraRef.current[activeCameraId] ?? null;
  const activeOverlayStatus: RealtimeOverlayStatus =
    activeChannel?.overlay_status ?? "no_active_result_version";
  const activeOverlayStatusReason =
    activeChannel?.overlay_status_reason ??
    "当前摄像头未绑定活跃的监控结果。";
  const hasDemoOverlay = activeCameraId !== null && demoOverlaysByCameraId[activeCameraId] !== undefined;
  const effectiveActiveOverlay = (activeOverlayStatus === "ready" || hasDemoOverlay) ? activeOverlay : null;
  const effectiveLatestOverlayFrame = getOverlayFrameForPlayback(
    effectiveActiveOverlay,
    activePlaybackState,
    primaryMedia,
  );
  const effectiveLatestTrackCount = effectiveLatestOverlayFrame?.tracks.length ?? 0;
  const effectiveLatestDetectionCount = effectiveLatestOverlayFrame?.detections.length ?? 0;

  function handlePlaybackStateChange(cameraId: number, playbackState: HlsPlaybackState | null) {
    setPlaybackStateByCameraId((currentState) => {
      const existingState = currentState[cameraId] ?? null;

      if (
        existingState?.currentTimeSeconds === playbackState?.currentTimeSeconds &&
        existingState?.durationSeconds === playbackState?.durationSeconds
      ) {
        return currentState;
      }

      return {
        ...currentState,
        [cameraId]: playbackState,
      };
    });
  }

  function renderDetailStack(
    sectionId: string,
    className?: string,
    containerId?: string,
  ) {
    return (
      <section
        id={containerId}
        aria-labelledby={sectionId}
        className={className ?? "realtime-dashboard__detail"}
      >
        <div className="realtime-section-header">
          <div>
            <p className="page__eyebrow">综合事件流</p>
            <h3 className="realtime-section-title" id={sectionId}>
              实时事件与详情面板
            </h3>
          </div>
        </div>

        <div className="detail-stack">
          {focusNotice === null ? null : (
            <p className="detail-stack__notice" role="status">
              {focusNotice}
            </p>
          )}

          <section className="detail-stack__panel">
            <h4 className="detail-stack__title">实时事件流</h4>
            <ol className="event-feed">
              {(dashboard?.events ?? []).map((event) => {
                const eventChannel = findChannel(channels, event.camera_id);

                return (
                  <li key={event.event_id}>
                    {event.camera_id === null ? (
                      <article className="event-feed__item">
                        <div className="event-feed__heading">
                          <span className="event-feed__severity">{event.severity}</span>
                          <span className="event-feed__source">{event.source_kind}</span>
                        </div>
                        <p className="event-feed__title">{event.title}</p>
                        {event.detail === null ? null : (
                          <p className="event-feed__detail">{event.detail}</p>
                        )}
                        <p className="event-feed__meta">
                          {formatTimestamp(event.occurred_at)}
                        </p>
                      </article>
                    ) : (
                      <button
                        className="event-feed__button"
                        disabled={isFocusUpdating}
                        onClick={() => {
                          handleEventFocus(event);
                        }}
                        type="button"
                      >
                        <article className="event-feed__item">
                          <div className="event-feed__heading">
                            <span className="event-feed__severity">{event.severity}</span>
                            <span className="event-feed__source">{event.source_kind}</span>
                            {event.focus_recommended ? (
                              <span className="event-feed__focus-hint">
                                聚焦建议
                              </span>
                            ) : null}
                          </div>
                          <p className="event-feed__title">{event.title}</p>
                          {event.detail === null ? null : (
                            <p className="event-feed__detail">{event.detail}</p>
                          )}
                          <p className="event-feed__meta">
                            {eventChannel?.display_name ?? "通道不可用"} ·{" "}
                            {formatTimestamp(event.occurred_at)}
                          </p>
                        </article>
                      </button>
                    )}
                  </li>
                );
              })}
            </ol>
          </section>

          <section className="detail-stack__panel">
            <div className="detail-stack__panel-header">
              <h4 className="detail-stack__title">已选通道详情</h4>
              {activeHistoryHandoffUrl === null ? null : (
                <a
                  className="session-button session-button--secondary detail-stack__history-link"
                  href={activeHistoryHandoffUrl}
                >
                  查看历史
                </a>
              )}
            </div>
            <dl className="detail-stack__summary">
              <div>
                <dt>通道</dt>
                <dd>{activeChannel?.display_name ?? "不可用"}</dd>
              </div>
              <div>
                <dt>流</dt>
                <dd>{formatStatusValue(activeChannel?.stream_status)}</dd>
              </div>
              <div>
                <dt>录制</dt>
                <dd>{formatStatusValue(activeChannel?.recording_health)}</dd>
              </div>
              <div>
                <dt>新鲜度</dt>
                <dd>{formatStatusValue(activeChannel?.result_freshness)}</dd>
              </div>
              {activeReplaySourceLabel === null ? null : (
                <div>
                  <dt>结果来源</dt>
                  <dd>{activeReplaySourceLabel}</dd>
                </div>
              )}
              <div>
                <dt>分析</dt>
                <dd>{formatAnalysisStateLabel(activeChannel?.analysis_state)}</dd>
              </div>
              <div>
                <dt>叠加层</dt>
                <dd>{formatStatusValue(activeOverlayStatus)}</dd>
              </div>
              <div>
                <dt>最新叠加帧</dt>
                <dd>{formatTimestamp(effectiveLatestOverlayFrame?.absolute_timestamp)}</dd>
              </div>
              <div>
                <dt>聚焦原因</dt>
                <dd>{focusReasonText}</dd>
              </div>
            </dl>

            {latestEventForActiveChannel === null ? null : (
              <div className="detail-stack__incident">
                <p className="detail-stack__incident-label">活跃事件</p>
                <p className="detail-stack__incident-title">
                  {latestEventForActiveChannel.title}
                </p>
                {latestEventForActiveChannel.detail === null ? null : (
                  <p className="detail-stack__incident-copy">
                    {latestEventForActiveChannel.detail}
                  </p>
                )}
              </div>
            )}
          </section>
        </div>
      </section>
    );
  }

  return (
    <section className="page page--realtime">
      <div className="page__lead">
        <div>
          <p className="page__eyebrow">实时监控仪表盘</p>
          <h2 className="page__title">监控中心</h2>
        </div>
        <div className="realtime-page__lead-actions">
          <span className="realtime-badge">
            {`发布策略：${formatPublicationPolicyLabel(publicationPolicy)}`}
          </span>
          {isCompactViewport ? (
            <button
              aria-controls="realtime-detail-drawer"
              aria-expanded={isEventDrawerOpen}
              className="session-button session-button--secondary"
              onClick={() => {
                setIsEventDrawerOpen((currentValue) => !currentValue);
              }}
              type="button"
            >
              {isEventDrawerOpen ? "关闭事件流" : "打开事件流"}
            </button>
          ) : null}
          <code className="page__route">/realtime</code>
        </div>
      </div>

      <p className="page__description">
        主分析通道、操作员聚焦控制与实时事件流。
      </p>

      {dashboardError === null ? null : (
        <p role="alert">加载监控中心快照失败：{dashboardError}</p>
      )}

      {focusError === null ? null : (
        <p role="alert">更新聚焦控制失败：{focusError}</p>
      )}

      {socketError === null ? null : (
        <p role="alert">实时连接已断开：{socketError}</p>
      )}

      {isDashboardLoading && dashboard === null ? (
        <p>正在加载监控中心快照...</p>
      ) : null}

      {!isDashboardLoading && channels.length === 0 ? (
        <p>实时监控中心暂无可用通道。</p>
      ) : null}

      {channels.length > 0 ? (
        <div className="realtime-dashboard">
          <section
            aria-labelledby="device-state-rail-heading"
            className="realtime-dashboard__rail"
          >
            <div className="realtime-section-header">
              <div>
                <p className="page__eyebrow">通道状态</p>
                <h3 className="realtime-section-title" id="device-state-rail-heading">
                  设备状态栏
                </h3>
              </div>
              <span className="realtime-badge">
                {isSocketStale ? "连接过期" : "连接正常"}
              </span>
            </div>

            <ul className="channel-rail" role="list">
              {channels.map((channel) => {
                const isActiveChannel = channel.camera_id === activeCameraId;

                return (
                  <li key={channel.camera_id}>
                    <article
                      className={
                        isActiveChannel
                          ? "channel-rail__item channel-rail__item--active"
                          : "channel-rail__item"
                      }
                    >
                      <div className="channel-rail__heading">
                        <div>
                          <p className="channel-rail__name">{channel.display_name}</p>
                          <p className="channel-rail__meta">
                            会话 {channel.active_stream_session_id ?? "offline"}
                          </p>
                        </div>
                        <span className="channel-rail__alerts">
                          {channel.alert_count} 告警
                        </span>
                      </div>

                      <dl className="channel-rail__status-grid">
                        <div>
                          <dt>流</dt>
                          <dd>{formatStatusValue(channel.stream_status)}</dd>
                        </div>
                        <div>
                          <dt>录制</dt>
                          <dd>{formatStatusValue(channel.recording_health)}</dd>
                        </div>
                        <div>
                          <dt>新鲜度</dt>
                          <dd>{formatStatusValue(channel.result_freshness)}</dd>
                        </div>
                      </dl>

                      {channel.latest_error === null ? null : (
                        <p className="channel-rail__error">{channel.latest_error}</p>
                      )}

                      {!isActiveChannel ? (
                        <div className="channel-rail__actions">
                          <button
                            className="session-button session-button--secondary channel-rail__focus-button"
                            disabled={isFocusUpdating}
                            onClick={() => {
                              handlePromoteCamera(channel.camera_id);
                            }}
                            type="button"
                          >
                            {`聚焦 ${channel.display_name}`}
                          </button>
                        </div>
                      ) : null}
                    </article>
                  </li>
                );
              })}
            </ul>
          </section>

          <section
            aria-labelledby="main-analysis-workspace-heading"
            className="realtime-dashboard__workspace"
          >
            <div className="realtime-section-header">
              <div>
                <p className="page__eyebrow">操作员聚焦</p>
                <h3
                  className="realtime-section-title"
                  id="main-analysis-workspace-heading"
                >
                  主分析工作区
                </h3>
              </div>

              <div className="focus-controls">
                <span className="focus-pill">{focusLabel}</span>
                <span className="focus-reason">{focusReasonText}</span>
                {shouldShowReturnToManual ? (
                  <button
                    className="session-button session-button--secondary"
                    disabled={isFocusUpdating}
                    onClick={handleReturnToManualCamera}
                    type="button"
                  >
                    返回 {returnChannel.display_name}
                  </button>
                ) : null}
                {isManualLockActive(dashboard?.focus) ? (
                  <button
                    className="session-button"
                    disabled={isFocusUpdating}
                    onClick={handleResumeAutoFollow}
                    type="button"
                  >
                    恢复自动跟随
                  </button>
                ) : (
                  <button
                    className="session-button"
                    disabled={activeCameraId === null || isFocusUpdating}
                    onClick={handleLockMainChannel}
                    type="button"
                  >
                    锁定主通道
                  </button>
                )}
              </div>
            </div>

            {isStaleSurfaceVisible && dashboard !== null ? (
              <div className="realtime-stale-banner" role="status">
                <p className="realtime-stale-banner__eyebrow">快照保持</p>
                <p className="realtime-stale-banner__copy">
                  实时数据流重新连接中，正在展示最近一次同步快照。
                </p>
              </div>
            ) : null}

            <article className="primary-stage">
              <div className="primary-stage__header">
                <div>
                  <p className="primary-stage__eyebrow">主分析通道</p>
                  <h4 className="primary-stage__title">
                    {activeChannel?.display_name ?? "等待通道聚焦"}
                  </h4>
                </div>

                <dl className="primary-stage__metrics">
                  <div>
                    <dt>录制</dt>
                    <dd>{formatStatusValue(activeChannel?.recording_health)}</dd>
                  </div>
                  <div>
                    <dt>新鲜度</dt>
                    <dd>{formatStatusValue(activeChannel?.result_freshness)}</dd>
                  </div>
                  <div>
                    <dt>轨迹数</dt>
                    <dd>{effectiveLatestTrackCount}</dd>
                  </div>
                </dl>
              </div>

              <div className="primary-stage__surface">
                {activeChannel?.video_url ? (
                  <DirectMp4Video
                    aria-label="Primary analysis video"
                    className="primary-stage__video"
                    videoUrl={activeChannel.video_url}
                    onPlaybackStateChange={(playbackState) => {
                      if (activeCameraId === null) {
                        return;
                      }
                      handlePlaybackStateChange(activeCameraId, playbackState);
                    }}
                  />
                ) : (
                  <HlsVideo
                    aria-label="Primary analysis video"
                    autoPlay
                    className="primary-stage__video"
                    media={primaryMedia}
                    muted
                    onPlaybackStateChange={(playbackState) => {
                      if (activeCameraId === null) {
                        return;
                      }
                      handlePlaybackStateChange(activeCameraId, playbackState);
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
                {effectiveActiveOverlay === null ? null : (
                  <RealtimeOverlayLayer
                    ariaLabel="主叠加层"
                    className="primary-stage__overlay"
                    frameTimestampMs={getOverlayFrameTimestampMsForPlayback(
                      effectiveActiveOverlay,
                      activePlaybackState,
                      primaryMedia,
                    )}
                    frameWidth={effectiveActiveOverlay.frame_width ?? activePlaybackState?.videoWidth}
                    frameHeight={effectiveActiveOverlay.frame_height ?? activePlaybackState?.videoHeight}
                    overlay={effectiveActiveOverlay}
                  />
                )}

                <div className="primary-stage__hud">
                  <div>
                    <p className="primary-stage__hud-label">叠加窗口</p>
                    <p className="primary-stage__hud-value">
                      {dashboard === null
                        ? "同步中"
                        : formatTimestamp(
                            new Date(
                              activeOverlayWindowEndMs === null
                                ? Date.now()
                                : activeOverlayWindowEndMs,
                            ).toISOString(),
                          )}
                    </p>
                  </div>
                  <div>
                    <p className="primary-stage__hud-label">检测数</p>
                    <p className="primary-stage__hud-value">{effectiveLatestDetectionCount}</p>
                  </div>
                  <div>
                    <p className="primary-stage__hud-label">轨迹数</p>
                    <p className="primary-stage__hud-value">{effectiveLatestTrackCount}</p>
                  </div>
                  <div>
                    <p className="primary-stage__hud-label">事件数</p>
                    <p className="primary-stage__hud-value">{activeChannel?.latest_event_count ?? 0}</p>
                  </div>
                  <div>
                    <p className="primary-stage__hud-label">对齐警告</p>
                    <p className="primary-stage__hud-value">
                      {effectiveActiveOverlay?.alignment_warning_count_total ?? 0}
                    </p>
                  </div>
                </div>
              </div>

              {activeOverlayStatus !== "ready" ? (
                <p
                  className="primary-stage__status"
                  role={activeOverlayStatus === "analysis_failed" ? "alert" : "status"}
                >
                  {activeOverlayStatusReason}
                </p>
              ) : null}

              {activeOverlayError === null ? null : (
                <p className="primary-stage__status" role="alert">
                  刷新叠加层失败：{activeOverlayError}
                </p>
              )}

              {isActiveMediaDegraded ? (
                <p className="primary-stage__status" role="status">
                  当前通道播放降级，其他通道仍在正常直播。
                </p>
              ) : null}

              {isActiveOverlayLoading ? (
                <p className="primary-stage__status">正在刷新叠加层摘要...</p>
              ) : null}
            </article>

            <div className="secondary-strip">
              {secondaryChannels.map((channel, secondaryIndex) => {
                const secondaryMedia = findMedia(
                  dashboard?.media ?? [],
                  channel.camera_id,
                  "tile",
                );
                const hasDirectVideo = !!channel.video_url;
                const isSecondaryTileLive = hasDirectVideo || isPublishedMediaDescriptor(secondaryMedia);
                const secondaryMediaStatusText = getSecondaryMediaStatusText(
                  secondaryMedia,
                  publicationPolicy,
                );
                const tileMediaFailureKey = getMediaFailureKey(channel.camera_id, "tile");
                const isTileMediaDegraded =
                  isSecondaryTileLive &&
                  tileMediaFailureKey !== null &&
                  mediaFailures[tileMediaFailureKey] === true;
                const isSecondaryOverlayReady = channel.overlay_status === "ready";
                const hasDemoSecondaryOverlay = demoOverlaysByCameraId[channel.camera_id] !== undefined;
                const secondaryOverlay =
                  overlaysByCameraId[channel.camera_id] ?? null;
                const effectiveSecondaryOverlay =
                  (isSecondaryOverlayReady || hasDemoSecondaryOverlay) ? secondaryOverlay : null;
                const hasOverlayData = isSecondaryOverlayReady || hasDemoSecondaryOverlay;
                const latestTrackSummary = formatSummaryCount(
                  hasOverlayData ? channel.latest_track_count : 0,
                  "轨迹",
                  "轨迹",
                );
                const latestDetectionSummary = formatSummaryCount(
                  hasOverlayData ? channel.latest_detection_count : 0,
                  "检测",
                  "检测",
                );
                const latestEventSummary = formatSummaryCount(
                  channel.latest_event_count,
                  "事件",
                  "事件",
                );

                return (
                  <button
                    key={channel.camera_id}
                    aria-label={`切换 ${channel.display_name} 为主分析通道`}
                    className="secondary-tile"
                    disabled={isFocusUpdating}
                    onClick={() => {
                      handlePromoteCamera(channel.camera_id);
                    }}
                    type="button"
                  >
                    <div
                      className="secondary-tile__media"
                      style={{ position: "relative" }}
                    >
                      {channel.video_url ? (
                        <DirectMp4Video
                          aria-label={`Secondary channel video ${channel.display_name}`}
                          className="secondary-tile__video"
                          videoUrl={channel.video_url}
                          onPlaybackStateChange={(playbackState) => {
                            handlePlaybackStateChange(channel.camera_id, playbackState);
                          }}
                        />
                      ) : (
                        <HlsVideo
                          aria-label={`Secondary channel video ${channel.display_name}`}
                          autoPlay
                          className="secondary-tile__video"
                          enabled={isSecondaryTileLive}
                          media={secondaryMedia}
                          muted
                          onPlaybackStateChange={(playbackState) => {
                            handlePlaybackStateChange(channel.camera_id, playbackState);
                          }}
                          onError={() => {
                            markMediaFailure(channel.camera_id, "tile");
                          }}
                          onLoadedData={() => {
                            clearMediaFailure(channel.camera_id, "tile");
                          }}
                          playsInline
                        />
                      )}
                      {effectiveSecondaryOverlay === null ? null : (
                        <RealtimeOverlayLayer
                          ariaLabel={`Secondary overlay layer ${channel.display_name}`}
                          className="primary-stage__overlay"
                          frameTimestampMs={getOverlayFrameTimestampMsForPlayback(
                            effectiveSecondaryOverlay,
                            playbackStateByCameraId[channel.camera_id] ?? null,
                            secondaryMedia,
                          )}
                          frameWidth={effectiveSecondaryOverlay.frame_width ?? (playbackStateByCameraId[channel.camera_id] ?? null)?.videoWidth}
                          frameHeight={effectiveSecondaryOverlay.frame_height ?? (playbackStateByCameraId[channel.camera_id] ?? null)?.videoHeight}
                          overlay={effectiveSecondaryOverlay}
                        />
                      )}
                    </div>
                    <div className="secondary-tile__copy">
                      <span className="secondary-tile__title">
                        {channel.display_name}
                      </span>
                      <span className="secondary-tile__meta">
                        {formatStatusValue(channel.result_freshness)}
                      </span>
                      <div className="secondary-tile__summary">
                        <span className="secondary-tile__summary-item">
                          {latestTrackSummary}
                        </span>
                        <span className="secondary-tile__summary-item">
                          {latestDetectionSummary}
                        </span>
                        <span className="secondary-tile__summary-item">
                          {latestEventSummary}
                        </span>
                        {isSecondaryOverlayReady && channel.focus_recommended ? (
                          <span className="secondary-tile__summary-hint">
                            聚焦建议
                          </span>
                        ) : null}
                      </div>
                      {isTileMediaDegraded ? (
                        <span className="secondary-tile__status">
                          播放降级
                        </span>
                      ) : null}
                      {secondaryMediaStatusText === null ? null : (
                        <span className="secondary-tile__status">
                          {secondaryMediaStatusText}
                        </span>
                      )}
                      {channel.overlay_status !== "ready" ? (
                        <span className="secondary-tile__status">
                          {channel.overlay_status_reason}
                        </span>
                      ) : null}
                    </div>
                  </button>
                );
              })}
            </div>
          </section>

          {showPersistentDetailStack
            ? renderDetailStack("realtime-detail-stack-heading")
            : null}
        </div>
      ) : null}

      {channels.length > 0 && isCompactViewport && isEventDrawerOpen
        ? renderDetailStack(
            "realtime-detail-stack-heading",
            "realtime-dashboard__detail realtime-dashboard__detail--drawer",
            "realtime-detail-drawer",
          )
        : null}
    </section>
  );
}
