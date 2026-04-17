import { useEffect, useState } from "react";
import dayjs from "dayjs";
import relativeTime from "dayjs/plugin/relativeTime";
import "dayjs/locale/zh-cn";

dayjs.extend(relativeTime);
dayjs.locale("zh-cn");

type Props = {
  value: string | number | Date | null | undefined;
  prefix?: string;
  suffix?: boolean;
  staleAfterMs?: number;
  withAbsolute?: boolean;
  className?: string;
};

function toDayjs(value: string | number | Date | null | undefined) {
  if (value == null) return null;
  const d = dayjs(value);
  return d.isValid() ? d : null;
}

export function RelativeTime({
  value,
  prefix,
  suffix = true,
  staleAfterMs,
  withAbsolute,
  className,
}: Props) {
  const [, setTick] = useState(0);

  useEffect(() => {
    if (value == null) return;
    const handle = window.setInterval(() => setTick((t) => t + 1), 30_000);
    return () => window.clearInterval(handle);
  }, [value]);

  const m = toDayjs(value);
  if (!m) return <span className={["ds-rtime", className].filter(Boolean).join(" ")}>—</span>;

  const now = dayjs();
  const diff = Math.abs(now.diff(m));
  const stale = staleAfterMs != null && diff > staleAfterMs;
  const relative = m.fromNow(!suffix);
  const absolute = m.format("YYYY-MM-DD HH:mm:ss");

  return (
    <span
      className={["ds-rtime", className].filter(Boolean).join(" ")}
      data-stale={stale || undefined}
      title={absolute}
    >
      {prefix ? `${prefix} ` : ""}
      {withAbsolute ? `${m.format("HH:mm:ss")} · ${relative}` : relative}
    </span>
  );
}
