import type { ReactNode } from "react";
import { ArrowDownRight, ArrowUpRight, Minus } from "lucide-react";
import { Sparkline } from "./Sparkline";

type Props = {
  label: ReactNode;
  icon?: ReactNode;
  value: ReactNode;
  unit?: ReactNode;
  delta?: number;
  spark?: ReadonlyArray<number>;
  sparkColor?: string;
  footer?: ReactNode;
  className?: string;
};

function formatDelta(v: number): string {
  if (Math.abs(v) < 0.005) return "0%";
  const pct = Math.round(v * 100);
  return `${pct > 0 ? "+" : ""}${pct}%`;
}

export function MetricCard({
  label,
  icon,
  value,
  unit,
  delta,
  spark,
  sparkColor,
  footer,
  className,
}: Props) {
  const deltaTone =
    delta == null || Math.abs(delta) < 0.005
      ? "flat"
      : delta > 0
        ? "up"
        : "down";
  const DeltaIcon = deltaTone === "up" ? ArrowUpRight : deltaTone === "down" ? ArrowDownRight : Minus;

  return (
    <div className={["ds-metric", className].filter(Boolean).join(" ")}>
      <div className="ds-metric__label">
        {icon ? <span className="ds-metric__label-icon" aria-hidden>{icon}</span> : null}
        <span>{label}</span>
      </div>
      <div className="ds-metric__row">
        <span className="ds-metric__value">{value}</span>
        {unit ? <span className="ds-metric__unit">{unit}</span> : null}
        {delta != null ? (
          <span className={`ds-metric__delta ds-metric__delta--${deltaTone}`}>
            <DeltaIcon size={12} strokeWidth={2.4} />
            {formatDelta(delta)}
          </span>
        ) : null}
      </div>
      {spark && spark.length > 0 ? (
        <div className="ds-metric__spark">
          <Sparkline data={spark} height={32} width={200} stroke={sparkColor} />
        </div>
      ) : null}
      {footer}
    </div>
  );
}
