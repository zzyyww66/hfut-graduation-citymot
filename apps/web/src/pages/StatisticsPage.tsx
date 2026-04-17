import { useCallback, useEffect, useRef, useState } from "react";
import { listCameras } from "../devices/deviceApi";
import type { Camera } from "../devices/types";
import {
  getCameraStatisticsSummary,
  getHeatmap,
  getTrafficTrend,
  getTrajectories,
} from "../events/eventsApi";
import type { TrajectoryPoint } from "../events/eventsApi";
import type {
  CameraStatisticsSummary,
  StatisticsSnapshot,
} from "../events/types";

type StatisticsPageProps = { accessToken: string };

function formatBucketLabel(isoString: string): string {
  const d = new Date(isoString);
  return `${String(d.getMonth() + 1).padStart(2, "0")}/${String(d.getDate()).padStart(2, "0")} ${String(d.getHours()).padStart(2, "0")}:00`;
}

function setupCanvas(canvas: HTMLCanvasElement): CanvasRenderingContext2D | null {
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  const dpr = window.devicePixelRatio || 1;
  const rect = canvas.getBoundingClientRect();
  canvas.width = rect.width * dpr;
  canvas.height = rect.height * dpr;
  ctx.scale(dpr, dpr);
  return ctx;
}

// ── Bar Chart ─────────────────────────────────────────────────────

function drawBarChart(canvas: HTMLCanvasElement, snapshots: StatisticsSnapshot[]) {
  const ctx = setupCanvas(canvas);
  if (!ctx) return;
  const rect = canvas.getBoundingClientRect();
  const w = rect.width;
  const h = rect.height;
  const padding = { top: 20, right: 20, bottom: 50, left: 50 };
  const chartW = w - padding.left - padding.right;
  const chartH = h - padding.top - padding.bottom;

  ctx.clearRect(0, 0, w, h);

  if (snapshots.length === 0) {
    ctx.fillStyle = "#888";
    ctx.font = "14px sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("暂无数据", w / 2, h / 2);
    return;
  }

  const maxVal = Math.max(1, ...snapshots.map((s) => s.total_event_count));
  const barWidth = Math.max(4, chartW / snapshots.length - 2);
  const gap = (chartW - barWidth * snapshots.length) / (snapshots.length + 1);

  ctx.strokeStyle = "#ccc";
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(padding.left, padding.top);
  ctx.lineTo(padding.left, padding.top + chartH);
  ctx.lineTo(padding.left + chartW, padding.top + chartH);
  ctx.stroke();

  ctx.fillStyle = "#666";
  ctx.font = "11px sans-serif";
  ctx.textAlign = "right";
  for (let i = 0; i <= 4; i++) {
    const val = Math.round((maxVal * i) / 4);
    const y = padding.top + chartH - (chartH * i) / 4;
    ctx.fillText(String(val), padding.left - 6, y + 4);
    if (i > 0) {
      ctx.strokeStyle = "#eee";
      ctx.beginPath();
      ctx.moveTo(padding.left, y);
      ctx.lineTo(padding.left + chartW, y);
      ctx.stroke();
    }
  }

  const colors = ["#4a90d9", "#50c878", "#f5a623", "#d94a4a"];
  snapshots.forEach((snap, i) => {
    const x = padding.left + gap + i * (barWidth + gap);
    const segments = [
      { count: snap.region_entry_count, color: colors[0] },
      { count: snap.line_crossing_count, color: colors[1] },
      { count: snap.dwell_event_count, color: colors[2] },
      { count: Math.max(0, snap.total_event_count - snap.region_entry_count - snap.line_crossing_count - snap.dwell_event_count), color: colors[3] },
    ];
    let currentY = padding.top + chartH;
    for (const seg of segments) {
      if (seg.count <= 0) continue;
      const segH = (seg.count / maxVal) * chartH;
      currentY -= segH;
      ctx.fillStyle = seg.color;
      ctx.fillRect(x, currentY, barWidth, segH);
    }
    if (i % Math.max(1, Math.floor(snapshots.length / 12)) === 0) {
      ctx.fillStyle = "#666";
      ctx.font = "10px sans-serif";
      ctx.textAlign = "center";
      ctx.save();
      ctx.translate(x + barWidth / 2, padding.top + chartH + 8);
      ctx.rotate(-Math.PI / 4);
      ctx.fillText(formatBucketLabel(snap.bucket_start), 0, 0);
      ctx.restore();
    }
  });

  const legendItems = [
    { label: "区域进入", color: colors[0] },
    { label: "越线", color: colors[1] },
    { label: "滞留", color: colors[2] },
    { label: "其他", color: colors[3] },
  ];
  let legendX = padding.left;
  ctx.font = "11px sans-serif";
  ctx.textAlign = "left";
  for (const item of legendItems) {
    ctx.fillStyle = item.color;
    ctx.fillRect(legendX, 4, 12, 12);
    ctx.fillStyle = "#333";
    ctx.fillText(item.label, legendX + 16, 14);
    legendX += ctx.measureText(item.label).width + 30;
  }
}

