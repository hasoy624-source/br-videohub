import { type ReactNode } from "react";
import { motion } from "motion/react";
import { Loader2 } from "lucide-react";
import { cn } from "@/lib/cn";

export type Tone = "neutral" | "lime" | "ok" | "warn" | "bad" | "info" | "violet";

const tones: Record<Tone, string> = {
  neutral: "bg-white/[0.06] text-ink-2 border-edge-2",
  lime: "bg-lime-soft text-lime border-lime-line/50",
  ok: "bg-ok-soft text-ok border-ok/25",
  warn: "bg-warn-soft text-warn border-warn/25",
  bad: "bg-bad-soft text-bad border-bad/25",
  info: "bg-info-soft text-info border-info/25",
  violet: "bg-violet/10 text-violet border-violet/25",
};

export function Badge({ tone = "neutral", children, className, icon, dot }: { tone?: Tone; children?: ReactNode; className?: string; icon?: ReactNode; dot?: boolean }) {
  return (
    <span className={cn("inline-flex h-[22px] shrink-0 items-center gap-1 whitespace-nowrap rounded-[6px] border px-1.5 text-[12px] font-medium leading-none", tones[tone], className)}>
      {dot && <span className="size-1.5 rounded-full bg-current" />}
      {icon && <span className="[&>svg]:size-3">{icon}</span>}
      {children}
    </span>
  );
}

export function StatusDot({ tone = "neutral", pulse, className }: { tone?: Tone; pulse?: boolean; className?: string }) {
  const color = { neutral: "bg-ink-4", lime: "bg-lime", ok: "bg-ok", warn: "bg-warn", bad: "bg-bad", info: "bg-info", violet: "bg-violet" }[tone];
  return (
    <span className={cn("relative inline-flex size-2 shrink-0", className)}>
      {pulse && <span className={cn("absolute inset-0 rounded-full opacity-60 animate-ping", color)} />}
      <span className={cn("relative inline-flex size-2 rounded-full", color)} />
    </span>
  );
}

export function Kbd({ children }: { children: ReactNode }) {
  return <kbd className="kbd">{children}</kbd>;
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn("skeleton", className)} />;
}

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={cn("size-4 animate-spin text-ink-3", className)} />;
}

export function EmptyState({
  icon,
  title,
  description,
  action,
  className,
}: {
  icon?: ReactNode;
  title: ReactNode;
  description?: ReactNode;
  action?: ReactNode;
  className?: string;
}) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.32, ease: [0.22, 1, 0.36, 1] }}
      className={cn("flex flex-col items-center justify-center px-6 py-16 text-center", className)}
    >
      {icon && (
        <div className="relative mb-5 flex size-16 items-center justify-center rounded-[20px] border border-edge-2 bg-raised text-ink-3 shadow-[var(--shadow-card)] [&>svg]:size-7">
          <div className="absolute inset-0 rounded-[20px] bg-[radial-gradient(circle_at_30%_20%,rgb(204_255_0/0.12),transparent_60%)]" />
          {icon}
        </div>
      )}
      <div className="text-[16px] font-semibold text-ink">{title}</div>
      {description && <div className="mt-1.5 max-w-md text-[13px] leading-relaxed text-ink-3">{description}</div>}
      {action && <div className="mt-5 flex flex-wrap items-center justify-center gap-2">{action}</div>}
    </motion.div>
  );
}

export function ProgressBar({
  value,
  tone = "lime",
  running,
  className,
  height = 6,
  segments,
}: {
  value: number;
  tone?: "lime" | "ok" | "warn" | "bad" | "info";
  running?: boolean;
  className?: string;
  height?: number;
  segments?: { from: number; to: number; tone?: string }[];
}) {
  const v = Math.max(0, Math.min(1, value || 0));
  const color = { lime: "bg-lime", ok: "bg-ok", warn: "bg-warn", bad: "bg-bad", info: "bg-info" }[tone];
  return (
    <div className={cn("relative w-full overflow-hidden rounded-full bg-white/[0.07]", className)} style={{ height }}>
      {segments?.map((s, i) => (
        <div key={i} className={cn("absolute inset-y-0", s.tone ?? "bg-white/10")} style={{ left: `${s.from * 100}%`, width: `${(s.to - s.from) * 100}%` }} />
      ))}
      <motion.div
        className={cn("absolute inset-y-0 left-0 rounded-full", color)}
        initial={false}
        animate={{ width: `${v * 100}%` }}
        transition={{ type: "spring", stiffness: 90, damping: 22 }}
      >
        {running && <div className="shimmer-bar absolute inset-0 rounded-full opacity-50" />}
      </motion.div>
    </div>
  );
}

export function ProgressRing({
  value,
  size = 28,
  stroke = 3,
  tone = "lime",
  children,
  className,
  indeterminate,
}: {
  value: number;
  size?: number;
  stroke?: number;
  tone?: "lime" | "ok" | "warn" | "bad" | "info";
  children?: ReactNode;
  className?: string;
  indeterminate?: boolean;
}) {
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  const v = Math.max(0, Math.min(1, value || 0));
  const color = { lime: "#ccff00", ok: "#3ddc97", warn: "#ffb547", bad: "#ff5a5f", info: "#5ab8ff" }[tone];
  return (
    <div className={cn("relative inline-flex shrink-0 items-center justify-center", className)} style={{ width: size, height: size }}>
      <svg width={size} height={size} className={cn("-rotate-90", indeterminate && "animate-spin")}>
        <circle cx={size / 2} cy={size / 2} r={r} stroke="rgb(255 255 255 / 0.1)" strokeWidth={stroke} fill="none" />
        <motion.circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          stroke={color}
          strokeWidth={stroke}
          fill="none"
          strokeLinecap="round"
          strokeDasharray={c}
          initial={false}
          animate={{ strokeDashoffset: c * (1 - (indeterminate ? 0.25 : v)) }}
          transition={{ type: "spring", stiffness: 80, damping: 20 }}
        />
      </svg>
      {children && <div className="absolute inset-0 flex items-center justify-center">{children}</div>}
    </div>
  );
}

export function Stat({ label, value, sub, className, tone }: { label: ReactNode; value: ReactNode; sub?: ReactNode; className?: string; tone?: Tone }) {
  const color = tone ? { neutral: "text-ink", lime: "text-lime", ok: "text-ok", warn: "text-warn", bad: "text-bad", info: "text-info", violet: "text-violet" }[tone] : "text-ink";
  return (
    <div className={cn("min-w-0", className)}>
      <div className="text-[12px] text-ink-3">{label}</div>
      <div className={cn("num mt-0.5 truncate text-[20px] font-semibold leading-tight", color)}>{value}</div>
      {sub && <div className="num mt-0.5 truncate text-[12px] text-ink-4">{sub}</div>}
    </div>
  );
}

export function SectionTitle({ children, action, className }: { children: ReactNode; action?: ReactNode; className?: string }) {
  return (
    <div className={cn("mb-3 flex items-center justify-between gap-3", className)}>
      <h2 className="text-[16px] font-semibold text-ink">{children}</h2>
      {action}
    </div>
  );
}
