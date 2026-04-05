import { useEffect, useRef, useState } from "react";

import { HlsVideo } from "../realtime/HlsVideo";
import type { HlsPlaybackState } from "../realtime/HlsVideo";
import { RealtimeOverlayLayer } from "../realtime/RealtimeOverlayLayer";
import {
  getRealtimeDashboard,
  patchRealtimeFocus,
  refreshRealtimeOverlay,
} from "../realtime/realtimeApi";
import { connectRealtimeSocket } from "../realtime/realtimeSocket";
import type {
  RealtimeAnalysisState,
  RealtimeChannelSummary,
  RealtimeDashboardSnapshot,
  RealtimeEvent,
  RealtimeFocusState,
  RealtimeFocusUpdate,
  RealtimeMediaDescriptor,
  RealtimeOverlay,
  RealtimeOverlayStatus,
  RealtimeOverlayWindow,
  RealtimeSocketMessage,
} from "../realtime/types";

type RealtimePageProps = {
  accessToken: string;
};

const OVERLAY_WINDOW_MS = 15_000;
const MAX_EVENTS = 18;
const DETAIL_DRAWER_BREAKPOINT_PX = 900;
const DASHBOARD_REFRESH_INTERVAL_MS = 30_000;
const DASHBOARD_REFRESH_BEFORE_EXPIRY_MS = 5_000;

function formatErrorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Request failed.";
}

function formatStatusValue(value: string | null | undefined) {
  if (value === null || value === undefined || value === "") {
    return "Unavailable";
  }

  return value.replace(/[_-]+/g, " ");
}

function formatAnalysisStateLabel(value: RealtimeAnalysisState | null | undefined) {
  switch (value) {
    case "ready_with_overlay":
      return "Overlay ready";
    case "starting_analysis":
      return "Analysis in progress";
    case "video_only_degraded":
      return "Video only degraded";
    case "stopped":
      return "Stopped";
    default:
      return "Unavailable";
  }
}

