import type { HistoryWorkspaceSnapshot } from "./types";

type HistoryDetailSummaryProps = {
  detailSummary: HistoryWorkspaceSnapshot["detail_summary"];
  exportCapabilities: HistoryWorkspaceSnapshot["export_capabilities"];
  serverTime: string;
};

function formatResultVersion(
  resultVersionId: number | null,
  resultVersionSlug: string | null,
) {
  if (resultVersionId === null || resultVersionSlug === null) {
    return "实时对齐工作区";
  }

  return `${resultVersionSlug} (#${resultVersionId})`;
}

function formatActiveMonitoringSource(source: string | null | undefined) {
  if (source === null || source === undefined || source === "") {
    return "不可用";
  }

  switch (source) {
    case "replay_dataset":
      return "回放数据集";
    case "fixed_demo_cache":
      return "固定演示缓存";
    case "realtime":
      return "实时";
    case "auto_startup":
      return "自动启动";
    default:
      return source.replace(/[_-]+/g, " ");
  }
}

function hasDistinctActiveMonitoringResultVersion(
  detailSummary: HistoryWorkspaceSnapshot["detail_summary"],
) {
  return (
    detailSummary.active_monitoring_result_version_id !== null &&
    detailSummary.active_monitoring_result_version_slug !== null &&
    (detailSummary.active_monitoring_result_version_id !==
      detailSummary.result_version_id ||
      detailSummary.active_monitoring_result_version_slug !==
        detailSummary.result_version_slug)
  );
}

export function HistoryDetailSummary({
  detailSummary,
  exportCapabilities,
  serverTime,
}: HistoryDetailSummaryProps) {
  return (
    <section className="history-detail" data-testid="history-detail-summary">
      <div className="history-detail__lead">
        <p className="page__eyebrow">详情摘要</p>
        <h3 className="history-detail__title">锚点上下文</h3>
      </div>

      <dl className="history-detail__facts">
        <div>
          <dt>锚点</dt>
          <dd>{detailSummary.anchor_at}</dd>
        </div>
        <div>
          <dt>窗口</dt>
          <dd>
            {detailSummary.window_start} 至 {detailSummary.window_end}
          </dd>
        </div>
        <div>
          <dt>主摄像头</dt>
          <dd>{detailSummary.primary_camera_name}</dd>
        </div>
        <div>
          <dt>结果集</dt>
          <dd>
            {formatResultVersion(
              detailSummary.result_version_id,
              detailSummary.result_version_slug,
            )}
          </dd>
        </div>
        {hasDistinctActiveMonitoringResultVersion(detailSummary) ? (
          <div>
            <dt>活跃监控结果</dt>
            <dd>
              {formatResultVersion(
                detailSummary.active_monitoring_result_version_id,
                detailSummary.active_monitoring_result_version_slug,
              )}
            </dd>
          </div>
        ) : null}
        {detailSummary.active_monitoring_result_origin ? (
          <div>
            <dt>活跃监控来源</dt>
            <dd>
              {formatActiveMonitoringSource(
                detailSummary.active_monitoring_result_origin,
              )}
            </dd>
          </div>
        ) : null}
        <div>
          <dt>对齐警告</dt>
          <dd>{detailSummary.alignment_warning_count_total}</dd>
        </div>
        <div>
          <dt>服务器时间</dt>
          <dd>{serverTime}</dd>
        </div>
      </dl>

      <div className="history-detail__exports">
        <span className="history-detail__chip">
          快照 {exportCapabilities.snapshot ? "已启用" : "已禁用"}
        </span>
        <span className="history-detail__chip">
          片段 {exportCapabilities.clip ? "已启用" : "已禁用"}
        </span>
      </div>

      <div className="history-detail__notes">
        <p className="history-detail__notes-label">工作区备注</p>
        {detailSummary.notes.length === 0 ? (
          <p className="history-detail__note">暂无工作区备注。</p>
        ) : (
          <ul className="history-detail__note-list">
            {detailSummary.notes.map((note) => (
              <li key={note} className="history-detail__note">
                {note}
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
