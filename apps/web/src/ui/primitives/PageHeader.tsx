import type { ReactNode } from "react";

type PageHeaderProps = {
  eyebrow?: ReactNode;
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  className?: string;
};

export function PageHeader({ eyebrow, title, description, actions, className }: PageHeaderProps) {
  const classes = ["ds-pagehead", className].filter(Boolean).join(" ");
  return (
    <header className={classes}>
      <div className="ds-pagehead__meta">
        {eyebrow ? <span className="ds-pagehead__eyebrow">{eyebrow}</span> : null}
        <h1 className="ds-pagehead__title">{title}</h1>
        {description ? <span className="ds-pagehead__desc">{description}</span> : null}
      </div>
      {actions ? <div className="ds-pagehead__actions">{actions}</div> : null}
    </header>
  );
}
