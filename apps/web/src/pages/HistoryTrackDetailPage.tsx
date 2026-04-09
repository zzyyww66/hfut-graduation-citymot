import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import {
  fetchHistoryTrackPreviewUrl,
  getHistoryTrackDetail,
} from "../history/historyApi";
import type { HistoryTrackDetail } from "../history/types";

type HistoryTrackDetailPageProps = {
  accessToken: string;
};

function formatErrorMessage(error: unknown) {
  return error instanceof Error ? error.message : "加载轨迹详情失败。";
}

function formatResultVersion(detail: HistoryTrackDetail) {
  return detail.result_version_slug ?? `结果版本 ${detail.result_version_id}`;
}

function formatHandoffNotice(anchorState: HistoryTrackDetail["history_handoff"]["anchor_state"]) {
  return anchorState === "exact"
    ? "历史交接将重新打开此轨迹的精确回放锚点。"
    : "历史交接将使用此轨迹最近的有效回放锚点。";
}

function buildHistoryHref(detail: HistoryTrackDetail) {
  const params = new URLSearchParams();

  params.set("camera_id", String(detail.history_handoff.camera_id));
  params.set("anchor_at", detail.history_handoff.anchor_at);
  params.set("result_version_id", String(detail.history_handoff.result_version_id));

  return `/history?${params.toString()}`;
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
        if (!isCancelled) {
          setDetail(response);
        }
      })
      .catch((requestError) => {
        if (!isCancelled) {
          setError(formatErrorMessage(requestError));
        }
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
      if (isCancelled) {
        return;
      }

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

  if (error !== null) {
    return (
      <section className="page">
        <p>{error}</p>
      </section>
    );
  }

  if (detail === null) {
    return (
      <section className="page">
        <p>正在加载轨迹详情...</p>
      </section>
    );
  }

  return (
    <section className="page history-track-detail">
      <div className="page__lead">
        <div>
          <p className="page__eyebrow">Phase 8 轨迹详情</p>
          <h2 className="page__title">轨迹 {detail.track_id}</h2>
        </div>
        <span className="page__route">{detail.track_key}</span>
      </div>

      <div className="history-track-detail__grid">
        <section className="history-detail">
          <div className="history-detail__lead">
            <div>
              <p className="page__eyebrow">轨迹摘要</p>
              <h3 className="history-detail__title">回放上下文</h3>
            </div>
          </div>

          <div className="history-detail__exports">
            <span className="history-detail__chip">状态 {detail.state_summary}</span>
            <span className="history-detail__chip">
              {detail.observation_count} 个观测
            </span>
          </div>

          <dl className="history-detail__facts">
            <div>
              <dt>摄像头</dt>
              <dd>{detail.camera_display_name}</dd>
            </div>
            <div>
              <dt>摄像头 ID</dt>
              <dd>{detail.camera_id}</dd>
            </div>
            <div>
              <dt>结果版本</dt>
              <dd>{formatResultVersion(detail)}</dd>
            </div>
            <div>
              <dt>开始</dt>
              <dd>{detail.start_timestamp}</dd>
            </div>
            <div>
              <dt>结束</dt>
              <dd>{detail.end_timestamp}</dd>
            </div>
            <div>
              <dt>持续时间</dt>
              <dd>{detail.duration_seconds.toFixed(1)}s</dd>
            </div>
            <div>
              <dt>观测数量</dt>
              <dd>{detail.observation_count}</dd>
            </div>
            <div>
              <dt>轨迹状态</dt>
              <dd>{detail.state_summary}</dd>
            </div>
            <div>
              <dt>轨迹</dt>
              <dd>
                {detail.trajectory_summary.dominant_state} 从{" "}
                {detail.trajectory_summary.start_anchor.join(", ")} 到{" "}
                {detail.trajectory_summary.end_anchor.join(", ")}
              </dd>
            </div>
          </dl>

          <div className="history-detail__notes">
            <p className="history-detail__notes-label">历史交接</p>
            <p className="history-detail__note">
              {formatHandoffNotice(detail.history_handoff.anchor_state)}
            </p>
            <p className="history-detail__note">
              锚点 {detail.history_handoff.anchor_at}，摄像头{" "}
              {detail.history_handoff.camera_id}。
            </p>
          </div>

          <div className="history-analysis-job-detail__actions">
            <Link className="history-phase8-panel__link" to={buildHistoryHref(detail)}>
              在历史中打开
            </Link>
          </div>
        </section>

        <section className="history-detail">
          <div className="history-detail__lead">
            <div>
              <p className="page__eyebrow">代表帧</p>
              <h3 className="history-detail__title">预览条</h3>
            </div>
          </div>

          {detail.representative_frames.length === 0 ? (
            <div className="history-detail__notes">
              <p className="history-detail__note">
                此轨迹暂无可用的代表帧预览。
              </p>
            </div>
          ) : (
            <ul className="history-track-detail__frames">
              {detail.representative_frames.map((frame) => (
                <li className="history-track-detail__frame" key={frame.frame_index}>
                  <img
                    alt={`代表帧 ${frame.frame_index + 1}`}
                    className="history-track-detail__frame-preview"
                    src={previewUrls[frame.frame_index]}
                  />
                  <div className="history-track-detail__frame-meta">
                    <strong>代表帧 {frame.frame_index + 1}</strong>
                    <span className="history-detail__note">
                      捕获于 {frame.absolute_timestamp}
                    </span>
                    <span className="history-detail__note">
                      评分 {frame.score.toFixed(2)}
                    </span>
                    <span className="history-detail__note">
                      {frame.alignment_status}
                    </span>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </section>
  );
}
