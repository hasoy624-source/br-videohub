import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router";
import { AlertTriangle, CheckCircle2, CircleSlash, Clock3, Play, RotateCcw, Trash2, XCircle } from "lucide-react";
import { toast } from "sonner";
import { get, post, del } from "@/lib/api";
import { Badge, EmptyState, Skeleton } from "@/components/ui/feedback";
import { Button, IconButton } from "@/components/ui/button";
import { fmtClock, fmtGB, fmtTime } from "@/lib/format";
import { MODE_LABEL, STATE_LABEL, type Job, type Mode } from "@/lib/types";
import { cn } from "@/lib/cn";

const ICON = {
  succeeded: <CheckCircle2 className="size-4 text-ok" />,
  failed: <XCircle className="size-4 text-bad" />,
  lost: <AlertTriangle className="size-4 text-warn" />,
  cancelled: <CircleSlash className="size-4 text-ink-4" />,
} as Record<string, React.ReactElement>;

export function HistoryList() {
  const qc = useQueryClient();
  const nav = useNavigate();
  const q = useQuery({ queryKey: ["jobs", "history"], queryFn: () => get<{ items: Job[] }>("/api/jobs?state=history&limit=60") });
  const items = q.data?.items ?? [];
  const act = async (fn: () => Promise<unknown>, ok: string) => {
    try {
      await fn();
      toast.success(ok);
      qc.invalidateQueries({ queryKey: ["jobs"] });
    } catch (e) {
      toast.error((e as Error).message);
    }
  };
  if (q.isLoading) return <Skeleton className="h-40 rounded-[16px]" />;
  if (!items.length)
    return <EmptyState icon={<Clock3 />} title="还没有历史任务" description="跑完、失败或取消的任务会出现在这里。" className="py-10" />;
  return (
    <div className="flex flex-col gap-2">
      {items.map((j) => {
        const dur = j.started_at && j.finished_at ? (j.finished_at - j.started_at) / 1000 : null;
        return (
          <div key={j.id} className="group flex items-center gap-3 rounded-[12px] border border-edge bg-surface px-3 py-2.5">
            <div className="relative size-12 shrink-0 overflow-hidden rounded-[10px] border border-edge bg-sunken">
              {j.poster ? (
                <button onClick={() => nav(`/library/${j.output_video_id}`)} className="group/p size-full">
                  <img src={j.poster} alt="" className="size-full object-cover transition group-hover/p:scale-105" loading="lazy" />
                  <span className="absolute inset-0 flex items-center justify-center bg-black/40 opacity-0 transition group-hover/p:opacity-100">
                    <Play className="size-4 fill-white text-white" />
                  </span>
                </button>
              ) : (
                <div className="flex size-full items-center justify-center">{ICON[j.state]}</div>
              )}
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2">
                {j.poster && ICON[j.state]}
                <span className="truncate text-[14px] font-medium">{j.title || "未命名"}</span>
                <Badge tone={j.state === "succeeded" ? "ok" : j.state === "failed" ? "bad" : j.state === "lost" ? "warn" : "neutral"}>{STATE_LABEL[j.state] ?? j.state}</Badge>
              </div>
              {j.error && j.state !== "succeeded" ? (
                <div className={cn("mt-0.5 text-[12px]", j.state === "failed" ? "text-bad/90" : "text-ink-3")}>
                  {j.error.title}
                  {j.error.hint ? <span className="text-ink-3"> · {j.error.hint}</span> : j.error.message ? <span className="text-ink-4"> · {j.error.message.slice(0, 120)}</span> : null}
                </div>
              ) : (
                <div className="mt-0.5 flex flex-wrap gap-x-2 text-[12px] text-ink-4">
                  <span>{MODE_LABEL[j.mode as Mode]}</span>
                  {dur != null && <span>· 用时 {fmtClock(dur)}</span>}
                  {j.step_times?.length ? <span>· 每步约 {(j.step_times.slice(1).sort((a, b) => a - b)[Math.floor((j.step_times.length - 1) / 2)] ?? j.step_times[0]).toFixed(1)} 秒</span> : null}
                  {j.resources?.peak_vram ? <span>· 峰值显存 {fmtGB(j.resources.peak_vram)} GB</span> : null}
                  {j.resources?.energy_wh ? <span>· 耗电 {j.resources.energy_wh.toFixed(1)} Wh</span> : null}
                </div>
              )}
            </div>
            <div className="num hidden text-[12px] text-ink-4 sm:block">{fmtTime(j.finished_at)}</div>
            <div className="flex items-center gap-0.5 opacity-60 group-hover:opacity-100">
              {j.state !== "succeeded" && (
                <Button size="xs" variant="soft" icon={<RotateCcw className="size-3.5" />} onClick={() => act(() => post(`/api/jobs/${j.id}/retry`, { seed: "same" }), "已重新排队")}>
                  重新排队
                </Button>
              )}
              {j.state === "succeeded" && (
                <IconButton label="同参数换种子再来" onClick={() => act(() => post(`/api/jobs/${j.id}/retry`, { seed: "new" }), "已加入队列")}>
                  <RotateCcw className="size-4" />
                </IconButton>
              )}
              <IconButton label="删除记录（不删视频）" onClick={() => act(() => del(`/api/jobs/${j.id}`), "记录已删除")}>
                <Trash2 className="size-4" />
              </IconButton>
            </div>
          </div>
        );
      })}
    </div>
  );
}
