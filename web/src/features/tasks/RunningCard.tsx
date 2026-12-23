import { useEffect, useState } from "react";
import { motion } from "motion/react";
import { AlertTriangle, Check, CircleSlash, Cloud, Loader2, Monitor, Square } from "lucide-react";
import { toast } from "sonner";
import { useLive, type JobProgress, type Machine, type QueueItem } from "@/stores/live";
import { useSys } from "@/stores/sys";
import { post } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Badge, ProgressBar } from "@/components/ui/feedback";
import { confirm } from "@/components/ui/confirm";
import { StepBars } from "@/components/charts/StepBars";
import { fmtClock, fmtDur, fmtGB, fmtPct, fmtTime } from "@/lib/format";
import { cn } from "@/lib/cn";
import { ATT_LABEL, MODE_LABEL, VIDEO_STAGES, jobLabel, type Mode } from "@/lib/types";

export function PhaseTimeline({ p }: { p: Pick<JobProgress, "phases" | "phase_text"> }) {
  return (
    <div className="flex items-center gap-1 overflow-x-auto pb-1">
      {p.phases.map((ph, i) => {
        const active = ph.state === "active";
        const done = ph.state === "done" || ph.state === "skipped";
        return (
          <div key={ph.key} className="flex shrink-0 items-center gap-1">
            <div
              className={cn(
                "flex h-7 items-center gap-1.5 rounded-full border px-2.5 text-[12px] transition-colors",
                active ? "border-lime-line/60 bg-lime-soft text-lime" : done ? "border-edge-2 bg-raised-2 text-ink-2" : "border-edge text-ink-4",
              )}
            >
              {done ? (
                ph.state === "skipped" ? <CircleSlash className="size-3" /> : <Check className="size-3 text-ok" />
              ) : active ? (
                <span className="size-1.5 animate-[breathe_1.8s_ease-in-out_infinite] rounded-full bg-lime" />
              ) : (
                <span className="size-1.5 rounded-full bg-ink-4/60" />
              )}
              <span>{ph.key === "sample" && active ? p.phase_text : ph.label.replace(/（.*）/, "")}</span>
              {ph.seconds ? <span className="num text-[11px] opacity-70">{fmtClock(ph.seconds)}</span> : null}
            </div>
            {i < p.phases.length - 1 && <div className={cn("h-px w-3", done ? "bg-edge-3" : "bg-edge")} />}
          </div>
        );
      })}
    </div>
  );
}

function Preview({ jobId, rev, fallback, api }: { api?: boolean; jobId: string; rev: number; fallback?: string | null }) {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    if (!rev) return;
    const url = `/api/jobs/${jobId}/preview.jpg?rev=${rev}`;
    const img = new Image();
    img.onload = () => setSrc(url);
    img.src = url;
  }, [jobId, rev]);
  const show = src ?? fallback;
  return (
    <div className="relative aspect-video w-full overflow-hidden rounded-[12px] border border-edge bg-sunken">
      {show ? (
        <img src={show} alt="" className={cn("absolute inset-0 size-full object-cover", src ? "[image-rendering:auto] blur-[0.5px]" : "opacity-60")} />
      ) : (
        <div className="grid-dots absolute inset-0" />
      )}
      <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/70 to-transparent px-3 pb-2 pt-6 text-[11px] text-ink-2">
        {src ? "采样预览（首帧低清色块）" : fallback ? "参考图" : api ? "等待成片" : "等待预览"}
      </div>
    </div>
  );
}

