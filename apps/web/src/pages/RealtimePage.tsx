import { useEffect, useState } from "react";

import { listCameras } from "../devices/deviceApi";
import type { Camera } from "../devices/types";
import { getCameraOverlay, listResultStatuses } from "../realtime/realtimeApi";
import type { CameraResultOverlay, ResultIngestStatus } from "../realtime/types";

type RealtimePageProps = {
  accessToken: string;
};

function compareByName<T extends { name: string; id: number }>(left: T, right: T) {
  return left.name.localeCompare(right.name) || left.id - right.id;
}

function formatErrorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Request failed.";
}

function resolveSelectedCameraId(
  currentCameraId: number | null,
  nextCameras: Camera[],
) {
  if (
    currentCameraId !== null &&
    nextCameras.some((camera) => camera.id === currentCameraId)
  ) {
    return currentCameraId;
  }

  return nextCameras[0]?.id ?? null;
}

function buildRecentWindow(status: ResultIngestStatus | null | undefined) {
  const latestFrameTimestamp = status?.latest_frame_timestamp;
  const parsedLatestFrame =
    latestFrameTimestamp === null || latestFrameTimestamp === undefined
      ? Number.NaN
      : Date.parse(latestFrameTimestamp);
  const end = Number.isNaN(parsedLatestFrame)
    ? new Date()
    : new Date(parsedLatestFrame);
  const start = new Date(end.getTime() - 5 * 60 * 1000);

  return {
    start: start.toISOString(),
    end: end.toISOString(),
  };
}

function getStatusForCamera(
  cameraId: number,
  statuses: ResultIngestStatus[],
) {
  return statuses.find((status) => status.camera_id === cameraId);
}

