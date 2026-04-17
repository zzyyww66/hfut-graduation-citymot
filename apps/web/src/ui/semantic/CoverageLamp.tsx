import type { ReactNode } from "react";

type CoverageState = "ok" | "empty" | "degraded" | "incomplete" | "missing" | "unknown";

type Props = {
  state: CoverageState;
  label?: ReactNode;
  title?: string;
};

const STATE_LABEL: Record<CoverageState, string> = {
  ok: "覆盖完整",
  empty: "无事件",
  degraded: "质量异常",
  incomplete: "不完整",
  missing: "无数据",
  unknown: "未知",
};

export function CoverageLamp({ state, label, title }: Props) {
  const displayLabel = label ?? STATE_LABEL[state];
  return (
    <span className={`ds-cov ds-cov--${state}`} title={title ?? STATE_LABEL[state]}>
      <span className="ds-cov__dot" />
      <span>{displayLabel}</span>
    </span>
  );
}
