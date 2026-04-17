import { Badge, EmptyState, StatusDot } from "../ui";

import styles from "./HistoryResultVersionPanel.module.css";
import type {
  HistoryResultVersionAvailabilityState,
  HistoryResultVersionOption,
} from "./types";

type HistoryResultVersionPanelProps = {
  disabled?: boolean;
  options: HistoryResultVersionOption[];
  selectedResultVersionId: number | null;
  onChange: (resultVersionId: number) => void;
};

const AVAILABILITY_META: Record<
  HistoryResultVersionAvailabilityState,
  { tone: "success" | "warning" | "danger" | "neutral"; label: string }
> = {
  covered: { tone: "success", label: "覆盖" },
  incomplete: { tone: "warning", label: "不完整" },
  degraded: { tone: "warning", label: "降级" },
  no_coverage: { tone: "danger", label: "无数据" },
};

function getSourceLabel(sourceType: HistoryResultVersionOption["source_type"]) {
  return sourceType === "realtime" ? "实时" : "离线";
}

export function HistoryResultVersionPanel({
  disabled = false,
  options,
  selectedResultVersionId,
  onChange,
}: HistoryResultVersionPanelProps) {
  if (options.length === 0) {
    return (
      <section data-testid="history-result-version-panel">
        <EmptyState title="暂无分析版本" hint="任务完成后将在此展示。" />
      </section>
    );
  }

  return (
    <section
      data-testid="history-result-version-panel"
      className={styles.root}
    >
      <ol className={styles.timeline}>
        {options.map((option) => {
          const selected = option.id === selectedResultVersionId;
          const meta = AVAILABILITY_META[option.availability_state];
          const clickable = option.is_selectable || selected;

          return (
            <li
              key={option.id}
              className={[
                styles.item,
                selected ? styles.itemSelected : "",
              ].join(" ")}
            >
              <span className={styles.rail} aria-hidden>
                <span className={styles.railLine} />
                <StatusDot
                  tone={
                    option.is_active_monitoring_version ? "primary" : "muted"
                  }
                  size="md"
                  pulse={option.is_active_monitoring_version}
                />
              </span>

              <button
                type="button"
                className={styles.card}
                disabled={disabled || !clickable}
                onClick={() => onChange(option.id)}
                aria-pressed={selected}
              >
                <div className={styles.cardHead}>
                  <span className={styles.title}>{option.display_name}</span>
                  {selected ? (
                    <Badge tone="primary" variant="solid">
                      当前
                    </Badge>
                  ) : null}
                </div>
                <div className={styles.cardMeta}>
                  <span className={styles.slug}>{option.slug}</span>
                  <Badge tone="neutral" variant="outline">
                    {getSourceLabel(option.source_type)}
                  </Badge>
                  <Badge tone={meta.tone} variant="soft">
                    {meta.label}
                  </Badge>
                  {option.is_active_monitoring_version ? (
                    <Badge tone="info" variant="soft">
                      监控中
                    </Badge>
                  ) : null}
                </div>
              </button>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