export function RealtimePage({ accessToken }: RealtimePageProps) {
  const [cameras, setCameras] = useState<Camera[]>([]);
  const [statuses, setStatuses] = useState<ResultIngestStatus[]>([]);
  const [selectedCameraId, setSelectedCameraId] = useState<number | null>(null);
  const [selectedOverlay, setSelectedOverlay] = useState<CameraResultOverlay | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [isOverlayLoading, setIsOverlayLoading] = useState(false);
  const [pageError, setPageError] = useState<string | null>(null);
  const [overlayError, setOverlayError] = useState<string | null>(null);

  useEffect(() => {
    let isCurrent = true;

    async function loadVerificationSnapshot() {
      setIsLoading(true);
      setPageError(null);

      try {
        const nextCameras = (await listCameras({ accessToken })).sort(compareByName);

        if (!isCurrent) {
          return;
        }

        setCameras(nextCameras);
        setSelectedCameraId((currentCameraId) =>
          resolveSelectedCameraId(currentCameraId, nextCameras),
        );

        if (nextCameras.length === 0) {
          setStatuses([]);
          return;
        }

        const nextStatuses = await listResultStatuses(
          nextCameras.map((camera) => camera.id),
          accessToken,
        );

        if (!isCurrent) {
          return;
        }

        setStatuses(nextStatuses);
      } catch (error) {
        if (!isCurrent) {
          return;
        }

        setPageError(formatErrorMessage(error));
      } finally {
        if (isCurrent) {
          setIsLoading(false);
        }
      }
    }

    void loadVerificationSnapshot();

    return () => {
      isCurrent = false;
    };
  }, [accessToken]);

  useEffect(() => {
    if (selectedCameraId === null) {
      setSelectedOverlay(null);
      setOverlayError(null);
      setIsOverlayLoading(false);
      return;
    }

    let isCurrent = true;
    setIsOverlayLoading(true);
    setOverlayError(null);
    const selectedStatus = getStatusForCamera(selectedCameraId, statuses);
    const recentWindow = buildRecentWindow(selectedStatus);

    getCameraOverlay(selectedCameraId, accessToken, {
      start: recentWindow.start,
      end: recentWindow.end,
      resultVersionId: selectedStatus?.result_version_id,
    })
      .then((overlay) => {
        if (!isCurrent) {
          return;
        }
        setSelectedOverlay(overlay);
      })
      .catch((error: unknown) => {
        if (!isCurrent) {
          return;
        }
        setSelectedOverlay(null);
        setOverlayError(formatErrorMessage(error));
      })
      .finally(() => {
        if (isCurrent) {
          setIsOverlayLoading(false);
        }
      });

    return () => {
      isCurrent = false;
    };
  }, [accessToken, selectedCameraId, statuses]);

  const selectedCamera =
    selectedCameraId === null
      ? null
      : cameras.find((camera) => camera.id === selectedCameraId) ?? null;
  const selectedStatus =
    selectedCameraId === null ? null : getStatusForCamera(selectedCameraId, statuses);

  return (
    <section className="page">
      <div className="page__lead">
        <div>
          <p className="page__eyebrow">Phase 5 verification surface</p>
          <h2 className="page__title">Structured result ingest verification</h2>
        </div>
        <code className="page__route">/realtime</code>
      </div>

      <p className="page__description">
        Structured result ingest verification for monitoring operators before the
        Phase 6 realtime dashboard lands.
      </p>

      {pageError === null ? null : (
        <p role="alert">Failed to load verification snapshot: {pageError}</p>
      )}

      {isLoading ? <p>Loading cameras and result statuses...</p> : null}

      {!isLoading && cameras.length === 0 ? (
        <p>No cameras available for realtime verification.</p>
      ) : null}

      {!isLoading && cameras.length > 0 ? (
        <>
          <div className="page__band">
            <div>
              <p className="page__band-label">Structured ingest snapshot by camera</p>
              <ul className="page__future-list">
                {cameras.map((camera) => {
                  const status = getStatusForCamera(camera.id, statuses);
                  return (
                    <li key={camera.id}>
                      <p>{camera.name}</p>
                      <p>
                        Dataset slug: {status?.dataset_slug ?? "Not available"}
                      </p>
                      <p>
                        Replay state: {status?.replay_state ?? "idle"}
                      </p>
                      <p>
                        Last successful ingest:{" "}
                        {status?.last_successful_ingest_at ?? "Not available"}
                      </p>
                      <p>
                        Duplicate deliveries:{" "}
                        {status?.duplicate_delivery_count_total ?? 0}
                      </p>
                      <p>
                        Alignment warnings:{" "}
                        {status?.alignment_warning_count_total ?? 0}
                      </p>
                      <p>Latest channel error: {status?.latest_error ?? "None"}</p>
                    </li>
                  );
                })}
              </ul>
            </div>
          </div>

          <div className="page__band">
            <div>
              <label htmlFor="realtime-camera-select">Verification camera</label>
              <select
                id="realtime-camera-select"
                value={selectedCameraId ?? ""}
                onChange={(event) => setSelectedCameraId(Number(event.target.value))}
              >
                {cameras.map((camera) => (
                  <option key={camera.id} value={camera.id}>
                    {camera.name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <p className="page__band-label">Selected camera</p>
              <p className="page__band-value">{selectedCamera?.name ?? "N/A"}</p>
            </div>
          </div>

          <div className="page__band">
            <div>
              <p className="page__band-label">Dataset slug</p>
              <p className="page__band-value">{selectedStatus?.dataset_slug ?? "Not available"}</p>
            </div>
            <div>
              <p className="page__band-label">Replay state</p>
              <p className="page__band-value">{selectedStatus?.replay_state ?? "idle"}</p>
            </div>
          </div>

          <div className="page__band">
            <div>
              <p className="page__band-label">Last successful ingest</p>
              <p className="page__band-value">
                {selectedStatus?.last_successful_ingest_at ?? "Not available"}
              </p>
            </div>
            <div>
              <p className="page__band-label">Duplicate deliveries</p>
              <p className="page__band-value">
                {selectedStatus?.duplicate_delivery_count_total ?? 0}
              </p>
            </div>
            <div>
              <p className="page__band-label">Alignment warnings</p>
              <p className="page__band-value">
                {selectedStatus?.alignment_warning_count_total ?? 0}
              </p>
            </div>
            <div>
              <p className="page__band-label">Latest channel error</p>
              <p className="page__band-value">{selectedStatus?.latest_error ?? "None"}</p>
            </div>
          </div>

          <div className="page__band">
            <div>
              <p className="page__band-label">Recent overlay data</p>
              <p className="page__band-value">
                {selectedOverlay?.frames[0]?.absolute_timestamp ?? "No frame available"}
              </p>
            </div>
            <div>
              <p className="page__band-label">Overlay alignment warnings</p>
              <p className="page__band-value">
                {selectedOverlay?.alignment_warning_count_total ?? 0}
              </p>
            </div>
          </div>

          {isOverlayLoading ? <p>Loading recent overlay...</p> : null}

          {overlayError === null ? null : (
            <p role="alert">Failed to load overlay data: {overlayError}</p>
          )}

          {!isOverlayLoading &&
          overlayError === null &&
          (selectedOverlay?.frames.length ?? 0) > 0 ? (
            <ul className="page__future-list">
              {selectedOverlay?.frames.map((frame) => (
                <li key={frame.id}>
                  <div>{frame.absolute_timestamp}</div>
                  {frame.tracks.length === 0 ? (
                    <p>No tracks in this frame.</p>
                  ) : (
                    <ul>
                      {frame.tracks.map((track) => (
                        <li key={`${frame.id}-${track.track_id}`}>Track {track.track_id}</li>
                      ))}
                    </ul>
                  )}
                </li>
              ))}
            </ul>
          ) : null}
        </>
      ) : null}
    </section>
  );
}
