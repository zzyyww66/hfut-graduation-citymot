import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ChevronLeft, Film } from "lucide-react";

import {
  fetchHistoryTrackPreviewUrl,
  getHistoryTrackDetail,
} from "../history/historyApi";
import type { HistoryTrackDetail } from "../history/types";
import {
  Alert,
  Badge,
  Button,
  Card,
  CardBody,
  MetricCard,
  PageHeader,
  RelativeTime,
  Skeleton,
} from "../ui";

import styles from "./HistoryTrackDetailPage.module.css";

type HistoryTrackDetailPageProps = {
  accessToken: string;
};

function formatErrorMessage(error: unknown) {
  return error instanceof Error ? error.message : "加载轨迹详情失败。";
}

function formatResultVersionLabel(detail: HistoryTrackDetail) {
  return detail.result_version_slug ?? `v${detail.result_version_id}`;
}

function formatTrackState(state: string) {
  if (state === "tracked") return "已跟踪";
  if (state === "lost") return "已丢失";
  if (state === "removed") return "已结束";
  return state;
}

function buildHistoryHref(detail: HistoryTrackDetail) {
  const params = new URLSearchParams();
  params.set("camera_id", String(detail.history_handoff.camera_id));
  params.set("anchor_at", detail.history_handoff.anchor_at);
  params.set("result_version_id", String(detail.history_handoff.result_version_id));
  return `/history?${params.toString()}`;
}

function formatClock(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return `${String(d.getUTCHours()).padStart(2, "0")}:${String(d.getUTCMinutes()).padStart(2, "0")}:${String(d.getUTCSeconds()).padStart(2, "0")}`;
}

type LifelineSegment = {
  percent: number;
  observed: boolean;
};

function buildLifeline(detail: HistoryTrackDetail): LifelineSegment[] {
  const startMs = Date.parse(detail.start_timestamp);
  const endMs = Date.parse(detail.end_timestamp);
  const total = Math.max(1, endMs - startMs);
  const observed = detail.representative_frames
    .map((frame) => {
      const ms = Date.parse(frame.absolute_timestamp);
      const pct = ((ms - startMs) / total) * 100;
      return Number.isFinite(pct)
        ? { percent: Math.max(0, Math.min(100, pct)), observed: true }
        : null;
    })
    .filter((entry): entry is LifelineSegment => entry !== null);
  return observed;
}

