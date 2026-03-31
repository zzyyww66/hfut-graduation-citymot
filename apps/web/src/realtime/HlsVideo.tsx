import Hls from "hls.js";
import { useEffect, useRef } from "react";
import type { VideoHTMLAttributes } from "react";

import type { RealtimeMediaDescriptor } from "./types";

type HlsVideoProps = Omit<VideoHTMLAttributes<HTMLVideoElement>, "src"> & {
  media: RealtimeMediaDescriptor | null;
};

const HLS_MIME_TYPE = "application/vnd.apple.mpegurl";

export function HlsVideo({ media, ...videoProps }: HlsVideoProps) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const mediaStatus = media?.status ?? null;
  const playlistUrl = media?.playlist_url ?? null;

  useEffect(() => {
    const video = videoRef.current;
    const src = mediaStatus === "ready" ? playlistUrl : null;

    if (video === null) {
      return;
    }

    if (!src) {
      video.removeAttribute("src");
      return;
    }

    if (video.canPlayType(HLS_MIME_TYPE) !== "") {
      video.src = src;
      return;
    }

    if (Hls.isSupported()) {
      const hls = new Hls();
      hls.loadSource(src);
      hls.attachMedia(video);

      return () => {
        hls.destroy();
      };
    }

    video.src = src;
  }, [mediaStatus, playlistUrl]);

  return <video ref={videoRef} {...videoProps} />;
}
