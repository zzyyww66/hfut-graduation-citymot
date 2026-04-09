import { Link } from "react-router-dom";

import type {
  HistoryTrackCoverageState,
  HistoryTrackSearchItem,
  HistoryTrackSummaryState,
} from "./types";

type HistoryTrackSearchPanelProps = {
  controlsDisabled?: boolean;
  coverageState: HistoryTrackCoverageState | null;
  error?: string | null;
  hasSearched: boolean;
  isSearching?: boolean;
  minDurationSeconds: string;
  onMinDurationSecondsChange: (value: string) => void;
  onSearch: () => void;
  onSummaryStateChange: (value: HistoryTrackSummaryState | "") => void;
  results: HistoryTrackSearchItem[];
  summaryState: HistoryTrackSummaryState | "";
  total: number;
};

function getDisplayedSearchState(
  coverageState: HistoryTrackCoverageState | null,
  hasSearched: boolean,
  results: HistoryTrackSearchItem[],
) {
  if (!hasSearched || coverageState === null) {
    return null;
  }

  if (coverageState !== "covered") {
    return coverageState;
  }

  return results.length === 0 ? "covered-empty" : "covered";
}

export function HistoryTrackSearchPanel({
  controlsDisabled = false,
  coverageState,
  error = null,
  hasSearched,
  isSearching = false,
  minDurationSeconds,
  onMinDurationSecondsChange,
  onSearch,
  onSummaryStateChange,
  results,
  summaryState,
  total,
}: HistoryTrackSearchPanelProps) {
  const displayedSearchState = getDisplayedSearchState(
    coverageState,
    hasSearched,
    results,
  );

  return (
    <section className="history-detail history-phase8-panel" data-testid="history-track-search-panel">
      <div className="history-detail__lead">
        <div>
          <p className="page__eyebrow">轨迹搜索</p>
          <h3 className="history-detail__title">结构化历史搜索</h3>
        </div>
      </div>

      <div className="history-phase8-panel__form">
        <label className="history-phase8-panel__field">
          <span className="history-detail__notes-label">最小持续时间（秒）</span>
          <input
            className="history-phase8-panel__input"
            disabled={controlsDisabled || isSearching}
            min="0"
            onChange={(event) => {
              onMinDurationSecondsChange(event.target.value);
            }}
            step="1"
            type="number"
            value={minDurationSeconds}
          />
        </label>
        <label className="history-phase8-panel__field">
          <span className="history-detail__notes-label">状态摘要</span>
          <select
            className="history-phase8-panel__select"
            disabled={controlsDisabled || isSearching}
            onChange={(event) => {
              onSummaryStateChange(event.target.value as HistoryTrackSummaryState | "");
            }}
            value={summaryState}
          >
            <option value="">所有状态</option>
            <option value="tracked">tracked</option>
          </select>
        </label>
      </div>

      <div className="history-detail__notes">
        <button
          className="session-button"
          disabled={controlsDisabled || isSearching}
          onClick={onSearch}
          type="button"
        >
          搜索轨迹
        </button>
        <p aria-live="polite" className="history-detail__note">
          {error ?? "在当前摄像头/时间/版本上下文中搜索。"}
        </p>
      </div>

      {displayedSearchState !== null ? (
        <div className="history-detail__notes">
          <p className="history-detail__notes-label">搜索状态</p>
          <p className="history-detail__chip">{displayedSearchState}</p>
        </div>
      ) : null}

      {coverageState === "no_coverage" ? (
        <div className="history-detail__notes">
          <p className="history-detail__note">
            所选版本和窗口无结果覆盖。
          </p>
        </div>
      ) : null}
      {coverageState === "incomplete" ? (
        <div className="history-detail__notes">
          <p className="history-detail__note">
            所选结果版本在此窗口内不完整。
          </p>
        </div>
      ) : null}
      {coverageState === "degraded" ? (
        <div className="history-detail__notes">
          <p className="history-detail__note">
            所选结果版本在此窗口内已降级。
          </p>
        </div>
      ) : null}
      {coverageState === "covered" && hasSearched && results.length === 0 ? (
        <div className="history-detail__notes">
          <p className="history-detail__note">
            当前过滤条件下无匹配轨迹。
          </p>
        </div>
      ) : null}
      {coverageState === "covered" && hasSearched && results.length > 0 ? (
        <div className="history-detail__notes">
          <p className="history-detail__note">
            {total > results.length
              ? `显示 ${results.length} / ${total} 条匹配轨迹。`
              : `显示 ${total} 条匹配轨迹。`}
          </p>
        </div>
      ) : null}

      {results.length > 0 ? (
        <ul className="history-phase8-panel__list">
          {results.map((item) => (
            <li className="history-phase8-panel__list-item" key={item.track_key}>
              <div className="history-phase8-panel__list-copy">
                <Link className="history-phase8-panel__link" to={`/history/tracks/${item.track_key}`}>
                  轨迹 {item.track_id}
                </Link>
                <span className="history-detail__note">
                  {item.result_version_slug ?? `结果版本 ${item.result_version_id}`}
                </span>
              </div>
              <div className="history-phase8-panel__list-meta">
                <span className="history-phase8-panel__badge">
                  {item.duration_seconds.toFixed(1)}s
                </span>
                <span className="history-phase8-panel__badge">
                  {item.observation_count} obs
                </span>
              </div>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}