export function HistoryTrackDetailPage({
  accessToken,
}: HistoryTrackDetailPageProps) {
  const { trackKey = "" } = useParams();
  const [detail, setDetail] = useState<HistoryTrackDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [previewUrls, setPreviewUrls] = useState<Record<number, string>>({});

  useEffect(() => {
    if (trackKey.length === 0) {
      setError("无效的轨迹 key。");
      setDetail(null);
      return;
    }

    let isCancelled = false;

    setError(null);
    setDetail(null);
    setPreviewUrls({});

    void getHistoryTrackDetail(accessToken, trackKey)
      .then((response) => {
        if (!isCancelled) setDetail(response);
      })
      .catch((requestError) => {
        if (!isCancelled) setError(formatErrorMessage(requestError));
      });

    return () => {
      isCancelled = true;
    };
  }, [accessToken, trackKey]);

  useEffect(() => {
    if (detail === null || detail.representative_frames.length === 0) {
      setPreviewUrls({});
      return;
    }

    let isCancelled = false;
    const controller = new AbortController();
    const createdUrls: string[] = [];

    setPreviewUrls({});

    void Promise.all(
      detail.representative_frames.map(async (frame) => {
        try {
          const previewUrl = await fetchHistoryTrackPreviewUrl(
            accessToken,
            frame.preview_image_url,
            controller.signal,
          );

          if (isCancelled) {
            URL.revokeObjectURL(previewUrl);
            return null;
          }

          createdUrls.push(previewUrl);
          return [frame.frame_index, previewUrl] as const;
        } catch {
          return null;
        }
      }),
    ).then((entries) => {
      if (isCancelled) return;
      const nextPreviewUrls: Record<number, string> = {};
      for (const entry of entries) {
        if (entry !== null) {
          nextPreviewUrls[entry[0]] = entry[1];
        }
      }
      setPreviewUrls(nextPreviewUrls);
    });

    return () => {
      isCancelled = true;
      controller.abort();
      for (const previewUrl of createdUrls) {
        URL.revokeObjectURL(previewUrl);
      }
    };
  }, [accessToken, detail]);

  const lifeline = useMemo(
    () => (detail === null ? [] : buildLifeline(detail)),
    [detail],
  );

  if (error !== null) {
    return (
      <section className={styles.page}>
        <PageHeader
          eyebrow="历史分析"
          title="轨迹详情"
          description="回放 · 元数据 · 生命线"
        />
        <Alert tone="danger" title="加载失败">
          {error}
        </Alert>
      </section>
    );
  }

  if (detail === null) {
    return (
      <section className={styles.page}>
        <PageHeader
          eyebrow="历史分析"
          title="轨迹详情"
          description="回放 · 元数据 · 生命线"
        />
        <Skeleton height={220} radius={8} />
        <Skeleton height={90} radius={8} />
        <Skeleton height={180} radius={8} />
      </section>
    );
  }

  const firstFrame = detail.representative_frames[0] ?? null;
  const historyHref = buildHistoryHref(detail);
  const representativeCount = detail.representative_frames.length;
  const startAnchor = detail.trajectory_summary.start_anchor;
  const endAnchor = detail.trajectory_summary.end_anchor;
  const previewSrc =
    firstFrame !== null ? previewUrls[firstFrame.frame_index] : undefined;

  return (
    <section className={styles.page}>
      <PageHeader
        eyebrow="历史分析 · 轨迹"
        title={`轨迹 #${detail.track_id}`}
        description={detail.camera_display_name}
        actions={
          <div className={styles.actions}>
            <Link to="/history" className={styles.backLink}>
              <ChevronLeft size={14} strokeWidth={2} />
              返回列表
            </Link>
            <Link to={historyHref} style={{ textDecoration: "none" }}>
              <Button
                variant="primary"
                size="sm"
                leftIcon={<Film size={12} strokeWidth={2} />}
              >
                在历史中打开
              </Button>
            </Link>
          </div>
        }
      />

      <Card>
        <CardBody density="compact">
          <div className={styles.hero}>
            <div className={styles.heroFrame}>
              {firstFrame !== null && previewSrc !== undefined ? (
                <img
                  alt={`代表帧 ${firstFrame.frame_index + 1}`}
                  className={styles.heroFrameImg}
                  src={previewSrc}
                />
              ) : (
                <span className={styles.heroFrameEmpty}>暂无代表帧</span>
              )}
            </div>

            <div className={styles.heroSide}>
              <div className={styles.heroHead}>
                <span className={styles.heroId}>#{detail.track_id}</span>
                <Badge tone="info" variant="soft">
                  {formatTrackState(detail.state_summary)}
                </Badge>
                <Badge tone="primary" variant="outline">
                  {formatResultVersionLabel(detail)}
                </Badge>
              </div>

              <span className={styles.heroKey} title={detail.track_key}>
                {detail.track_key}
              </span>

              <div className={styles.trajBox} aria-label="轨迹示意">
                <svg
                  className={styles.trajSvg}
                  viewBox="0 0 100 56"
                  preserveAspectRatio="none"
                >
                  <line
                    x1={startAnchor[0] * 100}
                    y1={startAnchor[1] * 56}
                    x2={endAnchor[0] * 100}
                    y2={endAnchor[1] * 56}
                    stroke="var(--c-primary)"
                    strokeWidth="0.7"
                    strokeDasharray="1.5 1"
                  />
                  <circle
                    cx={startAnchor[0] * 100}
                    cy={startAnchor[1] * 56}
                    r="1.6"
                    fill="var(--c-success)"
                    stroke="var(--c-bg-elev-1)"
                    strokeWidth="0.4"
                  />
                  <circle
                    cx={endAnchor[0] * 100}
                    cy={endAnchor[1] * 56}
                    r="1.6"
                    fill="var(--c-danger)"
                    stroke="var(--c-bg-elev-1)"
                    strokeWidth="0.4"
                  />
                </svg>
              </div>

              <div className={styles.metaList}>
                <div className={styles.metaRow}>
                  <span className={styles.metaKey}>起</span>
                  <span className={styles.metaValue}>
                    {formatClock(detail.start_timestamp)}
                  </span>
                </div>
                <div className={styles.metaRow}>
                  <span className={styles.metaKey}>止</span>
                  <span className={styles.metaValue}>
                    {formatClock(detail.end_timestamp)}
                  </span>
                </div>
                <div className={styles.metaRow}>
                  <span className={styles.metaKey}>相机</span>
                  <span className={styles.metaValue}>
                    #{detail.camera_id}
                  </span>
                </div>
                <div className={styles.metaRow}>
                  <span className={styles.metaKey}>更新</span>
                  <span className={styles.metaValue}>
                    <RelativeTime value={detail.end_timestamp} />
                  </span>
                </div>
              </div>
            </div>
          </div>
        </CardBody>
      </Card>

      <div className={styles.metricsRow}>
        <MetricCard
          label="持续"
          value={detail.duration_seconds.toFixed(1)}
          unit="s"
        />
        <MetricCard label="观测" value={detail.observation_count} unit="帧" />
        <MetricCard
          label="代表帧"
          value={representativeCount}
          unit="张"
        />
        <MetricCard
          label="评分上限"
          value={
            firstFrame !== null
              ? firstFrame.score.toFixed(2)
              : "—"
          }
        />
      </div>

      {lifeline.length > 0 ? (
        <Card>
          <CardBody density="compact">
            <div className={styles.lifeline}>
              <h3 className={styles.lifelineTitle}>轨迹时间线</h3>
              <div className={styles.lifelineRow} aria-label="观测时间线">
                <span className={styles.lifelineBase} aria-hidden />
                <span
                  className={styles.lifelineSeg}
                  style={{ left: "0%", right: "0%" }}
                  aria-hidden
                />
                {lifeline.map((segment, index) => (
                  <span
                    key={`${index}-${segment.percent.toFixed(2)}`}
                    className={
                      segment.observed
                        ? styles.lifelineObserved
                        : styles.lifelineMissed
                    }
                    style={{ left: `${segment.percent}%` }}
                    aria-hidden
                  />
                ))}
              </div>
            </div>
          </CardBody>
        </Card>
      ) : null}

      {representativeCount > 0 ? (
        <Card>
          <CardBody density="compact">
            <ul className={styles.framesRow}>
              {detail.representative_frames.map((frame) => (
                <li className={styles.frameCard} key={frame.frame_index}>
                  {previewUrls[frame.frame_index] !== undefined ? (
                    <img
                      alt={`代表帧 ${frame.frame_index + 1}`}
                      className={styles.framePreview}
                      src={previewUrls[frame.frame_index]}
                    />
                  ) : (
                    <div className={styles.framePreview} />
                  )}
                  <div className={styles.frameMeta}>
                    <span className={styles.frameLabel}>
                      帧 {frame.frame_index + 1}
                    </span>
                    <span className={styles.frameSub}>
                      {formatClock(frame.absolute_timestamp)}
                    </span>
                    <Badge
                      tone={
                        frame.alignment_status === "aligned"
                          ? "success"
                          : "warning"
                      }
                      variant="soft"
                    >
                      {frame.alignment_status === "aligned"
                        ? "对齐"
                        : "未对齐"}
                    </Badge>
                    <Badge tone="neutral" variant="outline">
                      置信度 {frame.score.toFixed(2)}
                    </Badge>
                  </div>
                </li>
              ))}
            </ul>
          </CardBody>
        </Card>
      ) : null}
    </section>
  );
}
