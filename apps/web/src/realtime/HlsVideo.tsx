import Hls from "hls.js";
import { useEffect, useRef } from "react";
import type { VideoHTMLAttributes } from "react";

import { resolveRuntimeUrl } from "../lib/api";
import type { RealtimeMediaDescriptor } from "./types";

export type HlsPlaybackState = {
  currentTimeSeconds: number;
  durationSeconds: number | null;
  videoWidth: number | null;
  videoHeight: number | null;
};

export type HlsUnavailableReason = "not_found" | "service_unavailable";

type HlsVideoProps = Omit<VideoHTMLAttributes<HTMLVideoElement>, "src"> & {
  enabled?: boolean;
  media: RealtimeMediaDescriptor | null;
  onPlaybackStateChange?: (state: HlsPlaybackState | null) => void;
  onTicketExpired?: () => void;
  onUnavailable?: (reason: HlsUnavailableReason) => void;
};

const HLS_MIME_TYPE = "application/vnd.apple.mpegurl";
const SERVICE_UNAVAILABLE_BACKOFF_MS = 2000;
const SERVICE_UNAVAILABLE_MAX_ATTEMPTS = 3;

function canUseNativeHls(video: HTMLVideoElement) {
  return video.canPlayType(HLS_MIME_TYPE) === "probably";
}

function resetVideoElement(video: HTMLVideoElement) {
  video.pause();
  video.removeAttribute("src");
  video.load();
}

type HlsErrorResponse = { code?: number } | undefined;

function extractStatusCode(data: { response?: HlsErrorResponse }): number | undefined {
  return data.response?.code;
}

export function HlsVideo({
  enabled = true,
  media,
  onPlaybackStateChange,
  onTicketExpired,
  onUnavailable,
  ...videoProps
}: HlsVideoProps) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const playbackStateChangeRef = useRef(onPlaybackStateChange);
  const ticketExpiredRef = useRef(onTicketExpired);
  const unavailableRef = useRef(onUnavailable);
  const mediaStatus = media?.status ?? null;
  const playlistUrl = media?.playlist_url ?? null;

  playbackStateChangeRef.current = onPlaybackStateChange;
  ticketExpiredRef.current = onTicketExpired;
  unavailableRef.current = onUnavailable;

  useEffect(() => {
    const video = videoRef.current;
    const src = enabled && mediaStatus === "ready" ? playlistUrl : null;
    let isCurrent = true;
    let hls: Hls | null = null;
    let backoffTimer: ReturnType<typeof setTimeout> | null = null;
    let backoffAttempts = 0;

    if (video === null) {
      return;
    }

    const clearBackoff = () => {
      if (backoffTimer !== null) {
        clearTimeout(backoffTimer);
        backoffTimer = null;
      }
    };

    const destroyHls = () => {
      hls?.destroy();
      hls = null;
    };

    const emitPlaybackState = () => {
      const playbackStateChange = playbackStateChangeRef.current;

      if (playbackStateChange === undefined) {
        return;
      }

      const durationSeconds =
        Number.isFinite(video.duration) && video.duration > 0 ? video.duration : null;

      playbackStateChange({
        currentTimeSeconds: video.currentTime,
        durationSeconds,
        videoWidth: video.videoWidth > 0 ? video.videoWidth : null,
        videoHeight: video.videoHeight > 0 ? video.videoHeight : null,
      });
    };

    const handlePlaybackReset = () => {
      playbackStateChangeRef.current?.(null);
    };

    video.addEventListener("durationchange", emitPlaybackState);
    video.addEventListener("emptied", handlePlaybackReset);
    video.addEventListener("loadedmetadata", emitPlaybackState);
    video.addEventListener("timeupdate", emitPlaybackState);

    const cleanup = () => {
      isCurrent = false;
      clearBackoff();
      destroyHls();
      video.removeEventListener("durationchange", emitPlaybackState);
      video.removeEventListener("emptied", handlePlaybackReset);
      video.removeEventListener("loadedmetadata", emitPlaybackState);
      video.removeEventListener("timeupdate", emitPlaybackState);
      resetVideoElement(video);
      handlePlaybackReset();
    };

    if (!src) {
      resetVideoElement(video);
      handlePlaybackReset();
      return cleanup;
    }

    const startPlayback = (resolvedSrc: string) => {
      if (!isCurrent) {
        return;
      }

      if (canUseNativeHls(video)) {
        video.src = resolvedSrc;
        return;
      }

      if (Hls.isSupported()) {
        let mediaRecoveryAttempts = 0;

        const attachHls = () => {
          if (!isCurrent) return;
          backoffAttempts = 0;
          hls = new Hls({
            xhrSetup: (xhr, _url) => {
              // Enable cookie/session forwarding so future ticket refresh flows
              // can authenticate via credentials. Playlist URLs currently carry
              // ticket query params, but this leaves room for cookie-based
              // tickets without another roundtrip through this component.
              xhr.withCredentials = true;
            },
          });
          hls.loadSource(resolvedSrc);
          hls.attachMedia(video);

          hls.on(Hls.Events.MANIFEST_PARSED, () => {
            video.play().catch(() => {
              // Autoplay blocked by browser policy — user must interact first.
            });
          });

          hls.on(Hls.Events.ERROR, (_event, data) => {
            if (!data.fatal) return;

            if (data.type === Hls.ErrorTypes.NETWORK_ERROR) {
              const status = extractStatusCode(data);
              if (status === 403) {
                backoffAttempts = 0;
                clearBackoff();
                ticketExpiredRef.current?.();
                return;
              }
              if (status === 404) {
                backoffAttempts = 0;
                clearBackoff();
                destroyHls();
                unavailableRef.current?.("not_found");
                return;
              }
              if (status === 503) {
                backoffAttempts += 1;
                if (backoffAttempts > SERVICE_UNAVAILABLE_MAX_ATTEMPTS) {
                  backoffAttempts = 0;
                  clearBackoff();
                  destroyHls();
                  unavailableRef.current?.("service_unavailable");
                  return;
                }
                clearBackoff();
                backoffTimer = setTimeout(() => {
                  backoffTimer = null;
                  if (!isCurrent) return;
                  hls?.startLoad();
                }, SERVICE_UNAVAILABLE_BACKOFF_MS);
                return;
              }
              hls?.startLoad();
            } else if (data.type === Hls.ErrorTypes.MEDIA_ERROR) {
              if (mediaRecoveryAttempts < 2) {
                mediaRecoveryAttempts++;
                hls?.recoverMediaError();
              } else {
                mediaRecoveryAttempts = 0;
                destroyHls();
                attachHls();
              }
            } else {
              destroyHls();
            }
          });
        };

        attachHls();
        return;
      }

      video.src = resolvedSrc;
    };

    if (src.startsWith("http://") || src.startsWith("https://")) {
      startPlayback(src);
    } else {
      void resolveRuntimeUrl(src)
        .then(startPlayback)
        .catch(() => {
          if (!isCurrent) {
            return;
          }

          video.removeAttribute("src");
        });
    }

    return cleanup;
  }, [enabled, mediaStatus, playlistUrl]);

  return <video ref={videoRef} {...videoProps} />;
}