// ── Heatmap ───────────────────────────────────────────────────────

function heatColor(ratio: number): string {
  // green -> yellow -> red
  const r = ratio < 0.5 ? Math.round(ratio * 2 * 255) : 255;
  const g = ratio < 0.5 ? 255 : Math.round((1 - (ratio - 0.5) * 2) * 255);
  return `rgba(${r}, ${g}, 40, 0.7)`;
}

function drawHeatmap(canvas: HTMLCanvasElement, grid: number[][]) {
  const ctx = setupCanvas(canvas);
  if (!ctx) return;
  const rect = canvas.getBoundingClientRect();
  const w = rect.width;
  const h = rect.height;

  ctx.clearRect(0, 0, w, h);
  ctx.fillStyle = "#111";
  ctx.fillRect(0, 0, w, h);

  if (grid.length === 0) {
    ctx.fillStyle = "#888";
    ctx.font = "14px sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("暂无数据", w / 2, h / 2);
    return;
  }

  const rows = grid.length;
  const cols = grid[0].length;
  const cellW = w / cols;
  const cellH = h / rows;
  const maxVal = Math.max(1, ...grid.flat());

  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const val = grid[r][c];
      if (val === 0) continue;
      const ratio = Math.min(val / maxVal, 1);
      ctx.fillStyle = heatColor(ratio);
      ctx.fillRect(c * cellW, r * cellH, cellW + 0.5, cellH + 0.5);
    }
  }

  // Legend bar
  const legendH = 12;
  const legendW = 120;
  const legendX = w - legendW - 10;
  const legendY = 10;
  const gradient = ctx.createLinearGradient(legendX, 0, legendX + legendW, 0);
  gradient.addColorStop(0, "rgba(0,255,40,0.7)");
  gradient.addColorStop(0.5, "rgba(255,255,40,0.7)");
  gradient.addColorStop(1, "rgba(255,0,40,0.7)");
  ctx.fillStyle = gradient;
  ctx.fillRect(legendX, legendY, legendW, legendH);
  ctx.fillStyle = "#fff";
  ctx.font = "10px sans-serif";
  ctx.textAlign = "left";
  ctx.fillText("少", legendX, legendY + legendH + 12);
  ctx.textAlign = "right";
  ctx.fillText("多", legendX + legendW, legendY + legendH + 12);
}

// ── Trajectories ──────────────────────────────────────────────────

const TRACK_COLORS = [
  "#4a90d9", "#50c878", "#f5a623", "#d94a4a", "#9b59b6",
  "#1abc9c", "#e67e22", "#e74c3c", "#3498db", "#2ecc71",
  "#f39c12", "#8e44ad", "#16a085", "#c0392b", "#2980b9",
];

