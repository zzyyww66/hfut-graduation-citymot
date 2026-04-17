import type { ReactNode } from "react";

export type StatusTone = "neutral" | "primary" | "success" | "warning" | "danger" | "info" | "muted";

type Props = {
  tone?: StatusTone;
  size?: "sm" | "md" | "lg";
  pulse?: boolean;
  label?: ReactNode;
  className?: string;
  title?: string;
};

export function StatusDot({ tone = "muted", size = "md", pulse, label, className, title }: Props) {
  const dotClasses = [
    "ds-dot",
    tone && `ds-dot--${tone}`,
    size === "sm" && "ds-dot--sm",
    size === "lg" && "ds-dot--lg",
    pulse && "ds-dot--pulse",
  ]
    .filter(Boolean)
    .join(" ");

  if (label == null) {
    return <span className={[dotClasses, className].filter(Boolean).join(" ")} title={title} aria-hidden />;
  }
  return (
    <span
      className={className}
      style={{ display: "inline-flex", alignItems: "center", gap: 6 }}
      title={title}
    >
      <span className={dotClasses} aria-hidden />
      <span style={{ fontSize: "var(--fs-xs)", color: "var(--c-text-2)" }}>{label}</span>
    </span>
  );
}
