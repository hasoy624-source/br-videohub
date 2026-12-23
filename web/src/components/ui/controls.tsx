import { forwardRef, useId, type InputHTMLAttributes, type ReactNode, type TextareaHTMLAttributes } from "react";
import { Switch as SW, Slider as SL, Select as SE, Checkbox as CB } from "radix-ui";
import { motion } from "motion/react";
import { Check, ChevronDown } from "lucide-react";
import { cn } from "@/lib/cn";

/* ---------------------------------------------------------------------------- Segmented */
export type SegOption<V extends string> = { value: V; label: ReactNode; icon?: ReactNode; badge?: ReactNode; disabled?: boolean; title?: string };

export function Segmented<V extends string>({
  value,
  onChange,
  options,
  size = "md",
  className,
  layoutId,
  full,
}: {
  value: V;
  onChange: (v: V) => void;
  options: SegOption<V>[];
  size?: "sm" | "md" | "lg";
  className?: string;
  layoutId?: string;
  full?: boolean;
}) {
  const auto = useId();
  const lid = layoutId ?? `seg-${auto}`;
  // total height (cell + 3px padding + 1px border, twice) matches buttons and inputs: sm 32, md 36, lg 40
  const h = size === "sm" ? "h-6 text-[12px] px-2.5" : size === "lg" ? "h-8 text-[14px] px-3.5" : "h-7 text-[13px] px-3";
  return (
    <div
      role="radiogroup"
      className={cn("relative inline-flex items-center gap-0.5 rounded-[10px] border border-edge bg-sunken p-[3px]", full && "flex w-full", className)}
    >
      {options.map((o) => {
        const active = o.value === value;
        return (
          <button
            key={o.value}
            role="radio"
            aria-checked={active}
            aria-label={typeof o.label === "string" ? o.label : undefined}
            disabled={o.disabled}
            title={o.title}
            onClick={() => onChange(o.value)}
            className={cn(
              "relative inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-[7px] transition-colors duration-150",
              h,
              full && "flex-1",
              active ? "text-ink" : "text-ink-3 hover:text-ink-2",
              o.disabled && "opacity-40",
            )}
          >
            {active && (
              <motion.span
                layoutId={lid}
                className="absolute inset-0 rounded-[7px] border border-edge-2 bg-raised-2 shadow-[0_1px_0_rgb(255_255_255/0.05)_inset]"
                transition={{ type: "spring", stiffness: 500, damping: 38 }}
              />
            )}
            <span className="relative z-10 inline-flex items-center gap-1.5">
              {o.icon}
              {o.label}
              {o.badge}
            </span>
          </button>
        );
      })}
    </div>
  );
}

/* ---------------------------------------------------------------------------- Switch */
export function Switch({ checked, onChange, disabled, size = "md", label }: { checked: boolean; onChange: (v: boolean) => void; disabled?: boolean; size?: "sm" | "md"; label?: string }) {
  const s = size === "sm" ? { root: "h-[18px] w-8", thumb: "size-3.5 data-[state=checked]:translate-x-[15px]" } : { root: "h-[22px] w-10", thumb: "size-[18px] data-[state=checked]:translate-x-[19px]" };
  return (
    <SW.Root
      checked={checked}
      onCheckedChange={onChange}
      disabled={disabled}
      aria-label={label}
      className={cn(
        "relative inline-flex shrink-0 items-center rounded-full border border-edge-2 bg-raised-2 p-px transition-colors data-[state=checked]:border-lime/60 data-[state=checked]:bg-lime disabled:opacity-40",
        s.root,
      )}
    >
      <SW.Thumb className={cn("block translate-x-0 rounded-full bg-ink-2 shadow transition-transform duration-200 ease-out data-[state=checked]:bg-on-lime", s.thumb)} />
    </SW.Root>
  );
}

/* ---------------------------------------------------------------------------- Slider */
export function Slider({ value, onChange, min = 0, max = 100, step = 1, className, label }: { value: number; onChange: (v: number) => void; min?: number; max?: number; step?: number; className?: string; label?: string }) {
  return (
    <SL.Root
      value={[value]}
      onValueChange={(v) => onChange(v[0])}
      min={min}
      max={max}
      step={step}
      aria-label={label}
      className={cn("relative flex h-5 w-full touch-none select-none items-center", className)}
    >
      <SL.Track className="relative h-1 grow overflow-hidden rounded-full bg-white/10">
        <SL.Range className="absolute h-full rounded-full bg-lime" />
      </SL.Track>
      <SL.Thumb className="block size-3.5 rounded-full border-2 border-lime bg-base shadow transition-transform hover:scale-110 focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-lime/20" />
    </SL.Root>
  );
}

