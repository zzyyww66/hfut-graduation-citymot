import type { ReactNode } from "react";

export type BadgeTone = "neutral" | "primary" | "success" | "warning" | "danger" | "info";
export type BadgeVariant = "soft" | "solid" | "outline";

type BadgeProps = {
  children: ReactNode;
  tone?: BadgeTone;
  variant?: BadgeVariant;
  dot?: boolean;
  icon?: ReactNode;
  className?: string;
  title?: string;
};

export function Badge({
  children,
  tone = "neutral",
  variant = "soft",
  dot,
  icon,
  className,
  title,
}: BadgeProps) {
  const classes = [
    "ds-badge",
    `ds-badge--${tone}`,
    `ds-badge--${variant}`,
    className,
  ]
    .filter(Boolean)
    .join(" ");
  return (
    <span className={classes} title={title}>
      {dot ? <span className="ds-badge__dot" aria-hidden /> : null}
      {icon ? <span aria-hidden style={{ display: "inline-flex" }}>{icon}</span> : null}
      {children}
    </span>
  );
}
