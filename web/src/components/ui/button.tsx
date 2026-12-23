import { forwardRef, type ButtonHTMLAttributes, type ReactNode } from "react";
import { Loader2 } from "lucide-react";
import { cn } from "@/lib/cn";
import { Tooltip } from "./overlay";

type Variant = "primary" | "secondary" | "ghost" | "outline" | "danger" | "soft";
type Size = "xs" | "sm" | "md" | "lg";

const variants: Record<Variant, string> = {
  primary:
    "bg-lime text-on-lime font-semibold hover:bg-lime-2 active:translate-y-px shadow-[0_0_0_1px_rgb(204_255_0/0.3),0_8px_24px_-10px_rgb(204_255_0/0.5)] disabled:bg-raised-2 disabled:text-ink-4 disabled:shadow-none",
  secondary: "bg-raised-2 text-ink hover:bg-hover border border-edge-2 active:translate-y-px disabled:text-ink-4",
  ghost: "text-ink-2 hover:text-ink hover:bg-white/[0.06] disabled:text-ink-4",
  outline: "border border-edge-2 text-ink-2 hover:text-ink hover:border-edge-3 hover:bg-white/[0.03] disabled:text-ink-4",
  danger: "bg-bad-soft text-bad border border-bad/30 hover:bg-bad/20 disabled:opacity-50",
  soft: "bg-lime-soft text-lime border border-lime-line/50 hover:bg-lime/15 disabled:opacity-50",
};

const sizes: Record<Size, string> = {
  xs: "h-7 px-2.5 text-xs gap-1 rounded-[8px]",
  sm: "h-8 px-3 text-[13px] gap-1.5 rounded-[10px]",
  md: "h-9 px-4 text-sm gap-2 rounded-[10px]",
  lg: "h-11 px-5 text-[16px] gap-2 rounded-[12px]",
};

export type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: Variant;
  size?: Size;
  loading?: boolean;
  icon?: ReactNode;
  iconRight?: ReactNode;
};

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = "secondary", size = "md", loading, icon, iconRight, className, children, disabled, ...rest },
  ref,
) {
  return (
    <button
      ref={ref}
      disabled={disabled || loading}
      className={cn(
        "inline-flex select-none items-center justify-center whitespace-nowrap transition-[background,color,border,transform,box-shadow] duration-150 ease-out",
        variants[variant],
        sizes[size],
        className,
      )}
      {...rest}
    >
      {loading ? <Loader2 className="size-4 animate-spin" /> : icon}
      {children}
      {iconRight}
    </button>
  );
});

type IconButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  label: string;
  size?: "xs" | "sm" | "md" | "lg";
  variant?: "ghost" | "secondary" | "outline" | "primary";
  active?: boolean;
  shortcut?: string;
  side?: "top" | "bottom" | "left" | "right";
};

const iconSizes = { xs: "size-7 rounded-[8px]", sm: "size-8 rounded-[8px]", md: "size-9 rounded-[10px]", lg: "size-11 rounded-[12px]" };

export const IconButton = forwardRef<HTMLButtonElement, IconButtonProps>(function IconButton(
  { label, size = "sm", variant = "ghost", active, shortcut, side = "top", className, children, ...rest },
  ref,
) {
  const btn = (
    <button
      ref={ref}
      aria-label={label}
      className={cn(
        "inline-flex shrink-0 items-center justify-center transition-colors duration-150",
        iconSizes[size],
        variant === "ghost" && "text-ink-3 hover:bg-white/[0.07] hover:text-ink",
        variant === "secondary" && "border border-edge-2 bg-raised-2 text-ink-2 hover:bg-hover hover:text-ink",
        variant === "outline" && "border border-edge-2 text-ink-3 hover:border-edge-3 hover:text-ink",
        variant === "primary" && "bg-lime text-on-lime hover:bg-lime-2",
        active && "bg-lime-soft text-lime hover:bg-lime/15 hover:text-lime",
        "disabled:pointer-events-none disabled:opacity-40",
        className,
      )}
      {...rest}
    >
      {children}
    </button>
  );
  return (
    <Tooltip content={label} shortcut={shortcut} side={side}>
      {btn}
    </Tooltip>
  );
});
