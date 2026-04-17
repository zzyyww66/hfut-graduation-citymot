type Segment = {
  key: string;
  value: number;
  tone: "ok" | "warn" | "err" | "idle";
  label?: string;
};

type Props = {
  segments: Segment[];
  total?: number;
  className?: string;
};

export function HealthBar({ segments, total, className }: Props) {
  const sum = (total ?? segments.reduce((acc, s) => acc + s.value, 0)) || 1;
  return (
    <div
      className={["ds-hbar", className].filter(Boolean).join(" ")}
      role="img"
      aria-label={segments.map((s) => `${s.label ?? s.key}: ${s.value}`).join(" · ")}
    >
      {segments.map((seg) => (
        <span
          key={seg.key}
          className={`ds-hbar__seg ds-hbar__seg--${seg.tone}`}
          style={{ width: `${(seg.value / sum) * 100}%` }}
          title={`${seg.label ?? seg.key}: ${seg.value}`}
        />
      ))}
    </div>
  );
}
