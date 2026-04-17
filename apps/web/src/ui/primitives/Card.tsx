import type { ReactNode } from "react";

type CardProps = {
  children: ReactNode;
  variant?: "default" | "elevated" | "inset" | "flat";
  interactive?: boolean;
  className?: string;
  onClick?: () => void;
  id?: string;
  role?: string;
  "aria-label"?: string;
  "data-testid"?: string;
};

export function Card({
  children,
  variant = "default",
  interactive,
  className,
  onClick,
  id,
  role,
  "aria-label": ariaLabel,
  "data-testid": testId,
}: CardProps) {
  const classes = [
    "ds-card",
    variant === "elevated" && "ds-card--elevated",
    variant === "inset" && "ds-card--inset",
    variant === "flat" && "ds-card--flat",
    interactive && "ds-card--interactive",
    className,
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <div
      id={id}
      role={role ?? (interactive ? "button" : undefined)}
      aria-label={ariaLabel}
      data-testid={testId}
      className={classes}
      onClick={onClick}
      tabIndex={interactive ? 0 : undefined}
    >
      {children}
    </div>
  );
}

type CardHeaderProps = {
  title?: ReactNode;
  sub?: ReactNode;
  actions?: ReactNode;
  children?: ReactNode;
};

export function CardHeader({ title, sub, actions, children }: CardHeaderProps) {
  if (children) {
    return <div className="ds-card__header">{children}</div>;
  }
  return (
    <div className="ds-card__header">
      <div>
        {title ? <div className="ds-card__title">{title}</div> : null}
        {sub ? <div className="ds-card__sub">{sub}</div> : null}
      </div>
      {actions ? <div className="ds-card__actions">{actions}</div> : null}
    </div>
  );
}

type CardBodyProps = {
  children: ReactNode;
  density?: "default" | "compact" | "dense";
  className?: string;
};

export function CardBody({ children, density = "default", className }: CardBodyProps) {
  const classes = [
    "ds-card__body",
    density === "compact" && "ds-card__body--compact",
    density === "dense" && "ds-card__body--dense",
    className,
  ]
    .filter(Boolean)
    .join(" ");
  return <div className={classes}>{children}</div>;
}
