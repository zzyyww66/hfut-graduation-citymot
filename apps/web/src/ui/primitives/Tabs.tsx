import type { ReactNode } from "react";

type TabsProps = { children: ReactNode; variant?: "segment" | "line"; className?: string };
export function Tabs({ children, className }: TabsProps) {
  return <div className={className}>{children}</div>;
}

type TabListProps = {
  children: ReactNode;
  variant?: "segment" | "line";
  "aria-label"?: string;
};
export function TabList({ children, variant = "segment", ...rest }: TabListProps) {
  const cls = variant === "line" ? "ds-tablist ds-tablist--line" : "ds-tablist";
  return <div role="tablist" className={cls} {...rest}>{children}</div>;
}

type TabProps = {
  active: boolean;
  onSelect: () => void;
  children: ReactNode;
  count?: number;
  variant?: "segment" | "line";
  icon?: ReactNode;
  id?: string;
};
export function Tab({ active, onSelect, children, count, variant = "segment", icon, id }: TabProps) {
  const cls = [
    "ds-tab",
    variant === "line" && "ds-tab--line",
    active && "ds-tab--active",
  ]
    .filter(Boolean)
    .join(" ");
  return (
    <button
      id={id}
      role="tab"
      aria-selected={active}
      className={cls}
      onClick={onSelect}
      type="button"
    >
      {icon}
      {children}
      {count != null ? <span className="ds-tab__count">{count}</span> : null}
    </button>
  );
}

type TabPanelProps = { active: boolean; children: ReactNode; id?: string };
export function TabPanel({ active, children, id }: TabPanelProps) {
  if (!active) return null;
  return (
    <div role="tabpanel" id={id} className="ds-tabpanel">
      {children}
    </div>
  );
}
