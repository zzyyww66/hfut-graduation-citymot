import type { ReactNode } from "react";
import { Inbox } from "lucide-react";

type EmptyStateProps = {
  icon?: ReactNode;
  title?: ReactNode;
  hint?: ReactNode;
  action?: ReactNode;
  className?: string;
};

export function EmptyState({ icon, title, hint, action, className }: EmptyStateProps) {
  const classes = ["ds-empty", className].filter(Boolean).join(" ");
  return (
    <div className={classes}>
      <span className="ds-empty__icon" aria-hidden>
        {icon ?? <Inbox size={32} strokeWidth={1.5} />}
      </span>
      {title ? <div className="ds-empty__title">{title}</div> : null}
      {hint ? <div className="ds-empty__hint">{hint}</div> : null}
      {action}
    </div>
  );
}
