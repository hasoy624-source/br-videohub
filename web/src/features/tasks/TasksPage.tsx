import { useState } from "react";
import { useNavigate } from "react-router";
import { motion } from "motion/react";
import { AlarmClock, CloudOff, ExternalLink, Layers, LogOut, Pause, Play, PlugZap, ShieldAlert, Sparkles } from "lucide-react";
import { toast } from "sonner";
import { useLive } from "@/stores/live";
import { post, put } from "@/lib/api";
import { Page, PageHeader, Section, StatBar } from "@/components/ui/page";
import { Button } from "@/components/ui/button";
import { Badge, Skeleton } from "@/components/ui/feedback";
import { Input } from "@/components/ui/controls";
import { Popover } from "@/components/ui/overlay";
import { confirm } from "@/components/ui/confirm";
import { fmtClock, fmtDur, fmtTime } from "@/lib/format";
import { useMeta } from "@/lib/meta";
import { resourceReason } from "@/lib/resourceReason";
import { useCompute } from "@/lib/compute";
import { RunningCard } from "./RunningCard";
import { QueueList } from "./QueueList";
import { HistoryList } from "./HistoryList";

function StartAtButton({ at }: { at?: number | null }) {
  const [t, setT] = useState("01:00");
  const set = async (ms: number | null) => {
    try {
      await put("/api/queue/start_at", { at: ms });
      toast.success(ms ? `队列会在 ${fmtTime(ms)} 开始` : "已取消定时");
    } catch (e) {
      toast.error((e as Error).message);
    }
  };
  return (
    <Popover
      align="end"
      trigger={
        <Button variant={at ? "soft" : "outline"} size="sm" icon={<AlarmClock className="size-3.5" />}>
          {at ? `${fmtTime(at)} 开始` : "定时开始"}
        </Button>
      }
      className="w-64 p-3"
    >
      <div className="text-[13px] font-medium text-ink-2">从几点开始跑</div>
      <div className="mt-1 text-[12px] text-ink-4">到点之前队列不派任务。</div>
      <div className="mt-3 flex gap-2">
        <Input type="time" value={t} onChange={(e) => setT(e.target.value)} className="flex-1" />
        <Button
          variant="primary"
          size="sm"
          onClick={() => {
            const [h, m] = t.split(":").map(Number);
            const d = new Date();
            d.setHours(h, m, 0, 0);
            if (d.getTime() < Date.now()) d.setDate(d.getDate() + 1);
            set(d.getTime());
          }}
        >
          设定
        </Button>
      </div>
      {at ? (
        <Button variant="ghost" size="sm" className="mt-2 w-full" onClick={() => set(null)}>
          取消定时，立即可以开始
        </Button>
      ) : null}
    </Popover>
  );
}

