import type { ReactNode } from "react";

type Props = {
  value: number; // 0..1
  size?: number;
  thickness?: number;
  color?: string;
  trackColor?: string;
  label?: ReactNode;
  className?: string;
};

export function Donut({
  value,
  size = 56,
  thickness = 6,
  color,
  trackColor,
  label,
  className,
}: Props) {
  const clamped = Math.max(0, Math.min(1, Number.isFinite(value) ? value : 0));
  const r = (size - thickness) / 2;
  const circumference = 2 * Math.PI * r;
  const offset = circumference * (1 - clamped);
  const stroke = color ?? "var(--c-primary)";
  const track = trackColor ?? "var(--c-bg-inset)";

  return (
    <span
      className={["ds-donut", className].filter(Boolean).join(" ")}
      style={{ width: size, height: size }}
    >
      <svg className="ds-donut__svg" width={size} height={size}>
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          strokeWidth={thickness}
          className="ds-donut__track"
          stroke={track}
        />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          strokeWidth={thickness}
          className="ds-donut__arc"
          stroke={stroke}
          strokeDasharray={circumference}
          strokeDashoffset={offset}
        />
      </svg>
      {label != null ? <span className="ds-donut__label">{label}</span> : null}
    </span>
  );
}
