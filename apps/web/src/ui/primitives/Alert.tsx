import type { ReactNode } from "react";
import { AlertTriangle, CheckCircle2, Info, XCircle } from "lucide-react";

type AlertTone = "info" | "success" | "warning" | "danger";

type AlertProps = {
  tone?: AlertTone;
  title?: ReactNode;
  children?: ReactNode;
  icon?: ReactNode;
  className?: string;
};

const DEFAULT_ICON: Record<AlertTone, ReactNode> = {
  info: <Info size={16} strokeWidth={2} />,
  success: <CheckCircle2 size={16} strokeWidth={2} />,
  warning: <AlertTriangle size={16} strokeWidth={2} />,
  danger: <XCircle size={16} strokeWidth={2} />,
};

export function Alert({ tone = "info", title, children, icon, className }: AlertProps) {
  const classes = ["ds-alert", `ds-alert--${tone}`, className].filter(Boolean).join(" ");
  return (
    <div className={classes} role={tone === "danger" || tone === "warning" ? "alert" : "status"}>
      <span className="ds-alert__icon" aria-hidden>
        {icon ?? DEFAULT_ICON[tone]}
      </span>
      <div className="ds-alert__body">
        {title ? <div className="ds-alert__title">{title}</div> : null}
        {children ? <div className="ds-alert__detail">{children}</div> : null}
      </div>
    </div>
  );
}
