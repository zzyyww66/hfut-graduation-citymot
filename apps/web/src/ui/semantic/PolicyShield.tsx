import { Tooltip } from "../primitives/Tooltip";

type Policy = "full" | "bounded" | "focus" | "sync";

type Props = { policy: Policy };

const META: Record<Policy, { label: string; cls: string; short: string }> = {
  full: { label: "全网格发布", cls: "ds-policy--full", short: "FULL" },
  bounded: { label: "有界网格", cls: "ds-policy--bound", short: "BND" },
  focus: { label: "仅聚焦发布", cls: "ds-policy--focus", short: "FOC" },
  sync: { label: "同步中", cls: "ds-policy--sync", short: "SYN" },
};

export function PolicyShield({ policy }: Props) {
  const meta = META[policy] ?? META.sync;
  return (
    <Tooltip label={meta.label}>
      <span className={`ds-policy ${meta.cls}`}>{meta.short}</span>
    </Tooltip>
  );
}
