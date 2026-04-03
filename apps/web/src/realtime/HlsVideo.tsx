import Hls from "hls.js";
import { useEffect, useRef } from "react";
import type { VideoHTMLAttributes } from "react";

import { resolveRuntimeUrl } from "../lib/api";
import type { RealtimeMediaDescriptor } from "./types";

type HlsVideoProps = Omit<VideoHTMLAttributes<HTMLVideoElement>, "src"> & {
  media: RealtimeMediaDescriptor | null;
};

const HLS_MIME_TYPE = "application/vnd.apple.mpegurl";

function canUseNativeHls(video: HTMLVideoElement) {
  return video.canPlayType(HLS_MIME_TYPE) === "probably";
}

export function HlsVideo({ media, ...videoProps }: HlsVideoProps) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const mediaStatus = media?.status ?? null;
  const playlistUrl = media?.playlist_url ?? null;

  useEffect(() => {
    const video = videoRef.current;
    const src = mediaStatus === "ready" ? playlistUrl : null;
    let isCurrent = true;
    let hls: Hls | null = null;

    if (video === null) {
      return;
    }

    if (!src) {
      video.removeAttribute("src");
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
      hls?.destroy();
    };
  }, [mediaStatus, playlistUrl]);

  return <video ref={videoRef} {...videoProps} />;
}
