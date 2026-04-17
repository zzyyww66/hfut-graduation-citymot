import { useCallback, useEffect, useRef, useState } from "react";
import { MousePointerClick, Move, Trash2 } from "lucide-react";
import { resolveRuntimeUrl } from "../lib/api";
import { KbdHint } from "../ui";

type RegionEditorOverlayProps = {
  cameraSlug: string;
  ruleType: "region" | "line";
  points: number[][];
  onChange: (points: number[][]) => void;
};

function clamp(v: number, min: number, max: number) {
  return Math.max(min, Math.min(max, v));
}

function svgPoint(
  svg: SVGSVGElement,
  clientX: number,
  clientY: number,
): [number, number] {
  const ctm = svg.getScreenCTM();
  if (!ctm) return [0, 0];
  const inv = ctm.inverse();
  const pt = svg.createSVGPoint();
  pt.x = clientX;
  pt.y = clientY;
  const transformed = pt.matrixTransform(inv);
  return [clamp(transformed.x, 0, 1), clamp(transformed.y, 0, 1)];
}

export function RegionEditorOverlay({
  cameraSlug,
  ruleType,
  points,
  onChange,
}: RegionEditorOverlayProps) {
  const svgRef = useRef<SVGSVGElement>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const [draggingIndex, setDraggingIndex] = useState<number | null>(null);
  const [videoSrc, setVideoSrc] = useState<string | null>(null);

  useEffect(() => {
    resolveRuntimeUrl(`/api/v1/demo/videos/${cameraSlug}.mp4`).then(setVideoSrc);
  }, [cameraSlug]);

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    const pauseOnLoad = () => {
      video.pause();
      video.currentTime = 0;
    };
    video.addEventListener("loadedmetadata", pauseOnLoad);
    return () => video.removeEventListener("loadedmetadata", pauseOnLoad);
  }, [videoSrc]);

  const handleSvgClick = useCallback(
    (e: React.MouseEvent<SVGSVGElement>) => {
      if (draggingIndex !== null) return;
      const svg = svgRef.current;
      if (!svg) return;
      if ((e.target as Element).closest("[data-point]")) return;

      if (ruleType === "line" && points.length >= 2) return;

      const [x, y] = svgPoint(svg, e.clientX, e.clientY);
      onChange([...points, [Math.round(x * 1000) / 1000, Math.round(y * 1000) / 1000]]);
    },
    [points, onChange, draggingIndex, ruleType],
  );

  const handlePointPointerDown = useCallback(
    (index: number, e: React.PointerEvent) => {
      e.stopPropagation();
      e.preventDefault();
      (e.target as Element).setPointerCapture(e.pointerId);
      setDraggingIndex(index);
    },
    [],
  );

  const handlePointerMove = useCallback(
    (e: React.PointerEvent<SVGSVGElement>) => {
      if (draggingIndex === null) return;
      const svg = svgRef.current;
      if (!svg) return;
      const [x, y] = svgPoint(svg, e.clientX, e.clientY);
      const newPoints = [...points];
      newPoints[draggingIndex] = [Math.round(x * 1000) / 1000, Math.round(y * 1000) / 1000];
      onChange(newPoints);
    },
    [draggingIndex, points, onChange],
  );

  const handlePointerUp = useCallback(() => {
    setDraggingIndex(null);
  }, []);

  const handlePointContextMenu = useCallback(
    (index: number, e: React.MouseEvent) => {
      e.preventDefault();
      e.stopPropagation();
      const newPoints = points.filter((_, i) => i !== index);
      onChange(newPoints);
    },
    [points, onChange],
  );

  const polygonPoints = points.map((p) => `${p[0]},${p[1]}`).join(" ");
  const POINT_R = 0.012;

  return (
    <div className="region-editor">
      {videoSrc && (
        <video
          ref={videoRef}
          className="region-editor__video"
          src={videoSrc}
          muted
          playsInline
          preload="metadata"
        />
      )}
      <svg
        ref={svgRef}
        className="region-editor__svg"
        viewBox="0 0 1 1"
        preserveAspectRatio="xMidYMid meet"
        onClick={handleSvgClick}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerLeave={handlePointerUp}
      >
        {ruleType === "region" && points.length >= 3 && (
          <polygon
            className="region-editor__polygon"
            points={polygonPoints}
          />
        )}

        {ruleType === "region" && points.length >= 2 && (
          <polyline
            className="region-editor__polyline"
            points={polygonPoints}
            fill="none"
          />
        )}

        {ruleType === "line" && points.length === 2 && (
          <>
            <line
              className="region-editor__line"
              x1={points[0][0]}
              y1={points[0][1]}
              x2={points[1][0]}
              y2={points[1][1]}
            />
            <polygon
              points={arrowHead(points[0], points[1])}
              fill="rgba(251, 191, 36, 0.9)"
            />
          </>
        )}

        {points.map((p, i) => (
          <circle
            key={i}
            data-point
            className="region-editor__point"
            cx={p[0]}
            cy={p[1]}
            r={POINT_R}
            onPointerDown={(e) => handlePointPointerDown(i, e)}
            onContextMenu={(e) => handlePointContextMenu(i, e)}
          />
        ))}
      </svg>

      <div className="region-editor__hint">
        <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
          <MousePointerClick size={12} strokeWidth={2} />
          {ruleType === "region" ? `顶点 ${points.length}` : `端点 ${points.length}/2`}
        </span>
        <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
          <Move size={12} strokeWidth={2} />
          拖拽
        </span>
        <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
          <Trash2 size={12} strokeWidth={2} />
          <KbdHint>右键</KbdHint>
        </span>
      </div>
    </div>
  );
}

function arrowHead(from: number[], to: number[]): string {
  const dx = to[0] - from[0];
  const dy = to[1] - from[1];
  const len = Math.sqrt(dx * dx + dy * dy);
  if (len < 0.001) return "";
  const ux = dx / len;
  const uy = dy / len;
  const size = 0.02;
  const mx = (from[0] + to[0]) / 2;
  const my = (from[1] + to[1]) / 2;
  const tip = [mx + ux * size, my + uy * size];
  const left = [mx - ux * size * 0.5 + uy * size * 0.5, my - uy * size * 0.5 - ux * size * 0.5];
  const right = [mx - ux * size * 0.5 - uy * size * 0.5, my - uy * size * 0.5 + ux * size * 0.5];
  return `${tip[0]},${tip[1]} ${left[0]},${left[1]} ${right[0]},${right[1]}`;
}