function formatTimestamp(timestamp: string | null | undefined) {
  if (timestamp === null || timestamp === undefined) {
    return "Unavailable";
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

function buildOverlayWindow(windowEndMs: number | null): RealtimeOverlayWindow {
  const endDate = windowEndMs === null ? new Date() : new Date(windowEndMs);
  const startDate = new Date(endDate.getTime() - OVERLAY_WINDOW_MS);

  return {
    start: startDate.toISOString(),
    end: endDate.toISOString(),
  };
}

function isCompactDetailViewport() {
  if (typeof window === "undefined") {
    return false;
  }

  return window.innerWidth <= DETAIL_DRAWER_BREAKPOINT_PX;
}

function getFreshClockMs(...candidateValues: Array<number | null | undefined>) {
  const candidates = candidateValues.filter(
    (value): value is number => value !== null && value !== undefined && !Number.isNaN(value),
  );

  return candidates.length === 0 ? Date.now() : Math.max(...candidates);
}

function advanceOverlayWindowEndMs(
  currentWindowEndMs: number | null,
  ...candidateValues: Array<number | null | undefined>
) {
  const freshClockMs = getFreshClockMs(...candidateValues);

  if (currentWindowEndMs === null) {
    return freshClockMs;
  }

  return Math.max(freshClockMs, currentWindowEndMs + 1);
}

function isManualLockActive(focus: RealtimeFocusState | null | undefined) {
  return focus?.mode === "manual_locked" && focus.locked_camera_id !== null;
}

function getFocusModeLabel(focus: RealtimeFocusState | null | undefined) {
  switch (focus?.mode) {
    case "manual_locked":
      return "Manual lock active";
    case "manual_with_auto_follow":
      return "Manual focus with auto-follow";
    case "auto_follow":
      return "Auto-follow active";
    default:
      return "Focus synchronizing";
  }
}

function getEffectiveFocusCameraId(focus: RealtimeFocusState) {
  switch (focus.mode) {
    case "manual_locked":
      return focus.camera_id ?? focus.locked_camera_id;
    case "manual_with_auto_follow":
    case "auto_follow":
    default:
      return focus.camera_id;
  }
}

function resolveFocusCameraId(
  focus: RealtimeFocusState,
  channels: RealtimeChannelSummary[],
) {
  const explicitCameraId = getEffectiveFocusCameraId(focus);

  if (
    explicitCameraId !== null &&
    channels.some((channel) => channel.camera_id === explicitCameraId)
  ) {
    return explicitCameraId;
  }

  return channels.find((channel) => channel.focused)?.camera_id ?? channels[0]?.camera_id ?? null;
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

function upsertChannel(
  channels: RealtimeChannelSummary[],
  nextChannel: RealtimeChannelSummary,
) {
  const nextChannels = [...channels];
  const index = nextChannels.findIndex(
    (channel) => channel.camera_id === nextChannel.camera_id,
  );

  if (index === -1) {
    nextChannels.push(nextChannel);
    return nextChannels;
  }

  nextChannels[index] = nextChannel;
  return nextChannels;
}

function upsertMedia(
  media: RealtimeMediaDescriptor[],
  nextMedia: RealtimeMediaDescriptor,
) {
  const nextDescriptors = [...media];
  const index = nextDescriptors.findIndex(
    (descriptor) =>
      descriptor.camera_id === nextMedia.camera_id &&
      descriptor.profile === nextMedia.profile,
  );

  if (index === -1) {
    nextDescriptors.push(nextMedia);
    return nextDescriptors;
  }

  nextDescriptors[index] = nextMedia;
  return nextDescriptors;
}

function applyFocusState(
  snapshot: RealtimeDashboardSnapshot,
  focus: RealtimeFocusState,
) {
  const focusedCameraId = resolveFocusCameraId(focus, snapshot.channels);

  return {
    ...snapshot,
    channels: snapshot.channels.map((channel) => ({
      ...channel,
      focused: channel.camera_id === focusedCameraId,
    })),
    focus,
  };
}

function applyRefreshSnapshot(
  currentSnapshot: RealtimeDashboardSnapshot | null,
  nextSnapshot: RealtimeDashboardSnapshot,
  options: {
    preserveCurrentSocketTicket?: boolean;
  } = {},
) {
  const currentFocus = currentSnapshot?.focus ?? null;
  const shouldPreserveCurrentFocus =
    currentFocus !== null &&
    shouldIgnoreIncomingFocus(currentFocus, nextSnapshot.focus);
  const effectiveFocus =
    shouldPreserveCurrentFocus && currentFocus !== null
      ? currentFocus
      : nextSnapshot.focus;
  const effectiveFocusCameraId = resolveFocusCameraId(
    effectiveFocus,
    nextSnapshot.channels,
  );
  const hasEffectivePrimaryMedia =
    findMedia(nextSnapshot.media, effectiveFocusCameraId, "primary") !== null;
  const currentPrimaryMedia =
    currentSnapshot === null
      ? null
      : findMedia(currentSnapshot.media, effectiveFocusCameraId, "primary");
  const snapshotWithFocus = shouldPreserveCurrentFocus
    ? applyFocusState(nextSnapshot, effectiveFocus)
    : nextSnapshot;
  const snapshotWithFocusedMedia =
    !hasEffectivePrimaryMedia && currentPrimaryMedia !== null
      ? {
          ...snapshotWithFocus,
          media: upsertMedia(snapshotWithFocus.media, currentPrimaryMedia),
        }
      : snapshotWithFocus;

  if (options.preserveCurrentSocketTicket && currentSnapshot !== null) {
    return {
      ...snapshotWithFocusedMedia,
      ws_ticket: currentSnapshot.ws_ticket,
    };
  }

  return snapshotWithFocusedMedia;
}

function shouldIgnoreIncomingFocus(
  currentFocus: RealtimeFocusState | null,
  incomingFocus: RealtimeFocusState,
) {
  if (!isManualLockActive(currentFocus)) {
    return false;
  }

  const currentLockedCameraId = currentFocus?.locked_camera_id ?? null;
  if (incomingFocus.mode === "manual_locked") {
    return incomingFocus.locked_camera_id !== currentLockedCameraId;
  }

  return true;
}

function getLatestOverlayFrame(overlay: RealtimeOverlay | null) {
  if (overlay === null || overlay.frames.length === 0) {
    return null;
  }

  return overlay.frames[overlay.frames.length - 1] ?? null;
}

function getLatestOverlayFrameTimestampMs(overlay: RealtimeOverlay | null) {
  return parseTimestampMs(getLatestOverlayFrame(overlay)?.absolute_timestamp);
}

function getOverlayFrameForPlayback(
  overlay: RealtimeOverlay | null,
  playbackState: HlsPlaybackState | null | undefined,
) {
  if (overlay === null || overlay.frames.length === 0) {
    return null;
  }

  const durationSeconds = playbackState?.durationSeconds ?? null;
  const currentTimeSeconds = playbackState?.currentTimeSeconds ?? null;
  const firstFrameTimestampMs = parseTimestampMs(overlay.frames[0]?.absolute_timestamp);
  const lastFrameTimestampMs = parseTimestampMs(
    overlay.frames[overlay.frames.length - 1]?.absolute_timestamp,
  );

  if (
    firstFrameTimestampMs === null ||
    lastFrameTimestampMs === null ||
    durationSeconds === null ||
    !Number.isFinite(durationSeconds) ||
    durationSeconds <= 0 ||
    currentTimeSeconds === null ||
    !Number.isFinite(currentTimeSeconds)
  ) {
    return getLatestOverlayFrame(overlay);
  }

  const normalizedCurrentTimeSeconds = Math.min(
    Math.max(currentTimeSeconds, 0),
    durationSeconds,
  );
  const playbackRatio = normalizedCurrentTimeSeconds / durationSeconds;
  const targetTimestampMs =
    firstFrameTimestampMs + (lastFrameTimestampMs - firstFrameTimestampMs) * playbackRatio;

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

function getOverlayFrameTimestampMsForPlayback(
  overlay: RealtimeOverlay | null,
  playbackState: HlsPlaybackState | null | undefined,
) {
  return parseTimestampMs(
    getOverlayFrameForPlayback(overlay, playbackState)?.absolute_timestamp,
  );
}

function getFocusReasonText(focus: RealtimeFocusState | null | undefined) {
  if (focus?.last_switch_reason === null || focus?.last_switch_reason === undefined) {
    return "Operator focus stable";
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

function applySocketMessage(
  snapshot: RealtimeDashboardSnapshot,
  message: RealtimeSocketMessage,
) {
  switch (message.type) {
    case "channel.updated":
      return {
        ...snapshot,
        channels: upsertChannel(snapshot.channels, message.channel),
      };
    case "event.created":
      return {
        ...snapshot,
        events: [message.event, ...snapshot.events].slice(0, MAX_EVENTS),
      };
    case "media.status.changed":
      return {
        ...snapshot,
        media: upsertMedia(snapshot.media, message.media),
      };
    default:
      return snapshot;
  }
}

function getNextDashboardRefreshDelayMs(snapshot: RealtimeDashboardSnapshot) {
  const refreshClockMs = parseTimestampMs(snapshot.server_time) ?? Date.now();
  const expiringMediaRefreshDelays = snapshot.media
    .map((descriptor) => parseTimestampMs(descriptor.expires_at))
    .filter((expiresAtMs): expiresAtMs is number => expiresAtMs !== null)
    .map((expiresAtMs) =>
      expiresAtMs - refreshClockMs - DASHBOARD_REFRESH_BEFORE_EXPIRY_MS,
    );

  const nextExpiryRefreshDelayMs =
    expiringMediaRefreshDelays.length === 0
      ? DASHBOARD_REFRESH_INTERVAL_MS
      : Math.min(...expiringMediaRefreshDelays, DASHBOARD_REFRESH_INTERVAL_MS);

  return Math.max(0, nextExpiryRefreshDelayMs);
}

export function RealtimePage({ accessToken }: RealtimePageProps) {
  const [dashboard, setDashboard] = useState<RealtimeDashboardSnapshot | null>(null);
  const [activeCameraId, setActiveCameraId] = useState<number | null>(null);
  const [overlaysByCameraId, setOverlaysByCameraId] = useState<
    Record<number, RealtimeOverlay | null>
  >({});
  const [isDashboardLoading, setIsDashboardLoading] = useState(true);
  const [overlayLoadingByCameraId, setOverlayLoadingByCameraId] = useState<
    Record<number, boolean>
  >({});
  const [isFocusUpdating, setIsFocusUpdating] = useState(false);
  const [isSocketStale, setIsSocketStale] = useState(false);
  const [isStaleSurfaceVisible, setIsStaleSurfaceVisible] = useState(false);
  const [isCompactViewport, setIsCompactViewport] = useState(
    isCompactDetailViewport(),
  );
  const [isEventDrawerOpen, setIsEventDrawerOpen] = useState(false);
  const [dashboardError, setDashboardError] = useState<string | null>(null);
  const [overlayErrorsByCameraId, setOverlayErrorsByCameraId] = useState<
    Record<number, string | null>
  >({});
  const [focusError, setFocusError] = useState<string | null>(null);
  const [focusNotice, setFocusNotice] = useState<string | null>(null);
  const [socketError, setSocketError] = useState<string | null>(null);
  const [mediaFailures, setMediaFailures] = useState<Record<string, true>>({});
  const [dashboardRefreshKey, setDashboardRefreshKey] = useState(0);
  const [dashboardRefreshDueAtMs, setDashboardRefreshDueAtMs] = useState<number | null>(
    null,
  );
  const [playbackStateByCameraId, setPlaybackStateByCameraId] = useState<
    Record<number, HlsPlaybackState | null>
  >({});
  const activeCameraIdRef = useRef<number | null>(null);
  const dashboardRef = useRef<RealtimeDashboardSnapshot | null>(null);
  const focusRef = useRef<RealtimeFocusState | null>(null);
  const isSocketStaleRef = useRef(false);
  const focusUpdateInFlightRef = useRef(false);
  const overlaysByCameraIdRef = useRef<Record<number, RealtimeOverlay | null>>({});
  const overlayWindowEndMsByCameraRef = useRef<Record<number, number | null>>({});
  const overlayRequestEpochsRef = useRef<Record<number, number>>({});
  const overlayAbortControllersRef = useRef<Record<number, AbortController>>({});
  const reconnectSnapshotEpochRef = useRef<number | null>(null);
  const socketStaleEpochRef = useRef(0);
  const dashboardCameraIds = dashboard?.channels.map((channel) => channel.camera_id) ?? [];
  const dashboardCameraIdsKey = dashboardCameraIds.join(",");

  useEffect(() => {
    activeCameraIdRef.current = activeCameraId;
  }, [activeCameraId]);

  useEffect(() => {
    dashboardRef.current = dashboard;
    focusRef.current = dashboard?.focus ?? null;
  }, [dashboard]);

  useEffect(() => {
    overlaysByCameraIdRef.current = overlaysByCameraId;
  }, [overlaysByCameraId]);

  useEffect(() => {
    const handleResize = () => {
      setIsCompactViewport(isCompactDetailViewport());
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

  useEffect(() => {
    if (dashboardRefreshDueAtMs === null) {
      return;
    }

    const refreshTimer = window.setTimeout(() => {
      setDashboardRefreshKey((currentKey) => currentKey + 1);
      setDashboardRefreshDueAtMs(Date.now() + DASHBOARD_REFRESH_INTERVAL_MS);
    }, Math.max(0, dashboardRefreshDueAtMs - Date.now()));

    return () => {
      window.clearTimeout(refreshTimer);
    };
  }, [dashboardRefreshDueAtMs]);

  useEffect(() => {
    let isCurrent = true;
    const abortController = new AbortController();

    async function loadDashboard() {
      setIsDashboardLoading(true);
      setDashboardError(null);

      try {
        const fetchedDashboard = await getRealtimeDashboard(accessToken, {
          signal: abortController.signal,
        });

        if (!isCurrent) {
          return;
        }

        const currentSnapshot = dashboardRef.current;
        const nextDashboard = applyRefreshSnapshot(currentSnapshot, fetchedDashboard);

        dashboardRef.current = nextDashboard;
        focusRef.current = nextDashboard.focus;
        nextDashboard.channels.forEach((channel) => {
          overlayWindowEndMsByCameraRef.current[channel.camera_id] = getFreshClockMs(
            parseTimestampMs(nextDashboard.server_time),
            overlayWindowEndMsByCameraRef.current[channel.camera_id],
          );
        });
        setDashboardRefreshDueAtMs(
          Date.now() + getNextDashboardRefreshDelayMs(nextDashboard),
        );
        setDashboard(nextDashboard);
        setActiveCameraId(resolveFocusCameraId(nextDashboard.focus, nextDashboard.channels));

        if (
          reconnectSnapshotEpochRef.current !== null &&
          reconnectSnapshotEpochRef.current === socketStaleEpochRef.current &&
          !isSocketStaleRef.current
        ) {
          reconnectSnapshotEpochRef.current = null;
          setIsStaleSurfaceVisible(false);
        }
      } catch (error) {
        if (!isCurrent) {
          return;
        }

        setDashboardError(formatErrorMessage(error));

        if (dashboardRef.current === null) {
          setDashboard(null);
          setActiveCameraId(null);
          setDashboardRefreshDueAtMs(null);
          overlayWindowEndMsByCameraRef.current = {};
          overlaysByCameraIdRef.current = {};
          Object.values(overlayAbortControllersRef.current).forEach((controller) => {
            controller.abort();
          });
          overlayAbortControllersRef.current = {};
          overlayRequestEpochsRef.current = {};
          setOverlaysByCameraId({});
          setOverlayErrorsByCameraId({});
          setOverlayLoadingByCameraId({});
        }
      } finally {
        if (isCurrent) {
          setIsDashboardLoading(false);
        }
      }
    }

    void loadDashboard();

    return () => {
      isCurrent = false;
      abortController.abort();
    };
  }, [accessToken, dashboardRefreshKey]);

  function refreshOverlayForCamera(cameraId: number) {
    const requestEpoch = (overlayRequestEpochsRef.current[cameraId] ?? 0) + 1;
    overlayRequestEpochsRef.current[cameraId] = requestEpoch;

    overlayAbortControllersRef.current[cameraId]?.abort();
    const abortController = new AbortController();
    overlayAbortControllersRef.current[cameraId] = abortController;

    setOverlayLoadingByCameraId((currentState) => ({
      ...currentState,
      [cameraId]: true,
    }));
    setOverlayErrorsByCameraId((currentState) => ({
      ...currentState,
      [cameraId]: null,
    }));

    const overlayWindow = buildOverlayWindow(
      overlayWindowEndMsByCameraRef.current[cameraId] ?? null,
    );

    void refreshRealtimeOverlay(cameraId, accessToken, overlayWindow, {
      signal: abortController.signal,
    })
      .then((nextOverlay) => {
        if (
          abortController.signal.aborted ||
          overlayRequestEpochsRef.current[cameraId] !== requestEpoch
        ) {
          return;
        }

        setOverlaysByCameraId((currentState) => ({
          ...currentState,
          [cameraId]: nextOverlay,
        }));
        overlayWindowEndMsByCameraRef.current[cameraId] = advanceOverlayWindowEndMs(
          overlayWindowEndMsByCameraRef.current[cameraId] ?? null,
          getLatestOverlayFrameTimestampMs(nextOverlay),
          Date.now(),
        );
      })
      .catch((error: unknown) => {
        if (
          abortController.signal.aborted ||
          overlayRequestEpochsRef.current[cameraId] !== requestEpoch
        ) {
          return;
        }

        setOverlaysByCameraId((currentState) => ({
          ...currentState,
          [cameraId]: null,
        }));
        setOverlayErrorsByCameraId((currentState) => ({
          ...currentState,
          [cameraId]: formatErrorMessage(error),
        }));
      })
      .finally(() => {
        if (overlayRequestEpochsRef.current[cameraId] !== requestEpoch) {
          return;
        }

        setOverlayLoadingByCameraId((currentState) => ({
          ...currentState,
          [cameraId]: false,
        }));
        delete overlayAbortControllersRef.current[cameraId];
      });
  }

  useEffect(() => {
    return () => {
      Object.values(overlayAbortControllersRef.current).forEach((controller) => {
        controller.abort();
      });
    };
  }, []);

  useEffect(() => {
    if (dashboard === null) {
      Object.values(overlayAbortControllersRef.current).forEach((controller) => {
        controller.abort();
      });
      overlayAbortControllersRef.current = {};
      overlayRequestEpochsRef.current = {};
      overlayWindowEndMsByCameraRef.current = {};
      overlaysByCameraIdRef.current = {};
      setOverlaysByCameraId({});
      setOverlayErrorsByCameraId({});
      setOverlayLoadingByCameraId({});
      return;
    }

    const activeCameraIds = new Set(dashboardCameraIds);
    dashboard.channels.forEach((channel) => {
      overlayWindowEndMsByCameraRef.current[channel.camera_id] = getFreshClockMs(
        parseTimestampMs(dashboard.server_time),
        overlayWindowEndMsByCameraRef.current[channel.camera_id],
      );
      refreshOverlayForCamera(channel.camera_id);
    });

    setOverlaysByCameraId((currentState) =>
      Object.fromEntries(
        Object.entries(currentState).filter(([cameraId]) =>
          activeCameraIds.has(Number(cameraId)),
        ),
      ),
    );
    setOverlayErrorsByCameraId((currentState) =>
      Object.fromEntries(
        Object.entries(currentState).filter(([cameraId]) =>
          activeCameraIds.has(Number(cameraId)),
        ),
      ),
    );
    setOverlayLoadingByCameraId((currentState) =>
      Object.fromEntries(
        Object.entries(currentState).filter(([cameraId]) =>
          activeCameraIds.has(Number(cameraId)),
        ),
      ),
    );

    Object.entries(overlayAbortControllersRef.current).forEach(([cameraId, controller]) => {
      if (!activeCameraIds.has(Number(cameraId))) {
        controller.abort();
        delete overlayAbortControllersRef.current[Number(cameraId)];
        delete overlayRequestEpochsRef.current[Number(cameraId)];
        delete overlayWindowEndMsByCameraRef.current[Number(cameraId)];
      }
    });
  }, [accessToken, dashboard?.server_time, dashboardCameraIdsKey]);

  useEffect(() => {
    if (dashboard?.ws_ticket === undefined) {
      return;
    }

    let isCurrent = true;
    let closeConnection = () => {};
    setSocketError(null);

    void connectRealtimeSocket({
      onMalformedMessage: () => {
        // Task 7 owns malformed-frame UX. Keep the stream resilient here.
      },
      onMessage: (message) => {
        if (!isCurrent) {
          return;
        }

        if (message.type === "focus.updated") {
          const currentFocus = focusRef.current;

          if (shouldIgnoreIncomingFocus(currentFocus, message.focus)) {
            return;
          }

          const currentSnapshot = dashboardRef.current;

          if (currentSnapshot === null) {
            return;
          }

          const nextSnapshot = applyFocusState(currentSnapshot, message.focus);

          dashboardRef.current = nextSnapshot;
          focusRef.current = nextSnapshot.focus;
          setFocusNotice(null);
          setDashboard(nextSnapshot);
          setActiveCameraId(resolveFocusCameraId(nextSnapshot.focus, nextSnapshot.channels));
          return;
        }

        if (message.type === "overlay.updated") {
          overlayWindowEndMsByCameraRef.current[message.camera_id] = advanceOverlayWindowEndMs(
            overlayWindowEndMsByCameraRef.current[message.camera_id] ?? null,
            getLatestOverlayFrameTimestampMs(
              overlaysByCameraIdRef.current[message.camera_id] ?? null,
            ),
            Date.now(),
          );
          refreshOverlayForCamera(message.camera_id);
          return;
        }

        const currentSnapshot = dashboardRef.current;

        if (currentSnapshot === null) {
          return;
        }

        const nextSnapshot = applySocketMessage(currentSnapshot, message);

        if (nextSnapshot !== currentSnapshot) {
          dashboardRef.current = nextSnapshot;
          setDashboard(nextSnapshot);
        }
      },
      onSnapshotRefreshRequired: ({ message, reason }) => {
        if (reason === "reconnected") {
          reconnectSnapshotEpochRef.current = socketStaleEpochRef.current;
          setIsStaleSurfaceVisible(true);
        }

        if (message?.snapshot !== undefined) {
          const currentSnapshot = dashboardRef.current;
          const nextSnapshot = applyRefreshSnapshot(currentSnapshot, message.snapshot, {
            preserveCurrentSocketTicket: reason === "server-requested",
          });

          dashboardRef.current = nextSnapshot;
          focusRef.current = nextSnapshot.focus;
          nextSnapshot.channels.forEach((channel) => {
            overlayWindowEndMsByCameraRef.current[channel.camera_id] = getFreshClockMs(
              parseTimestampMs(nextSnapshot.server_time),
              overlayWindowEndMsByCameraRef.current[channel.camera_id],
            );
          });
          setDashboardRefreshDueAtMs(
            Date.now() + getNextDashboardRefreshDelayMs(nextSnapshot),
          );
          setDashboard(nextSnapshot);
          setActiveCameraId(
            resolveFocusCameraId(nextSnapshot.focus, nextSnapshot.channels),
          );

          if (
            reconnectSnapshotEpochRef.current !== null &&
            reconnectSnapshotEpochRef.current === socketStaleEpochRef.current &&
            !isSocketStaleRef.current
          ) {
            reconnectSnapshotEpochRef.current = null;
            setIsStaleSurfaceVisible(false);
          }
          return;
        }

        setDashboardRefreshKey((currentKey) => currentKey + 1);
      },
      onStaleStateChange: (nextIsStale) => {
        isSocketStaleRef.current = nextIsStale;
        setIsSocketStale(nextIsStale);
        if (nextIsStale) {
          socketStaleEpochRef.current += 1;
          setIsStaleSurfaceVisible(true);
        }
      },
      ticket: dashboard.ws_ticket,
    }).then((connection) => {
      if (!isCurrent) {
        connection.close(1000, "page unmounted");
        return;
      }

      closeConnection = () => {
        connection.close(1000, "page unmounted");
      };
    }).catch((error: unknown) => {
      if (!isCurrent) {
        return;
      }

      setSocketError(formatErrorMessage(error));
      isSocketStaleRef.current = true;
      setIsSocketStale(true);
      socketStaleEpochRef.current += 1;
      setIsStaleSurfaceVisible(true);
    });

    return () => {
      isCurrent = false;
      closeConnection();
    };
  }, [dashboard?.ws_ticket]);

  async function submitFocusUpdate(
    payload: RealtimeFocusUpdate,
    optimisticCameraId: number | null,
  ) {
    if (focusUpdateInFlightRef.current) {
      return;
    }

    focusUpdateInFlightRef.current = true;
    const previousCameraId = activeCameraIdRef.current;

    setIsFocusUpdating(true);
    setFocusError(null);
    setFocusNotice(null);

    if (optimisticCameraId !== null) {
      setActiveCameraId(optimisticCameraId);
    }

    try {
      const nextFocus = await patchRealtimeFocus(accessToken, payload);
      const currentSnapshot = dashboardRef.current;

      if (currentSnapshot !== null) {
        const nextSnapshot = applyFocusState(currentSnapshot, nextFocus);

        dashboardRef.current = nextSnapshot;
        focusRef.current = nextSnapshot.focus;
        setDashboard(nextSnapshot);
      }

      setDashboardRefreshKey((currentKey) => currentKey + 1);
    } catch (error) {
      setFocusError(formatErrorMessage(error));
      setActiveCameraId(previousCameraId);
    } finally {
      focusUpdateInFlightRef.current = false;
      setIsFocusUpdating(false);
    }
  }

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
    void submitFocusUpdate(
      {
        auto_follow_enabled: true,
        camera_id: cameraId,
        mode: "manual_with_auto_follow",
      },
      cameraId,
    );
  }

  function handleLockMainChannel() {
    if (activeCameraIdRef.current === null) {
      return;
    }

    void submitFocusUpdate(
      {
        auto_follow_enabled: false,
        camera_id: activeCameraIdRef.current,
        mode: "manual_locked",
      },
      activeCameraIdRef.current,
    );
  }

  function handleResumeAutoFollow() {
    if (activeCameraIdRef.current === null) {
      return;
    }

    void submitFocusUpdate(
      {
        auto_follow_enabled: true,
        mode: "auto_follow",
      },
      activeCameraIdRef.current,
    );
  }

  function handleEventFocus(event: RealtimeEvent) {
    if (event.camera_id === null) {
      return;
    }

    if (focusUpdateInFlightRef.current) {
      return;
    }

    if (isManualLockActive(focusRef.current)) {
      setFocusNotice(
        "Manual lock is active. Resume auto-follow before focusing from the event stream.",
      );
      return;
    }

    if (isCompactViewport) {
      setIsEventDrawerOpen(false);
    }

    void submitFocusUpdate(
      {
        auto_follow_enabled: true,
        camera_id: event.camera_id,
        mode: "manual_with_auto_follow",
      },
      event.camera_id,
    );
  }

  function handleReturnToManualCamera() {
    const returnCameraId = dashboardRef.current?.focus.return_camera_id ?? null;

    if (returnCameraId === null) {
      return;
    }

    void submitFocusUpdate(
      {
        auto_follow_enabled: true,
        camera_id: returnCameraId,
        mode: "manual_with_auto_follow",
      },
      returnCameraId,
    );
  }

  const channels = dashboard?.channels ?? [];
  const activeChannel = findChannel(channels, activeCameraId);
  const primaryMedia =
    findMedia(dashboard?.media ?? [], activeCameraId, "primary") ??
    findMedia(dashboard?.media ?? [], activeCameraId, "tile");
  const secondaryChannels = channels.filter(
    (channel) => channel.camera_id !== activeCameraId,
  );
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
    "No active monitoring result is bound to this camera.";
  const effectiveActiveOverlay = activeOverlayStatus === "ready" ? activeOverlay : null;
  const effectiveLatestOverlayFrame = getOverlayFrameForPlayback(
    effectiveActiveOverlay,
    activePlaybackState,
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
            <p className="page__eyebrow">Combined incident feed</p>
            <h3 className="realtime-section-title" id={sectionId}>
              Realtime event and detail stack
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
            <h4 className="detail-stack__title">Realtime event stream</h4>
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
                                Focus recommended
                              </span>
                            ) : null}
                          </div>
                          <p className="event-feed__title">{event.title}</p>
                          {event.detail === null ? null : (
                            <p className="event-feed__detail">{event.detail}</p>
                          )}
                          <p className="event-feed__meta">
                            {eventChannel?.display_name ?? "Channel unavailable"} ·{" "}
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
              <h4 className="detail-stack__title">Selected channel detail</h4>
              {activeHistoryHandoffUrl === null ? null : (
                <a
                  className="session-button session-button--secondary detail-stack__history-link"
                  href={activeHistoryHandoffUrl}
                >
                  Open history handoff
                </a>
              )}
            </div>
            <dl className="detail-stack__summary">
              <div>
                <dt>Channel</dt>
                <dd>{activeChannel?.display_name ?? "Unavailable"}</dd>
              </div>
              <div>
                <dt>Stream</dt>
                <dd>{formatStatusValue(activeChannel?.stream_status)}</dd>
              </div>
              <div>
                <dt>Recording</dt>
                <dd>{formatStatusValue(activeChannel?.recording_health)}</dd>
              </div>
              <div>
                <dt>Freshness</dt>
                <dd>{formatStatusValue(activeChannel?.result_freshness)}</dd>
              </div>
              <div>
                <dt>Analysis</dt>
                <dd>{formatAnalysisStateLabel(activeChannel?.analysis_state)}</dd>
              </div>
              <div>
                <dt>Overlay</dt>
                <dd>{formatStatusValue(activeOverlayStatus)}</dd>
              </div>
              <div>
                <dt>Latest overlay frame</dt>
                <dd>{formatTimestamp(effectiveLatestOverlayFrame?.absolute_timestamp)}</dd>
              </div>
              <div>
                <dt>Focus reason</dt>
                <dd>{focusReasonText}</dd>
              </div>
            </dl>

            {latestEventForActiveChannel === null ? null : (
              <div className="detail-stack__incident">
                <p className="detail-stack__incident-label">Active incident</p>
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
          <p className="page__eyebrow">Phase 6 realtime dashboard</p>
          <h2 className="page__title">Control Tower Dashboard</h2>
        </div>
        <div className="realtime-page__lead-actions">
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
              {isEventDrawerOpen ? "Close event stream" : "Open event stream"}
            </button>
          ) : null}
          <code className="page__route">/realtime</code>
        </div>
      </div>

      <p className="page__description">
        One dominant analysis channel, fifteen live secondaries, operator focus
        controls, and a single realtime event stack for active incidents.
      </p>

      {dashboardError === null ? null : (
        <p role="alert">Failed to load control tower snapshot: {dashboardError}</p>
      )}

      {focusError === null ? null : (
        <p role="alert">Failed to update focus controls: {focusError}</p>
      )}

      {socketError === null ? null : (
        <p role="alert">Realtime socket offline: {socketError}</p>
      )}

      {isDashboardLoading && dashboard === null ? (
        <p>Loading control tower snapshot...</p>
      ) : null}

      {!isDashboardLoading && channels.length === 0 ? (
        <p>No channels are available for the realtime control tower.</p>
      ) : null}

      {channels.length > 0 ? (
        <div className="realtime-dashboard">
          <section
            aria-labelledby="device-state-rail-heading"
            className="realtime-dashboard__rail"
          >
            <div className="realtime-section-header">
              <div>
                <p className="page__eyebrow">Channel state</p>
                <h3 className="realtime-section-title" id="device-state-rail-heading">
                  Device state rail
                </h3>
              </div>
              <span className="realtime-badge">
                {isSocketStale ? "Socket stale" : "Socket live"}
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
                            Session {channel.active_stream_session_id ?? "offline"}
                          </p>
                        </div>
                        <span className="channel-rail__alerts">
                          {channel.alert_count} alerts
                        </span>
                      </div>

                      <dl className="channel-rail__status-grid">
                        <div>
                          <dt>Stream</dt>
                          <dd>{formatStatusValue(channel.stream_status)}</dd>
                        </div>
                        <div>
                          <dt>Recording</dt>
                          <dd>{formatStatusValue(channel.recording_health)}</dd>
                        </div>
                        <div>
                          <dt>Freshness</dt>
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
                            {`Focus ${channel.display_name}`}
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
                <p className="page__eyebrow">Operator focus</p>
                <h3
                  className="realtime-section-title"
                  id="main-analysis-workspace-heading"
                >
                  Main analysis workspace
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
                    Return to {returnChannel.display_name}
                  </button>
                ) : null}
                {isManualLockActive(dashboard?.focus) ? (
                  <button
                    className="session-button"
                    disabled={isFocusUpdating}
                    onClick={handleResumeAutoFollow}
                    type="button"
                  >
                    Resume auto-follow
                  </button>
                ) : (
                  <button
                    className="session-button"
                    disabled={activeCameraId === null || isFocusUpdating}
                    onClick={handleLockMainChannel}
                    type="button"
                  >
                    Lock main channel
                  </button>
                )}
              </div>
            </div>

            {isStaleSurfaceVisible && dashboard !== null ? (
              <div className="realtime-stale-banner" role="status">
                <p className="realtime-stale-banner__eyebrow">Snapshot hold</p>
                <p className="realtime-stale-banner__copy">
                  Showing the last synchronized snapshot while the realtime feed
                  reconnects.
                </p>
              </div>
            ) : null}

            <article className="primary-stage">
              <div className="primary-stage__header">
                <div>
                  <p className="primary-stage__eyebrow">Primary analysis channel</p>
                  <h4 className="primary-stage__title">
                    {activeChannel?.display_name ?? "Awaiting channel focus"}
                  </h4>
                </div>

                <dl className="primary-stage__metrics">
                  <div>
                    <dt>Recording</dt>
                    <dd>{formatStatusValue(activeChannel?.recording_health)}</dd>
                  </div>
                  <div>
                    <dt>Freshness</dt>
                    <dd>{formatStatusValue(activeChannel?.result_freshness)}</dd>
                  </div>
                  <div>
                    <dt>Track load</dt>
                    <dd>{effectiveLatestTrackCount}</dd>
                  </div>
                </dl>
              </div>

              <div className="primary-stage__surface">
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
                {effectiveActiveOverlay === null ? null : (
                  <RealtimeOverlayLayer
                    ariaLabel="Primary overlay layer"
                    className="primary-stage__overlay"
                    frameTimestampMs={getOverlayFrameTimestampMsForPlayback(
                      effectiveActiveOverlay,
                      activePlaybackState,
                    )}
                    overlay={effectiveActiveOverlay}
                  />
                )}

                <div className="primary-stage__hud">
                  <div>
                    <p className="primary-stage__hud-label">Overlay window</p>
                    <p className="primary-stage__hud-value">
                      {dashboard === null
                        ? "Synchronizing"
                        : formatTimestamp(buildOverlayWindow(activeOverlayWindowEndMs).end)}
                    </p>
                  </div>
                  <div>
                    <p className="primary-stage__hud-label">Detections</p>
                    <p className="primary-stage__hud-value">{effectiveLatestDetectionCount}</p>
                  </div>
                  <div>
                    <p className="primary-stage__hud-label">Tracks</p>
                    <p className="primary-stage__hud-value">{effectiveLatestTrackCount}</p>
                  </div>
                  <div>
                    <p className="primary-stage__hud-label">Alignment warnings</p>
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
                  Failed to refresh overlay: {activeOverlayError}
                </p>
              )}

              {isActiveMediaDegraded ? (
                <p className="primary-stage__status" role="status">
                  Playback degraded for the selected channel. Other channels remain
                  live.
                </p>
              ) : null}

              {isActiveOverlayLoading ? (
                <p className="primary-stage__status">Refreshing overlay summary...</p>
              ) : null}
            </article>

            <div className="secondary-strip">
              {secondaryChannels.map((channel) => {
                const tileMediaFailureKey = getMediaFailureKey(channel.camera_id, "tile");
                const isTileMediaDegraded =
                  tileMediaFailureKey !== null &&
                  mediaFailures[tileMediaFailureKey] === true;
                const isSecondaryOverlayReady = channel.overlay_status === "ready";
                const secondaryOverlay =
                  overlaysByCameraId[channel.camera_id] ?? null;
                const effectiveSecondaryOverlay =
                  isSecondaryOverlayReady ? secondaryOverlay : null;
                const latestTrackSummary = formatSummaryCount(
                  isSecondaryOverlayReady ? channel.latest_track_count : 0,
                  "track",
                  "tracks",
                );
                const latestDetectionSummary = formatSummaryCount(
                  isSecondaryOverlayReady ? channel.latest_detection_count : 0,
                  "detection",
                  "detections",
                );

                return (
                  <button
                    key={channel.camera_id}
                    aria-label={`Promote ${channel.display_name} to primary analysis`}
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
                      <HlsVideo
                        aria-label={`Secondary channel video ${channel.display_name}`}
                        autoPlay
                        className="secondary-tile__video"
                        media={findMedia(dashboard?.media ?? [], channel.camera_id, "tile")}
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
                      {effectiveSecondaryOverlay === null ? null : (
                        <RealtimeOverlayLayer
                          ariaLabel={`Secondary overlay layer ${channel.display_name}`}
                          className="primary-stage__overlay"
                          frameTimestampMs={getOverlayFrameTimestampMsForPlayback(
                            effectiveSecondaryOverlay,
                            playbackStateByCameraId[channel.camera_id] ?? null,
                          )}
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
                        {isSecondaryOverlayReady && channel.focus_recommended ? (
                          <span className="secondary-tile__summary-hint">
                            Focus recommended
                          </span>
                        ) : null}
                      </div>
                      {isTileMediaDegraded ? (
                        <span className="secondary-tile__status">
                          Playback degraded
                        </span>
                      ) : null}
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
