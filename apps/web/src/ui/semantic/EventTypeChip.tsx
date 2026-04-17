import type { CSSProperties, ReactNode } from "react";
import {
  ArrowDownToLine,
  ArrowUpFromLine,
  Repeat,
  Timer,
  Orbit,
  Zap,
  Flame,
  Users,
  CircleDashed,
} from "lucide-react";

export type EventTypeKey =
  | "region_entry"
  | "region_exit"
  | "line_crossing"
  | "dwell"
  | "wandering"
  | "sudden_running"
  | "panic_dispersal"
  | "abnormal_gathering";

type Meta = {
  key: EventTypeKey;
  label: string;
  short: string;
  color: string;
  soft: string;
  icon: typeof Timer;
  severity: "info" | "warning" | "danger";
};

export const EVENT_TYPE_META: Record<EventTypeKey, Meta> = {
  region_entry: {
    key: "region_entry",
    label: "区域进入",
    short: "进入",
    color: "var(--c-evt-region-entry)",
    soft: "rgba(16, 185, 129, 0.14)",
    icon: ArrowDownToLine,
    severity: "info",
  },
  region_exit: {
    key: "region_exit",
    label: "区域离开",
    short: "离开",
    color: "var(--c-evt-region-exit)",
    soft: "rgba(14, 165, 233, 0.14)",
    icon: ArrowUpFromLine,
    severity: "info",
  },
  line_crossing: {
    key: "line_crossing",
    label: "越线",
    short: "越线",
    color: "var(--c-evt-line-crossing)",
    soft: "rgba(79, 70, 229, 0.14)",
    icon: Repeat,
    severity: "info",
  },
  dwell: {
    key: "dwell",
    label: "滞留",
    short: "滞留",
    color: "var(--c-evt-dwell)",
    soft: "rgba(245, 158, 11, 0.16)",
    icon: Timer,
    severity: "warning",
  },
  wandering: {
    key: "wandering",
    label: "徘徊",
    short: "徘徊",
    color: "var(--c-evt-wandering)",
    soft: "rgba(168, 85, 247, 0.14)",
    icon: Orbit,
    severity: "warning",
  },
  sudden_running: {
    key: "sudden_running",
    label: "突然奔跑",
    short: "奔跑",
    color: "var(--c-evt-sudden-running)",
    soft: "rgba(239, 68, 68, 0.14)",
    icon: Zap,
    severity: "danger",
  },
  panic_dispersal: {
    key: "panic_dispersal",
    label: "恐慌逃窜",
    short: "逃窜",
    color: "var(--c-evt-panic-dispersal)",
    soft: "rgba(225, 29, 72, 0.14)",
    icon: Flame,
    severity: "danger",
  },
  abnormal_gathering: {
    key: "abnormal_gathering",
    label: "异常聚集",
    short: "聚集",
    color: "var(--c-evt-abnormal-gath)",
    soft: "rgba(249, 115, 22, 0.14)",
    icon: Users,
    severity: "warning",
  },
};

export function getEventTypeMeta(key: string): Meta {
  return (EVENT_TYPE_META as Record<string, Meta>)[key] ?? {
    key: key as EventTypeKey,
    label: key,
    short: key,
    color: "var(--c-neutral)",
    soft: "var(--c-neutral-soft)",
    icon: CircleDashed,
    severity: "info",
  };
}

type Props = {
  type: string;
  variant?: "soft" | "solid" | "icon-only";
  short?: boolean;
  className?: string;
  extra?: ReactNode;
};

export function EventTypeChip({ type, variant = "soft", short, className, extra }: Props) {
  const meta = getEventTypeMeta(type);
  const Icon = meta.icon;
  const isSolid = variant === "solid";
  const iconOnly = variant === "icon-only";
  const classes = [
    "ds-evtchip",
    isSolid && "ds-evtchip--solid",
    className,
  ]
    .filter(Boolean)
    .join(" ");
  const style = {
    ["--_c" as never]: meta.color,
    ["--_c-soft" as never]: meta.soft,
  } as CSSProperties;

  if (iconOnly) {
    return (
      <span
        className={classes}
        style={{ ...style, padding: 4, width: 24, height: 24, justifyContent: "center" }}
        title={meta.label}
      >
        <Icon size={14} strokeWidth={2.2} />
      </span>
    );
  }

  return (
    <span className={classes} style={style} title={meta.label}>
      <span className="ds-evtchip__icon">
        <Icon size={12} strokeWidth={2.2} />
      </span>
      {short ? meta.short : meta.label}
      {extra}
    </span>
  );
}
