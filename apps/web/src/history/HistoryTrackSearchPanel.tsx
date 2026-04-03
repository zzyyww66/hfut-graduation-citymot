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
          <p className="page__eyebrow">Track search</p>
          <h3 className="history-detail__title">Structured history search</h3>
        </div>
      </div>

      <div className="history-phase8-panel__form">
        <label className="history-phase8-panel__field">
          <span className="history-detail__notes-label">Minimum duration (seconds)</span>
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
          <span className="history-detail__notes-label">Summary state</span>
          <select
            className="history-phase8-panel__select"
            disabled={controlsDisabled || isSearching}
            onChange={(event) => {
              onSummaryStateChange(event.target.value as HistoryTrackSummaryState | "");
            }}
            value={summaryState}
          >
            <option value="">Any state</option>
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
          Search tracks
        </button>
        <p aria-live="polite" className="history-detail__note">
          {error ?? "Search within the active camera/time/version context."}
        </p>
      </div>

      {displayedSearchState !== null ? (
        <div className="history-detail__notes">
          <p className="history-detail__notes-label">Search state</p>
          <p className="history-detail__chip">{displayedSearchState}</p>
        </div>
      ) : null}

      {coverageState === "no_coverage" ? (
        <div className="history-detail__notes">
          <p className="history-detail__note">
            No result coverage for the selected version and window.
          </p>
        </div>
      ) : null}
      {coverageState === "incomplete" ? (
        <div className="history-detail__notes">
          <p className="history-detail__note">
            The selected result version is incomplete for this window.
          </p>
        </div>
      ) : null}
      {coverageState === "degraded" ? (
        <div className="history-detail__notes">
          <p className="history-detail__note">
            The selected result version is degraded for this window.
          </p>
        </div>
      ) : null}
      {coverageState === "covered" && hasSearched && results.length === 0 ? (
        <div className="history-detail__notes">
          <p className="history-detail__note">
            No matching tracks for the selected filters.
          </p>
        </div>
      ) : null}
      {coverageState === "covered" && hasSearched && results.length > 0 ? (
        <div className="history-detail__notes">
          <p className="history-detail__note">
            {total > results.length
              ? `Showing ${results.length} of ${total} matching tracks.`
              : `Showing ${total} matching tracks.`}
          </p>
        </div>
      ) : null}

      {results.length > 0 ? (
        <ul className="history-phase8-panel__list">
          {results.map((item) => (
            <li className="history-phase8-panel__list-item" key={item.track_key}>
              <div className="history-phase8-panel__list-copy">
                <Link className="history-phase8-panel__link" to={`/history/tracks/${item.track_key}`}>
                  Track {item.track_id}
                </Link>
                <span className="history-detail__note">
                  {item.result_version_slug ?? `result version ${item.result_version_id}`}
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
