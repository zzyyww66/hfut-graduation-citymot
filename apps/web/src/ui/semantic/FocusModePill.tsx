import { Lock, Target, Repeat, RefreshCw } from "lucide-react";
import { Tooltip } from "../primitives/Tooltip";

type FocusMode = "manual_locked" | "manual_follow" | "auto" | "syncing";

type Props = {
  mode: FocusMode;
  compact?: boolean;
};

const META: Record<FocusMode, { label: string; cls: string; icon: typeof Lock }> = {
  manual_locked: { label: "手动锁定", cls: "ds-focuspill--locked", icon: Lock },
  manual_follow: { label: "手动聚焦（自动跟随）", cls: "ds-focuspill--manual", icon: Target },
  auto: { label: "自动跟随", cls: "ds-focuspill--auto", icon: Repeat },
  syncing: { label: "同步中", cls: "ds-focuspill--syncing", icon: RefreshCw },
};

export function FocusModePill({ mode, compact }: Props) {
  const meta = META[mode] ?? META.auto;
  const Icon = meta.icon;
  const short = mode === "manual_follow" ? "跟随" : mode === "manual_locked" ? "锁定" : mode === "auto" ? "自动" : "同步";
  return (
    <Tooltip label={meta.label}>
      <span className={`ds-focuspill ${meta.cls}`}>
        <Icon size={12} strokeWidth={2.2} />
        {compact ? short : meta.label}
      </span>
    </Tooltip>
  );
}