/* ---------------------------------------------------------------------------- Inputs */
export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement> & { icon?: ReactNode; suffix?: ReactNode }>(function Input(
  { className, icon, suffix, ...rest },
  ref,
) {
  return (
    <label className={cn("field flex h-9 items-center gap-2 px-3", className)}>
      {icon && <span className="text-ink-4 [&>svg]:size-4">{icon}</span>}
      <input ref={ref} className="min-w-0 flex-1 bg-transparent text-[13px] text-ink outline-none placeholder:text-ink-4" {...rest} />
      {suffix}
    </label>
  );
});

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaHTMLAttributes<HTMLTextAreaElement>>(function Textarea({ className, ...rest }, ref) {
  return (
    <textarea
      ref={ref}
      className={cn("field w-full resize-none px-3 py-2 text-[13px] leading-relaxed text-ink outline-none placeholder:text-ink-4", className)}
      {...rest}
    />
  );
});

/* ---------------------------------------------------------------------------- Select */
export type SelectOption = { value: string; label: ReactNode; hint?: ReactNode; disabled?: boolean };

export function Select({ value, onChange, options, placeholder, className, size = "md" }: { value: string; onChange: (v: string) => void; options: SelectOption[]; placeholder?: string; className?: string; size?: "sm" | "md" }) {
  return (
    <SE.Root value={value} onValueChange={onChange}>
      <SE.Trigger
        className={cn(
          "field inline-flex items-center justify-between gap-2 px-3 text-[13px] text-ink outline-none data-[placeholder]:text-ink-4",
          size === "sm" ? "h-8" : "h-9",
          className,
        )}
      >
        <SE.Value placeholder={placeholder} />
        <SE.Icon>
          <ChevronDown className="size-4 text-ink-4" />
        </SE.Icon>
      </SE.Trigger>
      <SE.Portal>
        <SE.Content position="popper" sideOffset={6} className="z-[80] max-h-[320px] min-w-[var(--radix-select-trigger-width)] overflow-hidden rounded-[12px] border border-edge-2 bg-raised p-1.5 shadow-[var(--shadow-pop)] animate-[pop-in_.12s_var(--ease-out)]">
          <SE.Viewport>
            {options.map((o) => (
              <SE.Item
                key={o.value}
                value={o.value}
                disabled={o.disabled}
                className="relative flex cursor-pointer select-none items-center gap-2 rounded-[8px] py-[7px] pl-8 pr-3 text-[13px] text-ink-2 outline-none data-[disabled]:opacity-40 data-[highlighted]:bg-white/[0.07] data-[highlighted]:text-ink"
              >
                <SE.ItemIndicator className="absolute left-2.5">
                  <Check className="size-3.5 text-lime" />
                </SE.ItemIndicator>
                <SE.ItemText>{o.label}</SE.ItemText>
                {o.hint && <span className="ml-auto pl-3 text-[11px] text-ink-4">{o.hint}</span>}
              </SE.Item>
            ))}
          </SE.Viewport>
        </SE.Content>
      </SE.Portal>
    </SE.Root>
  );
}

/* ---------------------------------------------------------------------------- Checkbox */
export function Checkbox({ checked, onChange, label, className }: { checked: boolean; onChange: (v: boolean) => void; label?: ReactNode; className?: string }) {
  return (
    <label className={cn("inline-flex cursor-pointer select-none items-center gap-2 text-[13px] text-ink-2", className)}>
      <CB.Root
        checked={checked}
        onCheckedChange={(v) => onChange(v === true)}
        className="flex size-[18px] items-center justify-center rounded-[6px] border border-edge-3 bg-sunken transition-colors data-[state=checked]:border-lime data-[state=checked]:bg-lime"
      >
        <CB.Indicator>
          <Check className="size-3.5 text-on-lime" strokeWidth={3} />
        </CB.Indicator>
      </CB.Root>
      {label}
    </label>
  );
}

/* ---------------------------------------------------------------------------- Field */
export function Field({ label, hint, children, className, inline }: { label: ReactNode; hint?: ReactNode; children: ReactNode; className?: string; inline?: boolean }) {
  return (
    <div className={cn(inline ? "flex items-center justify-between gap-4" : "flex flex-col gap-1.5", className)}>
      <div className="min-w-0">
        <div className="text-[13px] font-medium text-ink-2">{label}</div>
        {hint && <div className="mt-0.5 text-xs leading-relaxed text-ink-4">{hint}</div>}
      </div>
      {children}
    </div>
  );
}