function drawTrajectories(canvas: HTMLCanvasElement, trajectories: TrajectoryPoint[][]) {
  const ctx = setupCanvas(canvas);
  if (!ctx) return;
  const rect = canvas.getBoundingClientRect();
  const w = rect.width;
  const h = rect.height;

  ctx.clearRect(0, 0, w, h);
  ctx.fillStyle = "#111";
  ctx.fillRect(0, 0, w, h);

  if (trajectories.length === 0) {
    ctx.fillStyle = "#888";
    ctx.font = "14px sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("暂无数据", w / 2, h / 2);
    return;
  }

  for (let i = 0; i < trajectories.length; i++) {
    const track = trajectories[i];
    if (track.length < 2) continue;
    const color = TRACK_COLORS[i % TRACK_COLORS.length];

    ctx.strokeStyle = color;
    ctx.lineWidth = 1.5;
    ctx.globalAlpha = 0.6;
    ctx.beginPath();
    ctx.moveTo(track[0].x * w, track[0].y * h);
    for (let j = 1; j < track.length; j++) {
      ctx.lineTo(track[j].x * w, track[j].y * h);
    }
    ctx.stroke();

    // Start point
    ctx.globalAlpha = 0.9;
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.arc(track[0].x * w, track[0].y * h, 3, 0, Math.PI * 2);
    ctx.fill();
  }

  ctx.globalAlpha = 1;
  ctx.fillStyle = "#aaa";
  ctx.font = "11px sans-serif";
  ctx.textAlign = "left";
  ctx.fillText(`${trajectories.length} 条轨迹`, 10, h - 10);
}

// ── Page Component ────────────────────────────────────────────────

