import type { ButtonHTMLAttributes, ReactNode } from "react";

type ButtonVariant = "default" | "primary" | "ghost" | "danger" | "subtle";
type ButtonSize = "sm" | "md" | "lg";

type ButtonProps = Omit<ButtonHTMLAttributes<HTMLButtonElement>, "children"> & {
  children: ReactNode;
  variant?: ButtonVariant;
  size?: ButtonSize;
  leftIcon?: ReactNode;
  rightIcon?: ReactNode;
  loading?: boolean;
};

export function Button({
  children,
  variant = "default",
  size = "md",
  leftIcon,
  rightIcon,
  loading,
  className,
  disabled,
  type = "button",
  ...rest
}: ButtonProps) {
  const classes = [
    "ds-btn",
    variant !== "default" && `ds-btn--${variant}`,
    size === "sm" && "ds-btn--sm",
    size === "lg" && "ds-btn--lg",
    loading && "ds-btn--loading",
    className,
  ]
    .filter(Boolean)
    .join(" ");
  return (
    <button
      type={type}
      className={classes}
      disabled={disabled || loading}
      {...rest}
    >
      {loading ? <span className="ds-btn__spinner" aria-hidden /> : leftIcon}
      {children}
      {rightIcon}
    </button>
  );
}

type IconButtonProps = Omit<ButtonHTMLAttributes<HTMLButtonElement>, "children"> & {
  icon: ReactNode;
  label: string;
  variant?: ButtonVariant;
  size?: "sm" | "md" | "lg";
};

export function IconButton({
  icon,
  label,
  variant = "ghost",
  size = "md",
  className,
  type = "button",
  ...rest
}: IconButtonProps) {
  const classes = [
    "ds-btn",
    "ds-icon-btn",
    variant !== "default" && `ds-btn--${variant}`,
    size === "sm" && "ds-icon-btn--sm",
    size === "lg" && "ds-icon-btn--lg",
    className,
  ]
    .filter(Boolean)
    .join(" ");
  return (
    <button type={type} className={classes} aria-label={label} title={label} {...rest}>
      {icon}
    </button>
  );
}
