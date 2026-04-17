import type { ReactNode } from "react";

type TooltipProps = { label: ReactNode; children: ReactNode; className?: string };

export function Tooltip({ label, children, className }: TooltipProps) {
  const classes = ["ds-tooltip-wrap", className].filter(Boolean).join(" ");
  return (
    <span className={classes} tabIndex={0}>
      {children}
      <span className="ds-tooltip" role="tooltip">
        {label}
      </span>
    </span>
  );
}
