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

type HlsVideoProps = Omit<VideoHTMLAttributes<HTMLVideoElement>, "src"> & {
  enabled?: boolean;
  media: RealtimeMediaDescriptor | null;
  onPlaybackStateChange?: (state: HlsPlaybackState | null) => void;
};

const HLS_MIME_TYPE = "application/vnd.apple.mpegurl";

function canUseNativeHls(video: HTMLVideoElement) {
  return video.canPlayType(HLS_MIME_TYPE) === "probably";
}

function resetVideoElement(video: HTMLVideoElement) {
  video.pause();
  video.removeAttribute("src");
  video.load();
}

export function HlsVideo({
  enabled = true,
  media,
  onPlaybackStateChange,
  ...videoProps
}: HlsVideoProps) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const playbackStateChangeRef = useRef(onPlaybackStateChange);
  const mediaStatus = media?.status ?? null;
  const playlistUrl = media?.playlist_url ?? null;

  playbackStateChangeRef.current = onPlaybackStateChange;

  useEffect(() => {
    const video = videoRef.current;
    const src = enabled && mediaStatus === "ready" ? playlistUrl : null;
    let isCurrent = true;
    let hls: Hls | null = null;

    if (video === null) {
      return;
    }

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
      hls?.destroy();
      hls = null;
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
          hls = new Hls();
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
              hls?.startLoad();
            } else if (data.type === Hls.ErrorTypes.MEDIA_ERROR) {
              if (mediaRecoveryAttempts < 2) {
                mediaRecoveryAttempts++;
                hls?.recoverMediaError();
              } else {
                mediaRecoveryAttempts = 0;
                hls?.destroy();
                hls = null;
                attachHls();
              }
            } else {
              hls?.destroy();
              hls = null;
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