export function StatisticsPage({ accessToken }: StatisticsPageProps) {
  const [cameras, setCameras] = useState<Camera[]>([]);
  const [selectedCameraId, setSelectedCameraId] = useState<string>("");
  const [bucketType, setBucketType] = useState<"hourly" | "daily">("hourly");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [snapshots, setSnapshots] = useState<StatisticsSnapshot[]>([]);
  const [summary, setSummary] = useState<CameraStatisticsSummary | null>(null);
  const [heatmapGrid, setHeatmapGrid] = useState<number[][]>([]);
  const [trajectoryData, setTrajectoryData] = useState<TrajectoryPoint[][]>([]);
  const [error, setError] = useState<string | null>(null);
  const barCanvasRef = useRef<HTMLCanvasElement>(null);
  const heatmapCanvasRef = useRef<HTMLCanvasElement>(null);
  const trajectoryCanvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    listCameras({ accessToken })
      .then(setCameras)
      .catch((e) => setError(e instanceof Error ? e.message : "加载摄像头失败"));
  }, [accessToken]);

  useEffect(() => {
    if (barCanvasRef.current) drawBarChart(barCanvasRef.current, snapshots);
  }, [snapshots]);

  useEffect(() => {
    if (heatmapCanvasRef.current) drawHeatmap(heatmapCanvasRef.current, heatmapGrid);
  }, [heatmapGrid]);

  useEffect(() => {
    if (trajectoryCanvasRef.current) drawTrajectories(trajectoryCanvasRef.current, trajectoryData);
  }, [trajectoryData]);

  const handleQuery = useCallback(async () => {
    if (!selectedCameraId) {
      setError("请选择摄像头");
      return;
    }
    const effectiveStart = start || "2020-01-01T00:00";
    const effectiveEnd = end || new Date(Date.now() + 86400000).toISOString().slice(0, 16);
    setError(null);
    try {
      const [trendResult, summaryResult, heatmapResult, trajectoryResult] = await Promise.all([
        getTrafficTrend(
          { cameraId: Number(selectedCameraId), start: effectiveStart, end: effectiveEnd, bucketType },
          { accessToken },
        ),
        getCameraStatisticsSummary(
          { cameraId: Number(selectedCameraId), start: effectiveStart, end: effectiveEnd },
          { accessToken },
        ),
        getHeatmap(
          { cameraId: Number(selectedCameraId), start: effectiveStart, end: effectiveEnd },
          { accessToken },
        ),
        getTrajectories(
          { cameraId: Number(selectedCameraId), start: effectiveStart, end: effectiveEnd },
          { accessToken },
        ),
      ]);
      setSnapshots(trendResult.snapshots);
      setSummary(summaryResult);
      setHeatmapGrid(heatmapResult.grid);
      setTrajectoryData(trajectoryResult.trajectories);
    } catch (e) {
      setError(e instanceof Error ? e.message : "查询失败");
    }
  }, [accessToken, selectedCameraId, start, end, bucketType]);

  return (
    <section className="page statistics-page">
      <h2 className="statistics-page__title">统计分析</h2>
      {error && <p className="statistics-error">{error}</p>}

      <div className="statistics-controls">
        <label>
          摄像头
          <select
            value={selectedCameraId}
            onChange={(e) => setSelectedCameraId(e.target.value)}
          >
            <option value="">选择摄像头</option>
            {cameras.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          开始
          <input
            type="datetime-local"
            value={start}
            onChange={(e) => setStart(e.target.value)}
          />
        </label>
        <label>
          结束
          <input
            type="datetime-local"
            value={end}
            onChange={(e) => setEnd(e.target.value)}
          />
        </label>
        <label>
          粒度
          <select
            value={bucketType}
            onChange={(e) => setBucketType(e.target.value as "hourly" | "daily")}
          >
            <option value="hourly">按小时</option>
            <option value="daily">按天</option>
          </select>
        </label>
        <button type="button" className="statistics-query-btn" onClick={handleQuery}>
          查询
        </button>
      </div>

      {summary && (
        <div className="statistics-cards">
          <div className="statistics-card">
            <span className="statistics-card__value">{summary.pedestrian_count}</span>
            <span className="statistics-card__label">行人总数</span>
          </div>
          <div className="statistics-card">
            <span className="statistics-card__value">{summary.region_entry_count}</span>
            <span className="statistics-card__label">区域进入</span>
          </div>
          <div className="statistics-card">
            <span className="statistics-card__value">{summary.line_crossing_count}</span>
            <span className="statistics-card__label">越线次数</span>
          </div>
          <div className="statistics-card">
            <span className="statistics-card__value">{summary.dwell_event_count}</span>
            <span className="statistics-card__label">滞留事件</span>
          </div>
          <div className="statistics-card">
            <span className="statistics-card__value">
              {summary.avg_dwell_seconds != null
                ? `${summary.avg_dwell_seconds}s`
                : "-"}
            </span>
            <span className="statistics-card__label">平均滞留时间</span>
          </div>
        </div>
      )}

      <div className="statistics-chart">
        <h3 className="statistics-chart__title">事件趋势</h3>
        <canvas ref={barCanvasRef} />
      </div>

      <div className="statistics-spatial-row">
        <div className="statistics-spatial-card">
          <h3 className="statistics-chart__title">空间热力图</h3>
          <canvas ref={heatmapCanvasRef} className="statistics-spatial-canvas" />
        </div>
        <div className="statistics-spatial-card">
          <h3 className="statistics-chart__title">轨迹动线图</h3>
          <canvas ref={trajectoryCanvasRef} className="statistics-spatial-canvas" />
        </div>
      </div>

      {snapshots.length > 0 && (
        <table className="statistics-table">
          <thead>
            <tr>
              <th>时段</th>
              <th>行人数</th>
              <th>区域进入</th>
              <th>越线</th>
              <th>滞留</th>
              <th>总事件</th>
            </tr>
          </thead>
          <tbody>
            {snapshots.map((s) => (
              <tr key={s.id}>
                <td>{formatBucketLabel(s.bucket_start)}</td>
                <td>{s.pedestrian_count}</td>
                <td>{s.region_entry_count}</td>
                <td>{s.line_crossing_count}</td>
                <td>{s.dwell_event_count}</td>
                <td>{s.total_event_count}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
