import { type CSSProperties, type ReactNode } from "react";
import { cn } from "@/lib/cn";

/** Every page uses the same content column and the same gutters. */
export function Page({ children, className, wide }: { children: ReactNode; className?: string; wide?: boolean }) {
  return <div className={cn("mx-auto w-full px-4 pb-16 pt-6 md:px-8", wide ? "max-w-[1680px]" : "max-w-[1280px]", className)}>{children}</div>;
}

/** One header row on every page: title and a short note on the left, actions on the right, same height everywhere. */
export function PageHeader({ title, note, actions, className }: { title: ReactNode; note?: ReactNode; actions?: ReactNode; className?: string }) {
  return (
    <div className={cn("mb-5 flex min-h-9 flex-wrap items-center justify-between gap-x-4 gap-y-2", className)}>
      <div className="flex min-w-0 items-baseline gap-3">
        <h1 className="shrink-0 text-[20px] font-semibold leading-9 tracking-tight text-ink">{title}</h1>
        {note && <div className="min-w-0 truncate text-[13px] text-ink-3">{note}</div>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

/** Section inside a page: one heading size, one spacing. */
export function Section({ title, count, action, children, className }: { title: ReactNode; count?: ReactNode; action?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cn("mt-8", className)}>
      <div className="mb-3 flex h-6 items-center justify-between gap-3">
        <h2 className="flex items-baseline gap-2 text-[14px] font-semibold text-ink">
          {title}
          {count != null && <span className="num text-[12px] font-normal text-ink-4">{count}</span>}
        </h2>
        {action}
      </div>
      {children}
    </section>
  );
}

export type StatItem = { label: ReactNode; value: ReactNode; sub?: ReactNode; tone?: "lime" | "bad" | "warn"; lead?: ReactNode };

/** A row of figures in one card with hairline dividers, instead of several loose cards. */
export function StatBar({ items, className }: { items: StatItem[]; className?: string }) {
  return (
    <div
      className={cn("card grid grid-cols-2 overflow-hidden sm:[grid-template-columns:repeat(var(--n),minmax(0,1fr))]", className)}
      style={{ "--n": items.length } as CSSProperties}
    >
      {items.map((it, i) => (
        <div
          key={i}
          className="flex min-w-0 items-center gap-3 border-edge px-5 py-4 max-sm:[&:nth-child(even)]:border-l max-sm:[&:nth-child(n+3)]:border-t sm:border-l sm:first:border-l-0"
        >
          {it.lead}
          <div className="min-w-0">
            <div className="truncate text-[12px] leading-none text-ink-3">{it.label}</div>
            <div className={cn("num mt-2 truncate text-[20px] font-semibold leading-none", it.tone === "lime" ? "text-lime" : it.tone === "bad" ? "text-bad" : it.tone === "warn" ? "text-warn" : "text-ink")}>{it.value}</div>
            {/* the second line is always there (empty if needed) so labels and figures line up across cells */}
            <div className="num mt-2 truncate text-[12px] leading-none text-ink-4">{it.sub ?? " "}</div>
          </div>
        </div>
      ))}
    </div>
  );
}
