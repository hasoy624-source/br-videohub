import { motion } from "motion/react";
import { cn } from "@/lib/cn";

/** Per-step durations as bars; unusually slow steps turn orange/red. */
export function StepBars({ times, total, height = 56, className }: { times: number[]; total: number; height?: number; className?: string }) {
  const body = times.slice(1);
  const sorted = [...body].sort((a, b) => a - b);
  const med = sorted.length ? sorted[Math.floor(sorted.length / 2)] : times[0] ?? 1;
  const max = Math.max(...times, med * 1.6, 0.001);
  const slots = Math.max(total, times.length);
  return (
    <div className={cn("flex items-end gap-[3px]", className)} style={{ height }}>
      {Array.from({ length: slots }).map((_, i) => {
        const t = times[i];
        const has = t != null;
        const slow = has && i > 0 && t > med * 1.6;
        const veryslow = has && i > 0 && t > med * 3;
        return (
          <div key={i} className="relative flex h-full flex-1 items-end" title={has ? `第 ${i + 1} 步：${t.toFixed(1)} 秒${i === 0 ? "（含加载）" : ""}` : `第 ${i + 1} 步`}>
            {has ? (
              <motion.div
                initial={{ height: 0 }}
                animate={{ height: `${Math.max(6, (Math.min(t, max) / max) * 100)}%` }}
                transition={{ type: "spring", stiffness: 160, damping: 22 }}
                className={cn("w-full rounded-[3px]", veryslow ? "bg-bad" : slow ? "bg-warn" : i === 0 ? "bg-info/70" : "bg-lime/80")}
              />
            ) : (
              <div className="h-[6%] w-full rounded-[3px] bg-white/[0.07]" />
            )}
          </div>
        );
      })}
    </div>
  );
}
