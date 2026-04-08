import { useEffect, useRef, useState } from "react";

import {
  getDemoDatasetDiagnostics,
  type DemoDatasetDiagnostics,
} from "../system/demoDatasetApi";

import { getRealtimeDashboard, patchRealtimeFocus } from "./realtimeApi";
import { connectRealtimeSocket } from "./realtimeSocket";
import type {
  RealtimeChannelSummary,
  RealtimeDashboardSnapshot,
  RealtimeFocusState,
  RealtimeFocusUpdate,
  RealtimeMediaDescriptor,
  RealtimeSocketMessage,
} from "./types";

const MAX_EVENTS = 18;
const DASHBOARD_REFRESH_INTERVAL_MS = 30_000;
const DASHBOARD_REFRESH_BEFORE_EXPIRY_MS = 5_000;

function formatErrorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Request failed.";
}

function parseTimestampMs(timestamp: string | null | undefined) {
  if (timestamp === null || timestamp === undefined) {
    return null;
  }

  const parsed = Date.parse(timestamp);

  return Number.isNaN(parsed) ? null : parsed;
}

function isManualLockActive(focus: RealtimeFocusState | null | undefined) {
  return focus?.mode === "manual_locked" && focus.locked_camera_id !== null;
}

function isEquivalentFocusState(
  left: RealtimeFocusState | null | undefined,
  right: RealtimeFocusState | null | undefined,
) {
  if (left === null || left === undefined || right === null || right === undefined) {
    return left === right;
  }

  return (
    left.mode === right.mode &&
    left.auto_follow_enabled === right.auto_follow_enabled &&
    left.camera_id === right.camera_id &&
    left.locked_camera_id === right.locked_camera_id
  );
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

function canPromoteMediaToPrimaryStage(
  media: RealtimeMediaDescriptor | null | undefined,
) {
  return media !== null && media !== undefined && media.status !== "standby";
}

function applyFocusState(
  snapshot: RealtimeDashboardSnapshot,
  focus: RealtimeFocusState,
) {
  const focusedCameraId = resolveFocusCameraId(focus, snapshot.channels);
  const nextPrimaryMedia =
    findMedia(snapshot.media, focusedCameraId, "primary") ??
    findMedia(snapshot.media, focusedCameraId, "tile");
  if (!canPromoteMediaToPrimaryStage(nextPrimaryMedia)) {
    return {
      ...snapshot,
      channels: snapshot.channels.map((channel) => ({
        ...channel,
        focused: channel.camera_id === focusedCameraId,
      })),
      focus,
    };
  }

  const currentPrimaryMedia =
    snapshot.media.find((descriptor) => descriptor.profile === "primary") ?? null;
  const currentPrimaryCameraId = currentPrimaryMedia?.camera_id ?? null;
  let nextMedia = snapshot.media.filter((descriptor) => {
    if (
      focusedCameraId !== null &&
      descriptor.camera_id === focusedCameraId &&
      descriptor.profile === "tile"
    ) {
      return false;
    }

    return !(
      currentPrimaryCameraId !== null &&
      currentPrimaryCameraId !== focusedCameraId &&
      descriptor.camera_id === currentPrimaryCameraId &&
      descriptor.profile === "primary"
    );
  });

  if (
    currentPrimaryMedia !== null &&
    currentPrimaryCameraId !== null &&
    currentPrimaryCameraId !== focusedCameraId &&
    findMedia(nextMedia, currentPrimaryCameraId, "tile") === null
  ) {
    nextMedia = upsertMedia(nextMedia, {
      ...currentPrimaryMedia,
      profile: "tile",
    });
  }

  if (nextPrimaryMedia !== null) {
    nextMedia = upsertMedia(nextMedia, {
      ...nextPrimaryMedia,
      profile: "primary",
    });
  }

  return {
    ...snapshot,
    channels: snapshot.channels.map((channel) => ({
      ...channel,
      focused: channel.camera_id === focusedCameraId,
    })),
    focus,
    media: nextMedia,
  };
}

function resolvePrimaryStageCameraId(
  snapshot: RealtimeDashboardSnapshot,
  previousActiveCameraId: number | null,
) {
  const focusedCameraId = resolveFocusCameraId(snapshot.focus, snapshot.channels);
  const focusedPrimaryMedia =
    findMedia(snapshot.media, focusedCameraId, "primary") ??
    findMedia(snapshot.media, focusedCameraId, "tile");
  if (canPromoteMediaToPrimaryStage(focusedPrimaryMedia)) {
    return focusedCameraId;
  }

  const previousPrimaryMedia =
    findMedia(snapshot.media, previousActiveCameraId, "primary") ??
    findMedia(snapshot.media, previousActiveCameraId, "tile");
  if (previousPrimaryMedia !== null) {
    return previousActiveCameraId;
  }

  return focusedCameraId;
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

function applyRefreshSnapshot(
  currentSnapshot: RealtimeDashboardSnapshot | null,
  nextSnapshot: RealtimeDashboardSnapshot,
  options: {
    preserveCurrentSocketTicket?: boolean;
    protectedFocus?: RealtimeFocusState | null;
  } = {},
) {
  const currentFocus = currentSnapshot?.focus ?? null;
  const protectedFocus = options.protectedFocus ?? null;
  const shouldPreserveProtectedFocus =
    protectedFocus !== null &&
    !isEquivalentFocusState(protectedFocus, nextSnapshot.focus);
  const shouldPreserveCurrentFocus =
    !shouldPreserveProtectedFocus &&
    currentFocus !== null &&
    shouldIgnoreIncomingFocus(currentFocus, nextSnapshot.focus);
  const effectiveFocus =
    shouldPreserveProtectedFocus && protectedFocus !== null
      ? protectedFocus
      : shouldPreserveCurrentFocus && currentFocus !== null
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
  const snapshotWithFocus =
    shouldPreserveProtectedFocus || shouldPreserveCurrentFocus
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

export type OverlayUpdateSignal = {
  cameraId: number;
  sequence: number;
};

export function useRealtimeDashboard(accessToken: string) {
  const [dashboard, setDashboard] = useState<RealtimeDashboardSnapshot | null>(null);
  const [activeCameraId, setActiveCameraId] = useState<number | null>(null);
  const [isDashboardLoading, setIsDashboardLoading] = useState(true);
  const [isFocusUpdating, setIsFocusUpdating] = useState(false);
  const [isSocketStale, setIsSocketStale] = useState(false);
  const [isStaleSurfaceVisible, setIsStaleSurfaceVisible] = useState(false);
  const [dashboardError, setDashboardError] = useState<string | null>(null);
  const [focusError, setFocusError] = useState<string | null>(null);
  const [focusNotice, setFocusNotice] = useState<string | null>(null);
  const [socketError, setSocketError] = useState<string | null>(null);
  const [dashboardRefreshKey, setDashboardRefreshKey] = useState(0);
  const [dashboardRefreshDueAtMs, setDashboardRefreshDueAtMs] = useState<number | null>(
    null,
  );
  const [demoDatasetDiagnostics, setDemoDatasetDiagnostics] =
    useState<DemoDatasetDiagnostics | null>(null);
  const [overlayUpdateSignal, setOverlayUpdateSignal] = useState<OverlayUpdateSignal | null>(
    null,
  );
  const activeCameraIdRef = useRef<number | null>(null);
  const dashboardRef = useRef<RealtimeDashboardSnapshot | null>(null);
  const focusRef = useRef<RealtimeFocusState | null>(null);
  const pendingConfirmedFocusRef = useRef<RealtimeFocusState | null>(null);
  const isSocketStaleRef = useRef(false);
  const focusUpdateInFlightRef = useRef(false);
  const reconnectSnapshotEpochRef = useRef<number | null>(null);
  const socketStaleEpochRef = useRef(0);

  useEffect(() => {
    activeCameraIdRef.current = activeCameraId;
  }, [activeCameraId]);

  useEffect(() => {
    dashboardRef.current = dashboard;
    focusRef.current = dashboard?.focus ?? null;
  }, [dashboard]);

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
    setDemoDatasetDiagnostics(null);

    async function loadDemoDatasetDiagnostics() {
      try {
        const nextDiagnostics = await getDemoDatasetDiagnostics(accessToken);
        if (!isCurrent) {
          return;
        }
        setDemoDatasetDiagnostics(nextDiagnostics);
      } catch {
        if (!isCurrent) {
          return;
        }
        setDemoDatasetDiagnostics(null);
      }
    }

    void loadDemoDatasetDiagnostics();

    return () => {
      isCurrent = false;
    };
  }, [accessToken]);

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
        const nextDashboard = applyRefreshSnapshot(currentSnapshot, fetchedDashboard, {
          protectedFocus: pendingConfirmedFocusRef.current,
        });
        pendingConfirmedFocusRef.current = null;

        dashboardRef.current = nextDashboard;
        focusRef.current = nextDashboard.focus;
        setDashboardRefreshDueAtMs(
          Date.now() + getNextDashboardRefreshDelayMs(nextDashboard),
        );
        setDashboard(nextDashboard);
        setActiveCameraId(
          resolvePrimaryStageCameraId(nextDashboard, activeCameraIdRef.current),
        );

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
          if (
            pendingConfirmedFocusRef.current !== null &&
            !isEquivalentFocusState(pendingConfirmedFocusRef.current, message.focus)
          ) {
            pendingConfirmedFocusRef.current = null;
          }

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
          setActiveCameraId(
            resolvePrimaryStageCameraId(nextSnapshot, activeCameraIdRef.current),
          );
          return;
        }

        if (message.type === "overlay.updated") {
          setOverlayUpdateSignal((currentSignal) => ({
            cameraId: message.camera_id,
            sequence: (currentSignal?.sequence ?? 0) + 1,
          }));
          return;
        }

        const currentSnapshot = dashboardRef.current;

        if (currentSnapshot === null) {
          return;
        }

        const nextSnapshot = applySocketMessage(currentSnapshot, message);

        if (nextSnapshot !== currentSnapshot) {
          dashboardRef.current = nextSnapshot;
          focusRef.current = nextSnapshot.focus;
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
          setDashboardRefreshDueAtMs(
            Date.now() + getNextDashboardRefreshDelayMs(nextSnapshot),
          );
          setDashboard(nextSnapshot);
          setActiveCameraId(
            resolvePrimaryStageCameraId(nextSnapshot, activeCameraIdRef.current),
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
    })
      .then((connection) => {
        if (!isCurrent) {
          connection.close(1000, "page unmounted");
          return;
        }

        closeConnection = () => {
          connection.close(1000, "page unmounted");
        };
      })
      .catch((error: unknown) => {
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

  async function submitFocusUpdate(payload: RealtimeFocusUpdate) {
    if (focusUpdateInFlightRef.current) {
      return;
    }

    focusUpdateInFlightRef.current = true;

    setIsFocusUpdating(true);
    setFocusError(null);
    setFocusNotice(null);

    try {
      const nextFocus = await patchRealtimeFocus(accessToken, payload);
      const currentSnapshot = dashboardRef.current;

      if (currentSnapshot !== null) {
        const nextSnapshot = applyFocusState(currentSnapshot, nextFocus);

        pendingConfirmedFocusRef.current = nextFocus;
        dashboardRef.current = nextSnapshot;
        focusRef.current = nextSnapshot.focus;
        setDashboard(nextSnapshot);
        setActiveCameraId(
          resolvePrimaryStageCameraId(nextSnapshot, activeCameraIdRef.current),
        );
      }

      setDashboardRefreshKey((currentKey) => currentKey + 1);
    } catch (error) {
      setFocusError(formatErrorMessage(error));
    } finally {
      focusUpdateInFlightRef.current = false;
      setIsFocusUpdating(false);
    }
  }

  return {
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
  };
}
