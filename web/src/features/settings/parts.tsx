import { useEffect, useState, type ReactNode } from "react";
import { Input } from "@/components/ui/controls";
import { cn } from "@/lib/cn";

export function Section({ id, title, desc, children, badge }: { id: string; title: string; desc?: ReactNode; children: ReactNode; badge?: ReactNode }) {
  return (
    <section id={`s-${id}`} className="card scroll-mt-6 px-6 py-5">
      <div className="mb-4">
        <h2 className="flex items-center gap-2 text-[16px] font-semibold leading-6">
          {title}
          {badge}
        </h2>
        {desc && <p className="mt-1 text-[13px] leading-relaxed text-ink-3">{desc}</p>}
      </div>
      <div className="flex flex-col">{children}</div>
    </section>
  );
}

/** Every setting is one row: name and note on the left, the control on the right. `stack` puts a wide control underneath. */
export function Row({ label, hint, children, stack, className }: { label: ReactNode; hint?: ReactNode; children: ReactNode; stack?: boolean; className?: string }) {
  return (
    <div className={cn("flex gap-x-8 gap-y-2.5 border-t border-edge py-3.5 last:pb-0", stack ? "flex-col" : "flex-wrap items-center justify-between", className)}>
      <div className={cn("min-w-0", !stack && "flex-1 basis-[260px]")}>
        <div className="text-[13px] leading-5 text-ink">{label}</div>
        {hint && <div className="mt-0.5 text-[12px] leading-[18px] text-ink-4">{hint}</div>}
      </div>
      <div className={cn(stack ? "w-full" : "flex shrink-0 flex-wrap items-center gap-2")}>{children}</div>
    </div>
  );
}

export function NumberField({ value, onChange, step = 1, min, max, suffix, className, disabled }: { value: number; onChange: (v: number) => void; step?: number; min?: number; max?: number; suffix?: string; className?: string; disabled?: boolean }) {
  const [text, setText] = useState(String(value));
  useEffect(() => setText(String(value)), [value]);
  return (
    <Input
      className={cn("w-[112px]", className)}
      value={text}
      inputMode="decimal"
      disabled={disabled}
      onChange={(e) => setText(e.target.value)}
      onBlur={() => {
        let v = Number(text);
        if (!isFinite(v)) v = value;
        if (min != null) v = Math.max(min, v);
        if (max != null) v = Math.min(max, v);
        v = Math.round(v / step) * step;
        v = Math.round(v * 1000) / 1000;
        setText(String(v));
        if (v !== value) onChange(v);
      }}
      suffix={suffix ? <span className="text-[12px] text-ink-4">{suffix}</span> : undefined}
    />
  );
}