/** `machine` is passed when there is more than one: the card then says where it runs, and shows that machine's GPU. */
export function RunningCard({ item, machine }: { item: QueueItem; machine?: Machine }) {
  const p = useLive((s) => s.progress[item.id]);
  const sysLocal = useSys((s) => s.latest);
  const cloud = !!machine && machine.kind !== "local";
  const sys = cloud ? null : sysLocal;
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  const cancel = async () => {
    const ok = await confirm({
      title: "取消这个任务？",
      description: "取消会在当前这一步结束时生效，已经跑过的进度会丢掉。",
      confirmText: "取消任务",
      danger: true,
    });
    if (!ok) return;
    try {
      await post(`/api/jobs/${item.id}/cancel`, {});
      toast("已请求取消，当前步结束后停止");
    } catch (e) {
      toast.error((e as Error).message);
    }
  };
  const pct = p?.pct ?? 0;
  const api = item.backend === "video-api" || machine?.kind === "api";
  const stage = VIDEO_STAGES.findIndex(s => s.key === item.state);
  const elapsed = Math.max(0, (now - item.created_at) / 1000);
  const warn = p?.warnings?.find((w) => w.level === "bad") ?? p?.warnings?.find((w) => w.level === "warn");
  const cg = cloud ? machine!.gpu : null;
  const g = cloud
    ? cg && { vram_used: cg.vram_used, vram_total: cg.vram_total, util: cg.util ?? 0, temp: cg.temp ?? 0, power: cg.power }
    : sys?.gpu;
  const eta = p ? (p.eta_lo != null && p.eta_hi != null && p.eta_hi - p.eta_lo > 30 ? `${fmtClock(p.eta_lo)}–${fmtClock(p.eta_hi)}` : fmtClock(p.eta_s)) : "";
  return (
    <motion.section layout initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="card relative overflow-hidden p-5">
      <div className="pointer-events-none absolute -right-24 -top-24 size-64 rounded-full bg-lime/10 blur-[80px]" />
      {/* top: preview | title, phases, percentage and time left */}
      <div className="relative flex gap-5">
        <div className="hidden w-[240px] shrink-0 sm:block">
          <Preview jobId={item.id} rev={p?.preview_rev ?? 0} fallback={item.thumb} api={api} />
        </div>
        <div className="flex min-w-0 flex-1 flex-col">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-1.5">
                <Badge tone="lime" dot>{jobLabel(item)}</Badge>
                {machine && (
                  <Badge tone={cloud ? "info" : "neutral"} icon={cloud ? <Cloud /> : <Monitor />}>
                    {machine.name}
                  </Badge>
                )}
                <Badge>{MODE_LABEL[item.mode as Mode] ?? item.mode}</Badge>
                {item.seconds ? <Badge>{item.seconds} 秒</Badge> : null}
                {!api && item.attention ? <Badge>{ATT_LABEL[item.attention] ?? item.attention}</Badge> : null}
                {!api && item.turbo ? <Badge tone="warn">Turbo 未评估</Badge> : null}
              </div>
              <h3 className="mt-2 truncate text-[16px] font-semibold leading-6">{item.title || "未命名"}</h3>
            </div>
            {api ? <span className="shrink-0 text-[12px] text-ink-4">{machine?.demo ? "演示 · 不扣费" : "提交后不可取消"}</span> : <Button variant="danger" size="sm" icon={<Square className="size-3.5" />} onClick={cancel} disabled={item.state === "cancelling"}>
              {item.state === "cancelling" ? "取消中…" : "取消"}
            </Button>}
          </div>
          {api ? (
            <>
              <div className="mt-3">
                <PhaseTimeline p={{phase_text: jobLabel(item), phases: VIDEO_STAGES.map((ph,i)=>({
                  ...ph, state: i === stage ? "active" : i < stage ? "done" : "pending"
                }))}} />
              </div>
              <div className="mt-auto flex flex-wrap items-center justify-between gap-2 pt-3 text-[13px] text-ink-3">
                <span className="flex items-center gap-2"><Loader2 className="size-4 animate-spin text-lime" />{jobLabel(item)}</span>
                <span className="num">加入队列后 {fmtClock(elapsed)}</span>
              </div>
            </>
          ) : p ? (
            <>
              <div className="mt-3">
                <PhaseTimeline p={p} />
              </div>
              <div className="mt-auto flex items-end justify-between gap-4 pt-3">
                <div className="num text-[40px] font-semibold leading-none tracking-tight text-lime">{fmtPct(pct)}</div>
                <div className="text-right">
                  <div className="num text-[16px] font-medium leading-6 text-ink">剩余 {eta}</div>
                  <div className="num text-[12px] leading-5 text-ink-3">预计 {fmtTime(p.finish_at)} 完成</div>
                </div>
              </div>
              <ProgressBar value={pct} running className="mt-3" height={8} />
            </>
          ) : (
            <div className="mt-6 flex items-center gap-2 text-[13px] text-ink-3">
              <Loader2 className="size-4 animate-spin" /> 正在上传参考图、生成工作流…
            </div>
          )}
        </div>
      </div>

      {!api && p && (
        <>
          {/* figures in one flat row, hairline dividers, no boxes inside the card */}
          <div className="relative mt-5 grid grid-cols-2 border-t border-edge pt-4 sm:grid-cols-4">
            <Fig label="步数" value={`${p.step} / ${p.steps}`} sub={`第 1 步含模型加载`} />
            <Fig label="每步" value={p.step_s_est ? `${p.step_s_est.toFixed(1)} 秒` : "—"} sub={p.step_s_last ? `上一步 ${p.step_s_last.toFixed(1)} 秒` : undefined} />
            <Fig label="已用" value={fmtClock(p.elapsed_s)} sub={p.since_submit_s ? `提交后 ${fmtDur(p.since_submit_s, true)}` : undefined} />
            <Fig label={cloud ? "云端显存" : "显存"} value={g ? `${fmtGB(g.vram_used)} / ${fmtGB(g.vram_total, 0)} GB` : "—"} sub={g ? `GPU ${Math.round(g.util)}% · ${Math.round(g.temp)}° · ${Math.round(g.power ?? 0)} W` : cloud ? "等云端显卡数据" : undefined} />
          </div>
          <div className="relative mt-4">
            <StepBars times={p.step_times} total={p.steps} />
          </div>
          {warn && (
            <div className={cn("relative mt-4 flex items-start gap-2 rounded-[10px] px-3 py-2.5 text-[13px]", warn.level === "bad" ? "bg-bad-soft text-bad" : "bg-warn-soft text-warn")}>
              <AlertTriangle className="mt-0.5 size-4 shrink-0" />
              <div>
                {warn.text}
                {sys && (
                  <span className="ml-1 opacity-80">
                    · 可用提交内存 {fmtGB(sys.commit_limit - sys.commit_used)} GB{sys.vram_split ? ` · ComfyUI 显存 ${fmtGB(sys.vram_split.comfy)} GB / 共享 ${fmtGB(sys.vram_split.comfy_shared ?? 0)} GB` : ""}
                  </span>
                )}
              </div>
            </div>
          )}
        </>
      )}
    </motion.section>
  );
}

function Fig({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="min-w-0 px-4 first:pl-0 max-sm:[&:nth-child(3)]:pl-0 sm:border-l sm:border-edge sm:first:border-l-0">
      <div className="text-[12px] leading-5 text-ink-4">{label}</div>
      <div className="num truncate text-[14px] font-medium leading-6 text-ink">{value}</div>
      <div className="num truncate text-[12px] leading-5 text-ink-4">{sub ?? " "}</div>
    </div>
  );
}
