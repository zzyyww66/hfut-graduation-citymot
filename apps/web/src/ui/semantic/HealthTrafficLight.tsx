import { Tooltip } from "../primitives/Tooltip";

type SegState = "on" | "off" | "warn" | "error";

type Props = {
  stream?: SegState;
  recording?: SegState;
  analysis?: SegState;
  title?: string;
  compact?: boolean;
};

const segLabel: Record<"stream" | "recording" | "analysis", string> = {
  stream: "流",
  recording: "录",
  analysis: "析",
};
const stateLabel: Record<SegState, string> = {
  on: "正常",
  off: "关闭",
  warn: "告警",
  error: "错误",
};

export function HealthTrafficLight({
  stream = "off",
  recording = "off",
  analysis = "off",
  title,
  compact,
}: Props) {
  const items: Array<{ key: "stream" | "recording" | "analysis"; value: SegState }> = [
    { key: "stream", value: stream },
    { key: "recording", value: recording },
    { key: "analysis", value: analysis },
  ];

  return (
    <Tooltip
      label={
        title ??
        items.map((it) => `${segLabel[it.key]}: ${stateLabel[it.value]}`).join(" · ")
      }
    >
      <span className="ds-health" role="img" aria-label="健康指示灯">
        {items.map((it) => {
          const cls = [
            "ds-health__seg",
            `ds-health__seg--${it.key === "recording" ? "rec" : it.key === "analysis" ? "anal" : it.key}`,
            it.value === "on" && "ds-health__seg--on",
            it.value === "warn" && "ds-health__seg--warn",
            it.value === "error" && "ds-health__seg--error",
          ]
            .filter(Boolean)
            .join(" ");
          return <span key={it.key} className={cls} />;
        })}
        {compact ? null : null}
      </span>
    </Tooltip>
  );
}
