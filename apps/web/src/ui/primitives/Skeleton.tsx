type SkeletonProps = {
  width?: number | string;
  height?: number | string;
  radius?: number | string;
  className?: string;
};

export function Skeleton({ width, height, radius, className }: SkeletonProps) {
  const style = {
    width: typeof width === "number" ? `${width}px` : width ?? "100%",
    height: typeof height === "number" ? `${height}px` : height ?? "12px",
    borderRadius: typeof radius === "number" ? `${radius}px` : radius ?? "var(--rd-sm)",
  };
  return (
    <span
      aria-hidden
      className={["ds-skeleton", className].filter(Boolean).join(" ")}
      style={style}
    />
  );
}
