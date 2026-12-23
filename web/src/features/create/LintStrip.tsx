import { useEffect, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { AlertTriangle, CheckCircle2, ChevronDown, XCircle } from "lucide-react";
import { post } from "@/lib/api";
import { cn } from "@/lib/cn";

export type LintResult = {
  format: "ref2va" | "free";
  errors: { text: string; detail: string }[];
  warnings: { text: string; detail: string }[];
  blocks: { code: string; text: string }[];
  info: { cut_times?: number[]; shots?: number; detailed_words?: number; dialogue_lines?: string[]; pictures?: number[] };
  timeline: { seconds: number; frames: number; shots: { n: number; start: number; end: number }[]; dialogue: string[] } | null;
};

export function useLint(prompt: string, seconds: number, nImages: number, nAudio: number) {
  const [res, setRes] = useState<LintResult | null>(null);
  useEffect(() => {
    if (!prompt.trim()) {
      setRes(null);
      return;
    }
    const t = setTimeout(async () => {
      try {
        setRes(await post<LintResult>("/api/lint", { prompt, seconds, n_images: nImages, n_audio: nAudio }));
      } catch {
        /* ignore */
      }
    }, 500);
    return () => clearTimeout(t);
  }, [prompt, seconds, nImages, nAudio]);
  return res;
}

/** Does this result have anything worth a row in the composer? A free-form prompt with nothing blocking: no. */
export function lintVisible(lint: LintResult | null): boolean {
  return !!lint && (lint.format === "ref2va" || lint.blocks.length > 0);
}

/** One compact row for six-section prompts: verdict, counts, and the shot timeline. */
export function LintStrip({ lint }: { lint: LintResult | null }) {
  const [open, setOpen] = useState(false);
  if (!lint || !lintVisible(lint)) return null;
  const n = lint.errors.length + lint.warnings.length;
  const tl = lint.timeline;
  const counts = [tl?.shots.length ? `${tl.shots.length} 个镜头` : "", tl?.dialogue?.length ? `${tl.dialogue.length} 句台词` : "", lint.info.detailed_words ? `${lint.info.detailed_words} 词` : ""].filter(Boolean).join(" · ");
  return (
    <div className="flex flex-col gap-2">
      {lint.blocks.map((b) => (
        <div key={b.code} className="flex items-start gap-2 rounded-[8px] bg-bad-soft px-2.5 py-1.5 text-[12px] leading-relaxed text-bad">
          <XCircle className="mt-[3px] size-3.5 shrink-0" />
          {b.text}
        </div>
      ))}
      {lint.format === "ref2va" && (
        <div className="flex min-h-6 flex-wrap items-center gap-x-3 gap-y-1.5">
          <button
            type="button"
            onClick={() => setOpen((o) => !o)}
            disabled={!n}
            className={cn("inline-flex h-6 shrink-0 items-center gap-1 text-[12px] disabled:cursor-default", lint.errors.length ? "text-bad" : lint.warnings.length ? "text-warn" : "text-ok")}
          >
            {n ? <AlertTriangle className="size-3.5" /> : <CheckCircle2 className="size-3.5" />}
            {lint.errors.length ? `${lint.errors.length} 个格式问题` : lint.warnings.length ? `${lint.warnings.length} 条提醒` : "格式检查通过"}
            {n ? <ChevronDown className={cn("size-3 transition-transform", open && "rotate-180")} /> : null}
          </button>
          {counts && <span className="num shrink-0 text-[12px] text-ink-4">{counts}</span>}
          {tl && tl.shots.length > 0 && (
            <div className="flex h-[18px] min-w-0 flex-1 basis-full gap-px overflow-hidden rounded-[6px] @2xl:basis-0" aria-label="镜头时间线">
              {tl.shots.map((s, i) => (
                <div
                  key={s.n}
                  className={cn("num flex items-center justify-center overflow-hidden whitespace-nowrap text-[11px] leading-none text-ink-3", i % 2 ? "bg-white/[0.05]" : "bg-white/[0.09]")}
                  style={{ width: `${((s.end - s.start) / tl.seconds) * 100}%` }}
                  title={`镜头 ${s.n}：${s.start.toFixed(2)}–${s.end.toFixed(2)} 秒（共 ${(s.end - s.start).toFixed(2)} 秒）`}
                >
                  {s.end - s.start > tl.seconds * 0.18 ? `镜${s.n} · ${(s.end - s.start).toFixed(1)}s` : s.end - s.start > tl.seconds * 0.05 ? s.n : ""}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
      <AnimatePresence>
        {open && n > 0 && (
          <motion.ul initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} className="overflow-hidden">
            <div className="flex max-h-44 flex-col gap-1 overflow-y-auto rounded-[8px] bg-sunken p-2.5">
              {lint.errors.map((e, i) => (
                <li key={"e" + i} className="flex gap-2 text-[12px] leading-relaxed text-bad" title={e.detail}>
                  <XCircle className="mt-[3px] size-3.5 shrink-0" />
                  {e.text}
                </li>
              ))}
              {lint.warnings.map((w, i) => (
                <li key={"w" + i} className="flex gap-2 text-[12px] leading-relaxed text-warn" title={w.detail}>
                  <AlertTriangle className="mt-[3px] size-3.5 shrink-0" />
                  {w.text}
                </li>
              ))}
            </div>
          </motion.ul>
        )}
      </AnimatePresence>
    </div>
  );
}
