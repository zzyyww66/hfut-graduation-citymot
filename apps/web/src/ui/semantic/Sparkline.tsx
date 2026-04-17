import { useMemo } from "react";

type Props = {
  data: ReadonlyArray<number>;
  width?: number;
  height?: number;
  stroke?: string;
  fill?: boolean;
  showDot?: boolean;
  className?: string;
};

export function Sparkline({
  data,
  width = 120,
  height = 32,
  stroke,
  fill = true,
  showDot = true,
  className,
}: Props) {
  const { linePath, areaPath, lastPoint } = useMemo(() => {
    if (data.length === 0) {
      return { linePath: "", areaPath: "", lastPoint: null };
    }
    const min = Math.min(...data, 0);
    const max = Math.max(...data, 1);
    const range = max - min || 1;
    const step = width / Math.max(data.length - 1, 1);

    const points = data.map((v, i) => {
      const x = i * step;
      const y = height - ((v - min) / range) * height;
      return [x, y] as const;
    });

    const line = points.map(([x, y], i) => `${i === 0 ? "M" : "L"}${x.toFixed(2)} ${y.toFixed(2)}`).join(" ");
    const area = `${line} L${points[points.length - 1][0].toFixed(2)} ${height} L0 ${height} Z`;
    return { linePath: line, areaPath: area, lastPoint: points[points.length - 1] };
  }, [data, width, height]);

  const strokeColor = stroke ?? "var(--c-primary)";

  return (
    <svg
      className={["ds-spark", className].filter(Boolean).join(" ")}
      viewBox={`0 0 ${width} ${height}`}
      preserveAspectRatio="none"
      style={{ color: strokeColor }}
      aria-hidden
    >
      {fill && areaPath ? <path className="ds-spark__fill" d={areaPath} /> : null}
      {linePath ? <path className="ds-spark__line" d={linePath} /> : null}
      {showDot && lastPoint ? (
        <circle className="ds-spark__dot" cx={lastPoint[0]} cy={lastPoint[1]} r={1.8} />
      ) : null}
    </svg>
  );
}
