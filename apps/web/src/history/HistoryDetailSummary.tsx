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
    return "Live-aligned workspace";
  }

  return `${resultVersionSlug} (#${resultVersionId})`;
}

function formatActiveMonitoringSource(source: string | null | undefined) {
  if (source === null || source === undefined || source === "") {
    return "Unavailable";
  }

  switch (source) {
    case "replay_dataset":
      return "Replay dataset";
    case "fixed_demo_cache":
      return "Fixed demo cache";
    case "realtime":
      return "Realtime";
    case "auto_startup":
      return "Auto startup";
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
        <p className="page__eyebrow">Detail summary</p>
        <h3 className="history-detail__title">Anchor context</h3>
      </div>

      <dl className="history-detail__facts">
        <div>
          <dt>Anchor</dt>
          <dd>{detailSummary.anchor_at}</dd>
        </div>
        <div>
          <dt>Window</dt>
          <dd>
            {detailSummary.window_start} to {detailSummary.window_end}
          </dd>
        </div>
        <div>
          <dt>Primary camera</dt>
          <dd>{detailSummary.primary_camera_name}</dd>
        </div>
        <div>
          <dt>Result set</dt>
          <dd>
            {formatResultVersion(
              detailSummary.result_version_id,
              detailSummary.result_version_slug,
            )}
          </dd>
        </div>
        {hasDistinctActiveMonitoringResultVersion(detailSummary) ? (
          <div>
            <dt>Active monitoring result</dt>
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
            <dt>Active monitoring source</dt>
            <dd>
              {formatActiveMonitoringSource(
                detailSummary.active_monitoring_result_origin,
              )}
            </dd>
          </div>
        ) : null}
        <div>
          <dt>Alignment warnings</dt>
          <dd>{detailSummary.alignment_warning_count_total}</dd>
        </div>
        <div>
          <dt>Server time</dt>
          <dd>{serverTime}</dd>
        </div>
      </dl>

      <div className="history-detail__exports">
        <span className="history-detail__chip">
          Snapshot {exportCapabilities.snapshot ? "enabled" : "disabled"}
        </span>
        <span className="history-detail__chip">
          Clip {exportCapabilities.clip ? "enabled" : "disabled"}
        </span>
      </div>

      <div className="history-detail__notes">
        <p className="history-detail__notes-label">Workspace notes</p>
        {detailSummary.notes.length === 0 ? (
          <p className="history-detail__note">No workspace notes.</p>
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
