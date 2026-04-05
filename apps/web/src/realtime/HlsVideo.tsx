import Hls from "hls.js";
import { useEffect, useRef } from "react";
import type { VideoHTMLAttributes } from "react";

import { resolveRuntimeUrl } from "../lib/api";
import type { RealtimeMediaDescriptor } from "./types";

export type HlsPlaybackState = {
  currentTimeSeconds: number;
  durationSeconds: number | null;
};

type HlsVideoProps = Omit<VideoHTMLAttributes<HTMLVideoElement>, "src"> & {
  media: RealtimeMediaDescriptor | null;
  onPlaybackStateChange?: (state: HlsPlaybackState | null) => void;
};

const HLS_MIME_TYPE = "application/vnd.apple.mpegurl";

function canUseNativeHls(video: HTMLVideoElement) {
  return video.canPlayType(HLS_MIME_TYPE) === "probably";
}

export function HlsVideo({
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
    const src = mediaStatus === "ready" ? playlistUrl : null;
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
      });
    };

    const handlePlaybackReset = () => {
      playbackStateChangeRef.current?.(null);
    };

    video.addEventListener("durationchange", emitPlaybackState);
    video.addEventListener("emptied", handlePlaybackReset);
    video.addEventListener("loadedmetadata", emitPlaybackState);
    video.addEventListener("timeupdate", emitPlaybackState);

    if (!src) {
      video.removeAttribute("src");
      handlePlaybackReset();
      return;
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
        hls = new Hls();
        hls.loadSource(resolvedSrc);
        hls.attachMedia(video);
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

    return () => {
      isCurrent = false;
      video.removeEventListener("durationchange", emitPlaybackState);
      video.removeEventListener("emptied", handlePlaybackReset);
      video.removeEventListener("loadedmetadata", emitPlaybackState);
      video.removeEventListener("timeupdate", emitPlaybackState);
      handlePlaybackReset();
      hls?.destroy();
    };
  }, [mediaStatus, playlistUrl]);

  return <video ref={videoRef} {...videoProps} />;
}
