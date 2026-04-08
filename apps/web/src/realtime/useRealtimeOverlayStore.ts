import { useEffect, useRef, useState } from "react";

import { refreshRealtimeOverlay } from "./realtimeApi";
import type { OverlayUpdateSignal } from "./useRealtimeDashboard";
import type {
  RealtimeDashboardSnapshot,
  RealtimeOverlay,
  RealtimeOverlayWindow,
} from "./types";

const OVERLAY_WINDOW_MS = 15_000;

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

function buildOverlayWindow(windowEndMs: number | null): RealtimeOverlayWindow {
  const endDate = windowEndMs === null ? new Date() : new Date(windowEndMs);
  const startDate = new Date(endDate.getTime() - OVERLAY_WINDOW_MS);

  return {
    start: startDate.toISOString(),
    end: endDate.toISOString(),
  };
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

function getLatestOverlayFrame(overlay: RealtimeOverlay | null) {
  if (overlay === null || overlay.frames.length === 0) {
    return null;
  }

  return overlay.frames[overlay.frames.length - 1] ?? null;
}

function getLatestOverlayFrameTimestampMs(overlay: RealtimeOverlay | null) {
  return parseTimestampMs(getLatestOverlayFrame(overlay)?.absolute_timestamp);
}

export function useRealtimeOverlayStore({
  accessToken,
  dashboard,
  liveCameraIds,
  overlayUpdateSignal,
}: {
  accessToken: string;
  dashboard: RealtimeDashboardSnapshot | null;
  liveCameraIds: number[];
  overlayUpdateSignal: OverlayUpdateSignal | null;
}) {
  const [overlaysByCameraId, setOverlaysByCameraId] = useState<
    Record<number, RealtimeOverlay | null>
  >({});
  const [overlayLoadingByCameraId, setOverlayLoadingByCameraId] = useState<
    Record<number, boolean>
  >({});
  const [overlayErrorsByCameraId, setOverlayErrorsByCameraId] = useState<
    Record<number, string | null>
  >({});
  const overlaysByCameraIdRef = useRef<Record<number, RealtimeOverlay | null>>({});
  const overlayWindowEndMsByCameraRef = useRef<Record<number, number | null>>({});
  const overlayRequestEpochsRef = useRef<Record<number, number>>({});
  const overlayAbortControllersRef = useRef<Record<number, AbortController>>({});
  const liveCameraIdsRef = useRef<Set<number>>(new Set());
  const dashboardCameraIds = dashboard?.channels.map((channel) => channel.camera_id) ?? [];
  const dashboardCameraIdsKey = dashboardCameraIds.join(",");
  const liveCameraIdsKey = liveCameraIds.join(",");
  const overlayUpdateSequence = overlayUpdateSignal?.sequence ?? 0;

  useEffect(() => {
    overlaysByCameraIdRef.current = overlaysByCameraId;
  }, [overlaysByCameraId]);

  useEffect(() => {
    liveCameraIdsRef.current = new Set(liveCameraIds);
  }, [liveCameraIdsKey]);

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

    const dashboardCameraIdSet = new Set(dashboardCameraIds);
    const liveCameraIdSet = new Set(liveCameraIds);

    dashboard.channels.forEach((channel) => {
      overlayWindowEndMsByCameraRef.current[channel.camera_id] = getFreshClockMs(
        parseTimestampMs(dashboard.server_time),
        overlayWindowEndMsByCameraRef.current[channel.camera_id],
      );
    });
    liveCameraIds.forEach((cameraId) => {
      refreshOverlayForCamera(cameraId);
    });

    setOverlaysByCameraId((currentState) =>
      Object.fromEntries(
        Object.entries(currentState).filter(([cameraId]) =>
          liveCameraIdSet.has(Number(cameraId)),
        ),
      ),
    );
    setOverlayErrorsByCameraId((currentState) =>
      Object.fromEntries(
        Object.entries(currentState).filter(([cameraId]) =>
          liveCameraIdSet.has(Number(cameraId)),
        ),
      ),
    );
    setOverlayLoadingByCameraId((currentState) =>
      Object.fromEntries(
        Object.entries(currentState).filter(([cameraId]) =>
          liveCameraIdSet.has(Number(cameraId)),
        ),
      ),
    );

    Object.entries(overlayAbortControllersRef.current).forEach(([cameraId, controller]) => {
      const numericCameraId = Number(cameraId);

      if (!dashboardCameraIdSet.has(numericCameraId)) {
        controller.abort();
        delete overlayAbortControllersRef.current[numericCameraId];
        delete overlayRequestEpochsRef.current[numericCameraId];
        delete overlayWindowEndMsByCameraRef.current[numericCameraId];
        return;
      }

      if (!liveCameraIdSet.has(numericCameraId)) {
        controller.abort();
        delete overlayAbortControllersRef.current[numericCameraId];
        delete overlayRequestEpochsRef.current[numericCameraId];
      }
    });
  }, [accessToken, dashboard?.server_time, dashboardCameraIdsKey, liveCameraIdsKey]);

  useEffect(() => {
    if (dashboard === null || overlayUpdateSignal === null) {
      return;
    }

    overlayWindowEndMsByCameraRef.current[overlayUpdateSignal.cameraId] =
      advanceOverlayWindowEndMs(
        overlayWindowEndMsByCameraRef.current[overlayUpdateSignal.cameraId] ?? null,
        getLatestOverlayFrameTimestampMs(
          overlaysByCameraIdRef.current[overlayUpdateSignal.cameraId] ?? null,
        ),
        Date.now(),
      );

    if (liveCameraIdsRef.current.has(overlayUpdateSignal.cameraId)) {
      refreshOverlayForCamera(overlayUpdateSignal.cameraId);
    }
  }, [accessToken, overlayUpdateSequence]);

  return {
    overlayErrorsByCameraId,
    overlayLoadingByCameraId,
    overlayWindowEndMsByCameraRef,
    overlaysByCameraId,
  };
}
