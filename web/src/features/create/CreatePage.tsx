import { type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router";
import { motion } from "motion/react";
import { ArrowRight, Clapperboard, FolderInput, Loader2, Play, RotateCcw } from "lucide-react";
import { useLive } from "@/stores/live";
import { get } from "@/lib/api";
import { greeting, fmtAgo } from "@/lib/format";
import { Badge, ProgressRing } from "@/components/ui/feedback";
import { Section } from "@/components/ui/page";
import { jobLabel, type Job } from "@/lib/types";
import { Composer } from "./Composer";

function Recent() {
  const nav = useNavigate();
  const progress = useLive((s) => s.progress);
  const q = useQuery({ queryKey: ["jobs", "recent"], queryFn: () => get<{ items: Job[] }>("/api/jobs?limit=4"), refetchInterval: 15_000 });
  const items = (q.data?.items ?? []).slice(0, 4);
  if (!items.length) return null;
  return (
    <Section
      title="最近生成"
      className="mt-12"
      action={
        <button onClick={() => nav("/tasks")} className="flex items-center gap-1 text-[12px] text-ink-3 transition-colors hover:text-ink">
          全部任务 <ArrowRight className="size-3.5" />
        </button>
      }
    >
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {items.map((j, i) => {
          const p = progress[j.id];
          const running = !j.terminal && j.state !== "queued";
          return (
            <motion.button
              key={j.id}
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: i * 0.04 }}
              onClick={() => (j.output_video_id ? nav(`/library/${j.output_video_id}`) : nav("/tasks"))}
              className="group overflow-hidden rounded-[12px] border border-edge bg-surface text-left transition-colors hover:border-edge-3"
            >
              <div className="relative aspect-video bg-sunken">
                {j.poster ? (
                  <img src={j.poster} alt="" className="size-full object-cover transition duration-300 group-hover:scale-[1.03]" loading="lazy" />
                ) : (
                  <div className="grid-dots flex size-full items-center justify-center">
                    {running ? <ProgressRing value={p?.pct ?? 0} size={36} stroke={3.5} indeterminate={!p} /> : j.state === "queued" ? <Loader2 className="size-5 text-ink-4" /> : null}
                  </div>
                )}
                {j.poster && (
                  <span className="absolute inset-0 flex items-center justify-center bg-black/30 opacity-0 transition group-hover:opacity-100">
                    <Play className="size-6 fill-white text-white" />
                  </span>
                )}
                {j.state !== "succeeded" && (
                  <span className="absolute left-2 top-2">
                    <Badge tone={j.state === "failed" || j.state === "lost" ? "bad" : running ? "lime" : "neutral"} className="border-transparent bg-black/70 backdrop-blur-sm">{running && p ? `${Math.round(p.pct * 100)}%` : jobLabel(j)}</Badge>
                  </span>
                )}
              </div>
              <div className="px-3 py-2.5">
                <div className="truncate text-[13px] leading-5 text-ink-2">{j.title || "未命名"}</div>
                <div className="text-[12px] leading-5 text-ink-4">{fmtAgo(j.finished_at ?? j.created_at)}</div>
              </div>
            </motion.button>
          );
        })}
      </div>
    </Section>
  );
}

function Shortcut({ icon, children, onClick }: { icon: ReactNode; children: ReactNode; onClick: () => void }) {
  return (
    <button onClick={onClick} className="flex h-8 items-center gap-1.5 rounded-full border border-edge px-3 text-[13px] text-ink-3 transition-colors hover:border-edge-3 hover:text-ink [&>svg]:size-3.5">
      {icon}
      {children}
    </button>
  );
}

export function CreatePage() {
  const nav = useNavigate();
  return (
    <div className="relative min-h-full">
      <div className="pointer-events-none absolute inset-x-0 top-0 h-[360px] bg-[radial-gradient(ellipse_at_50%_-10%,rgb(204_255_0/0.07),transparent_62%)]" />
      <div className="relative mx-auto w-full max-w-[920px] px-4 pb-16 pt-10 md:px-8 md:pt-[72px]">
        <motion.h1 initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.4, ease: [0.22, 1, 0.36, 1] }} className="text-center text-[28px] font-semibold leading-tight tracking-tight">
          {greeting()}，今天想拍点什么？
        </motion.h1>
        <motion.div initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.06, duration: 0.4, ease: [0.22, 1, 0.36, 1] }} className="mt-8">
          <Composer />
        </motion.div>
        <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
          <Shortcut icon={<FolderInput />} onClick={() => nav("/projects?import=1")}>导入剧本文件夹</Shortcut>
          <Shortcut icon={<Clapperboard />} onClick={() => nav("/library?status=pending")}>审还没看的片</Shortcut>
          <Shortcut icon={<RotateCcw />} onClick={() => nav("/tasks")}>重试失败任务</Shortcut>
        </div>
        <Recent />
      </div>
    </div>
  );
}