export function TasksPage() {
  const q = useLive((s) => s.queue);
  const comfy = useLive((s) => s.comfy);
  const compute = useCompute();
  const meta = useMeta().data;
  const nav = useNavigate();
  if (!q)
    return (
      <Page>
        <Skeleton className="h-24 rounded-[20px]" />
        <Skeleton className="mt-4 h-64 rounded-[20px]" />
      </Page>
    );
  const pause = async () => {
    try {
      await post(q.paused ? "/api/queue/resume" : "/api/queue/pause");
      toast(q.paused ? "队列已继续" : "队列已暂停：当前任务会跑完，后面的先不派");
    } catch (e) {
      toast.error((e as Error).message);
    }
  };
  const machines = compute?.backends ?? [];
  const multi = machines.length > 1;
  const actives = q.actives ?? (q.active ? [q.active] : []);
  const lanes = q.lanes ?? [];
  const localQueued = multi ? lanes.find((L) => L.backend === "local")?.queued ?? 0 : q.counts.queued;
  // machines that have work waiting but cannot take it: this PC's ComfyUI is off, or a cloud machine is not connected
  const stuck = lanes
    .filter((L) => L.queued > 0 && !L.active)
    .map((L) => ({ L, m: machines.find((b) => b.id === L.backend) }))
    .filter(({ m }) => m && !m.online && !(m.kind === "local" && comfy?.state === "starting"));
  const remotes = machines.filter((m) => m.kind !== "local");
  const handoff = async () => {
    const ok = await confirm({
      title: "把排队的任务都交给 ComfyUI？",
      description: `会把 ${localQueued} 个排给本机的任务一次性提交到 ComfyUI 自己的队列里，之后关掉工作台它们也会继续跑。下次打开工作台会自动接回这些任务的进度和结果。${multi ? "排给视频 API 的任务不受影响。" : ""}`,
      confirmText: "交给 ComfyUI",
    });
    if (!ok) return;
    try {
      const r = await post<{ submitted: number }>("/api/queue/handoff");
      toast.success(`已提交 ${r.submitted} 个任务，现在可以关掉工作台了`);
    } catch (e) {
      toast.error((e as Error).message);
    }
  };
  const external = comfy?.external ?? [];
  const blocked = q.guard?.blocked;
  const idle = q.counts.queued
    ? stuck.length
      ? { title: "任务在等算力", text: "上面提示的机器准备好后，会自动开始。", action: null }
      : { title: "马上开始", text: external.length ? "ComfyUI 正在跑别的任务，跑完后工作台会接着提交。" : "等待派发…", action: null }
    : { title: "现在没有在跑的任务", text: "在创作页点「生成」，任务会排到这里，并显示每一步的真实进度。", action: <Button variant="primary" size="sm" icon={<Sparkles className="size-4" />} onClick={() => nav("/")}>去创作</Button> };
  return (
    <Page>
      <PageHeader
        title="任务"
        note={
          q.finish_all_at ? (
            <>
              全部跑完预计 <span className="num text-ink-2">{fmtTime(q.finish_all_at)}</span>，还要 {fmtDur(q.eta_all_s, true)}
            </>
          ) : undefined
        }
        actions={
          <>
            {meta?.local && localQueued > 0 && (
              <Button size="sm" variant="ghost" icon={<LogOut className="size-4" />} onClick={handoff}>
                交给 ComfyUI
              </Button>
            )}
            <StartAtButton at={q.start_at} />
            <Button size="sm" variant={q.paused ? "primary" : "outline"} icon={q.paused ? <Play className="size-4" /> : <Pause className="size-4" />} onClick={pause}>
              {q.paused ? "继续队列" : "暂停队列"}
            </Button>
          </>
        }
      />

      <StatBar
        items={[
          { label: "生成中", value: q.counts.active, tone: q.counts.active ? "lime" : undefined },
          { label: "排队", value: q.counts.queued, sub: q.eta_all_s ? `约 ${fmtDur(q.eta_all_s, true)}` : undefined },
          { label: "今天完成", value: q.counts.done_today, sub: q.counts.gpu_s_today ? `GPU 用时 ${fmtClock(q.counts.gpu_s_today)}` : undefined },
          { label: "今天失败", value: q.counts.failed_today, tone: q.counts.failed_today ? "bad" : undefined },
          ...(remotes.length
            ? [{ label: "今日 API 用量", value: String(q.counts.cloud_cost_today ?? 0), sub: "积分 · 按平台回执统计" }]
            : []),
        ]}
      />

      {(blocked || q.paused) && (
        <motion.div initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0 }} className="mt-4 flex items-center gap-3 rounded-[12px] border border-warn/25 bg-warn-soft px-4 py-3 text-[13px] text-warn">
          <ShieldAlert className="size-4 shrink-0" />
          <div className="min-w-0 flex-1">
            <span className="font-medium">{q.paused ? "队列已暂停" : multi ? "资源守护：本机暂时不派新任务（API 照常）" : "资源守护：暂时不派新任务"}</span>
            {q.guard?.reasons?.length ? <span className="text-warn/85">　{q.guard.reasons.map(resourceReason).join("；")}</span> : null}
          </div>
          {!q.paused && <Button size="xs" variant="ghost" onClick={() => nav("/settings#s-guard")}>守护设置</Button>}
        </motion.div>
      )}

      {stuck.map(({ L, m }) => (
        <div key={L.backend} className="mt-4 flex flex-wrap items-center gap-3 rounded-[12px] border border-warn/25 bg-warn-soft px-4 py-3 text-[13px] text-warn">
          {m!.kind === "local" ? <PlugZap className="size-4 shrink-0" /> : <CloudOff className="size-4 shrink-0" />}
          <div className="min-w-0 flex-1">
            <span className="font-medium">{m!.kind === "local" ? "本机的 ComfyUI 没有运行" : `${m!.name} 还没连上`}</span>
            <span className="text-warn/85">　{L.queued} 个任务在等它{m!.kind === "local" ? "，启动后自动开始" : "，连上后自动开始"}</span>
          </div>
          <Button size="xs" variant="ghost" onClick={() => nav(m!.kind === "api" ? "/settings#s-compute" : `/monitor?m=${encodeURIComponent(m!.id)}`)}>
            {m!.kind === "local" ? "去启动" : "去连接"}
          </Button>
        </div>
      ))}

      <div className="mt-4 flex flex-col gap-4">
        {actives.length ? (
          actives.map((a) => <RunningCard key={a.id} item={a} machine={multi ? machines.find((m) => m.id === (a.backend || "local")) : undefined} />)
        ) : (
          <div className="card flex flex-wrap items-center gap-4 px-5 py-4">
            <div className="flex size-10 shrink-0 items-center justify-center rounded-[10px] bg-white/[0.05] text-ink-3">
              <Layers className="size-5" />
            </div>
            <div className="min-w-0 flex-1">
              <div className="text-[14px] font-medium leading-6 text-ink">{idle.title}</div>
              <div className="text-[13px] leading-5 text-ink-3">{idle.text}</div>
            </div>
            {idle.action}
          </div>
        )}
      </div>

      {external.length > 0 && (
        <Section title="ComfyUI 里的外部任务" count={external.length}>
          <div className="flex flex-col gap-2">
            {external.map((e) => (
              <div key={e.prompt_id} className="flex items-center gap-3 rounded-[12px] border border-info/20 bg-info-soft/40 px-4 py-3">
                <ExternalLink className="size-4 text-info" />
                <div className="min-w-0 flex-1">
                  <div className="truncate text-[13px] text-ink">{e.title || "外部任务"}</div>
                  <div className="text-[12px] text-ink-4">
                    从 ComfyUI 页面或脚本排的 · {e.running ? "运行中" : "等待中"}
                    {e.step != null && e.steps_total ? ` · ${e.step}/${e.steps_total} 步` : ""}
                    {e.elapsed_s ? ` · 已运行 ${fmtClock(e.elapsed_s)}` : ""}
                  </div>
                </div>
                <Badge tone="info">{e.eta_s ? `估算 ${fmtDur(e.eta_s, true)}` : "估算中"}</Badge>
              </div>
            ))}
          </div>
        </Section>
      )}

      {q.items.length > 0 && (
        <Section title="排队" count={q.items.length} action={<span className="text-[12px] text-ink-4">拖动可以调整顺序</span>}>
          <QueueList items={q.items} machines={multi ? machines : undefined} />
        </Section>
      )}

      <Section title="历史">
        <HistoryList />
      </Section>
    </Page>
  );
}
