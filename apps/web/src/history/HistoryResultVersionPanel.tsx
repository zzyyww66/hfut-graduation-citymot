import type { HistoryResultVersionOption } from "./types";

type HistoryResultVersionPanelProps = {
  disabled?: boolean;
  options: HistoryResultVersionOption[];
  selectedResultVersionId: number | null;
  onChange: (resultVersionId: number) => void;
};

function formatOptionRoleLabel(option: HistoryResultVersionOption) {
  return option.is_active_monitoring_version ? "活跃监控" : "手动替代";
}

function formatOptionLabel(option: HistoryResultVersionOption) {
  return `${option.display_name} (${formatOptionRoleLabel(option)}) [${option.availability_state}]`;
}

export function HistoryResultVersionPanel({
  disabled = false,
  options,
  selectedResultVersionId,
  onChange,
}: HistoryResultVersionPanelProps) {
  return (
    <section className="history-detail history-phase8-panel" data-testid="history-result-version-panel">
      <div className="history-detail__lead">
        <div>
          <p className="page__eyebrow">结果版本</p>
          <h3 className="history-detail__title">版本感知回放</h3>
        </div>
      </div>

      {options.length === 0 ? (
        <div className="history-detail__notes">
          <p className="history-detail__note">
            当前历史工作区暂无可用的结果版本。
          </p>
        </div>
      ) : (
        <>
          <label className="history-phase8-panel__field">
            <span className="history-detail__notes-label">结果版本</span>
            <select
              aria-label="结果版本"
              className="history-phase8-panel__select"
              disabled={disabled}
              onChange={(event) => {
                const nextResultVersionId = Number.parseInt(event.target.value, 10);
                if (Number.isFinite(nextResultVersionId)) {
                  onChange(nextResultVersionId);
                }
              }}
              value={selectedResultVersionId ?? ""}
            >
              {options.map((option) => (
                <option
                  disabled={!option.is_selectable && option.id !== selectedResultVersionId}
                  key={option.id}
                  value={option.id}
                >
                  {formatOptionLabel(option)}
                </option>
              ))}
            </select>
          </label>

          <ul className="history-phase8-panel__list">
            {options.map((option) => (
              <li className="history-phase8-panel__list-item" key={option.id}>
                <div className="history-phase8-panel__list-copy">
                  <strong>{option.display_name}</strong>
                  <span className="history-detail__note">{option.slug}</span>
                </div>
                <div className="history-phase8-panel__list-meta">
                  <span className="history-phase8-panel__badge">
                    {option.source_type}
                  </span>
                  <span className="history-phase8-panel__badge">
                    {formatOptionRoleLabel(option)}
                  </span>
                  <span className="history-phase8-panel__badge history-phase8-panel__badge--state">
                    {option.availability_state}
                  </span>
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
