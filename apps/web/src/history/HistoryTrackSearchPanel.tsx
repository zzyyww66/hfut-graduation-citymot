import { Link } from "react-router-dom";
import { Search } from "lucide-react";

import {
  Badge,
  Button,
  CoverageLamp,
  EmptyState,
  Field,
  Select,
  TextInput,
} from "../ui";

import styles from "./HistoryTrackSearchPanel.module.css";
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

const COVERAGE_TO_LAMP: Record<
  HistoryTrackCoverageState,
  "ok" | "degraded" | "incomplete" | "missing"
> = {
  covered: "ok",
  degraded: "degraded",
  incomplete: "incomplete",
  no_coverage: "missing",
};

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
  const lampState = coverageState !== null
    ? hasSearched && coverageState === "covered" && results.length === 0
      ? "empty"
      : COVERAGE_TO_LAMP[coverageState]
    : null;

  return (
    <section
      data-testid="history-track-search-panel"
      className={styles.root}
    >
      <div className={styles.controlsRow}>
        <Field label="最短持续(秒)" className={styles.fieldShort}>
          <TextInput
            disabled={controlsDisabled || isSearching}
            inputMode="numeric"
            onChange={(event) => onMinDurationSecondsChange(event.target.value)}
            value={minDurationSeconds}
          />
        </Field>

        <Field label="状态" className={styles.fieldShort}>
          <Select
            disabled={controlsDisabled || isSearching}
            onChange={(event) =>
              onSummaryStateChange(
                event.target.value as HistoryTrackSummaryState | "",
              )
            }
            value={summaryState}
          >
            <option value="">全部</option>
            <option value="tracked">tracked</option>
          </Select>
        </Field>

        <div className={styles.searchBtnWrap}>
          <Button
            variant="primary"
            size="sm"
            leftIcon={<Search size={12} strokeWidth={2} />}
            disabled={controlsDisabled || isSearching}
            onClick={onSearch}
          >
            搜索
          </Button>
        </div>
      </div>

      {lampState !== null ? (
        <div className={styles.statusRow}>
          <CoverageLamp state={lampState} />
          {hasSearched && results.length > 0 ? (
            <span className={styles.count}>
              {total > results.length
                ? `${results.length} / ${total}`
                : `${total} 条`}
            </span>
          ) : null}
        </div>
      ) : null}

      {error !== null ? (
        <p className={styles.errorLine} aria-live="polite">
          {error}
        </p>
      ) : null}

      {results.length > 0 ? (
        <ul className={styles.list}>
          {results.map((item) => (
            <li key={item.track_key}>
              <Link
                className={styles.card}
                to={`/history/tracks/${item.track_key}`}
              >
                <div className={styles.cardHead}>
                  <span className={styles.title}>轨迹 #{item.track_id}</span>
                  <Badge tone="neutral" variant="soft">
                    {item.duration_seconds.toFixed(1)}s
                  </Badge>
                </div>
                <div className={styles.cardMeta}>
                  <span className={styles.slug}>
                    {item.result_version_slug ?? `v${item.result_version_id}`}
                  </span>
                  <Badge tone="info" variant="outline">
                    {item.observation_count} 帧
                  </Badge>
                  <Badge tone="neutral" variant="outline">
                    分 {item.max_score.toFixed(2)}
                  </Badge>
                </div>
              </Link>
            </li>
          ))}
        </ul>
      ) : hasSearched && lampState === "empty" ? (
        <EmptyState
          icon={<Search size={24} strokeWidth={1.6} />}
          title="无匹配轨迹"
          hint="尝试放宽最短持续时间。"
        />
      ) : null}
    </section>
  );
}
