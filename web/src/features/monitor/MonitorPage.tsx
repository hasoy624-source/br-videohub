import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { motion } from "motion/react";
import { AlertTriangle, CheckCircle2, CircleHelp, Cpu, Gauge, HardDrive, MemoryStick, MonitorCog, RefreshCw, Thermometer, XCircle, Zap } from "lucide-react";
import { Page, PageHeader } from "@/components/ui/page";
import { LiveChart } from "@/components/charts/LiveChart";
import { Segmented } from "@/components/ui/controls";
import { Badge, Skeleton } from "@/components/ui/feedback";
import { IconButton } from "@/components/ui/button";
import { useSys, type SysSample } from "@/stores/sys";
import { useUi } from "@/stores/ui";
import { get } from "@/lib/api";
import { fmtBytes, fmtGB, fmtTime } from "@/lib/format";
import { cn } from "@/lib/cn";
import { ComfyPanel } from "./ComfyPanel";
import { useCompute } from "@/lib/compute";

const GB = 1024 ** 3;

function Card({ icon, title, value, sub, children, footer, tone }: { icon: React.ReactNode; title: string; value: React.ReactNode; sub?: React.ReactNode; children?: React.ReactNode; footer?: React.ReactNode; tone?: "ok" | "warn" | "bad" }) {
  return (
    <section className="card flex flex-col overflow-hidden p-5">
      <div className="flex h-10 items-start justify-between gap-3">
        <div className="flex shrink-0 items-center gap-2 whitespace-nowrap text-[13px] text-ink-3">
          <span className="flex size-7 shrink-0 items-center justify-center rounded-[8px] bg-white/[0.05] text-ink-2 [&>svg]:size-4">{icon}</span>
          {title}
        </div>
        <div className="min-w-0 text-right">
          <div className={cn("num text-[20px] font-semibold leading-none", tone === "bad" ? "text-bad" : tone === "warn" ? "text-warn" : "text-ink")}>{value}</div>
          {sub && <div className="num mt-1.5 truncate text-[12px] leading-none text-ink-4">{sub}</div>}
        </div>
      </div>
      <div className="mt-3">{children}</div>
      {/* every card ends with a footer of the same height, so the four charts line up */}
      <div className="mt-3 flex min-h-10 flex-col justify-center">{footer}</div>
    </section>
  );
}

function CoresHeat({ cores }: { cores: number[] }) {
  return (
    <div className="grid gap-[3px]" style={{ gridTemplateColumns: `repeat(${Math.min(16, cores.length)}, minmax(0, 1fr))` }}>
      {cores.map((c, i) => (
        <div key={i} title={`核心 ${i}：${c}%`} className="h-2 rounded-[3px]" style={{ background: `rgba(204,255,0,${0.08 + (c / 100) * 0.85})` }} />
      ))}
    </div>
  );
}

function VramBar({ s }: { s: SysSample }) {
  const v = s.vram_split;
  const g = s.gpu;
  if (!g) return null;
  const total = g.vram_total || 1;
  const comfy = v?.comfy ?? 0;
  const other = v ? v.other : g.vram_used;
  return (
    <div>
      <div className="flex h-2 overflow-hidden rounded-full bg-white/[0.06]">
        <motion.div className="h-full bg-lime" animate={{ width: `${(comfy / total) * 100}%` }} transition={{ type: "spring", stiffness: 80, damping: 20 }} />
        <motion.div className="h-full bg-info/70" animate={{ width: `${(other / total) * 100}%` }} transition={{ type: "spring", stiffness: 80, damping: 20 }} />
      </div>
      <div className="num mt-2 flex gap-x-3 overflow-hidden whitespace-nowrap text-[12px] leading-none text-ink-3">
        <span className="flex items-center gap-1.5"><span className="size-2 rounded-full bg-lime" />ComfyUI {fmtGB(comfy)}</span>
        <span className="flex items-center gap-1.5"><span className="size-2 rounded-full bg-info/70" />其他 {fmtGB(other)}</span>
        <span className="flex items-center gap-1.5"><span className="size-2 rounded-full bg-white/20" />空闲 {fmtGB(total - g.vram_used)} GB</span>
        {v?.comfy_shared ? <span className="text-warn">共享 {fmtGB(v.comfy_shared)}</span> : null}
      </div>
    </div>
  );
}

function Disks() {
  const s = useSys((st) => st.latest);
  const q = useQuery({ queryKey: ["disks"], queryFn: () => get<{ items: { drive: string; free: number; total: number }[] }>("/api/sys/disks"), refetchInterval: 60_000 });
  return (
    <section className="card p-5">
      <div className="mb-3 flex items-center gap-2 text-[13px] text-ink-3">
        <span className="flex size-7 items-center justify-center rounded-[8px] bg-white/[0.05] text-ink-2"><HardDrive className="size-4" /></span>
        磁盘
      </div>
      <div className="flex flex-col gap-3">
        {(q.data?.items ?? []).map((d) => {
          const used = d.total - d.free;
          const io = s?.disks?.[d.drive];
          const low = d.free < 20 * GB;
          return (
            <div key={d.drive}>
              <div className="mb-1 flex items-center justify-between text-[13px]">
                <span className="font-medium text-ink-2">
                  {d.drive}
                </span>
                <span className="num text-ink-3">
                  {io ? <span className="mr-3 text-ink-4">读 {fmtBytes(io.r)}/s · 写 {fmtBytes(io.w)}/s</span> : null}
                  <span className={low ? "text-warn" : ""}>剩 {fmtGB(d.free, 0)} GB</span> / {fmtGB(d.total, 0)} GB
                </span>
              </div>
              <div className="h-1.5 overflow-hidden rounded-full bg-white/[0.06]">
                <div className={cn("h-full rounded-full", low ? "bg-warn" : "bg-ink-3/60")} style={{ width: `${(used / d.total) * 100}%` }} />
              </div>
            </div>
          );
        })}
        {!q.data && <Skeleton className="h-16" />}
      </div>
    </section>
  );
}

type GpuProc = { pid: number; name: string; dedicated: number; shared: number; comfy: boolean; inflated: boolean; gpu3d: number };

function GpuProcesses() {
  const [show,setShow]=useState(false);
  const q = useQuery({ queryKey: ["gpu-procs"], queryFn: () => get<{ items: GpuProc[] }>("/api/sys/gpu-processes"), refetchInterval: 5000 });
  const items = q.data?.items ?? [];
  return (
    <section className="card p-5">
      <div className="mb-3 flex items-center justify-between">
        <div className="flex shrink-0 items-center gap-2 whitespace-nowrap text-[13px] text-ink-3">
          <span className="flex size-7 items-center justify-center rounded-[8px] bg-white/[0.05] text-ink-2"><MonitorCog className="size-4" /></span>
          谁在用显卡
        </div>
        <button type="button" aria-pressed={show} className="ml-auto mr-2 text-xs text-ink-3 hover:text-lime" onClick={()=>setShow(!show)}>{show?"隐藏进程名":"显示进程名"}</button>
        <IconButton label="刷新" onClick={() => q.refetch()}><RefreshCw className={cn("size-4", q.isFetching && "animate-spin")} /></IconButton>
      </div>
      <div className="flex flex-col">
        <div className="grid grid-cols-[1fr_80px_80px_56px] gap-2 border-b border-edge pb-1.5 text-[11px] text-ink-4">
          <span>程序</span>
          <span className="text-right">专用显存</span>
          <span className="text-right">共享</span>
          <span className="text-right">3D</span>
        </div>
        {items.slice(0, 10).map((p,i) => (
          <div key={p.pid} className="grid grid-cols-[1fr_80px_80px_56px] items-center gap-2 border-b border-edge/60 py-1.5 text-[13px] last:border-0">
            <span className="flex min-w-0 items-center gap-1.5">
              <span className="truncate text-ink-2">{show?p.name:p.comfy?"本地引擎":"进程 "+(i+1)}</span>
              {p.comfy && <Badge tone="lime">ComfyUI</Badge>}
              {p.gpu3d > 40 && !p.comfy && <Badge tone="warn">高负载</Badge>}
            </span>
            <span className={cn("num text-right", p.inflated ? "text-ink-4" : "text-ink-2")} title={p.inflated ? "Windows 的计数偏大（多算了共享分配）" : undefined}>
              {fmtGB(p.dedicated)} GB{p.inflated ? "*" : ""}
            </span>
            <span className="num text-right text-ink-3">{fmtGB(p.shared)} GB</span>
            <span className="num text-right text-ink-3">{p.gpu3d ? `${Math.round(p.gpu3d)}%` : "—"}</span>
          </div>
        ))}
        {!items.length && <div className="py-6 text-center text-[12px] text-ink-4">{q.isLoading ? "读取中…" : "没有读到数据"}</div>}
      </div>
      <div className="mt-2 text-[11px] leading-relaxed text-ink-4">* Windows 按进程统计的显存会把共享分配重复计入，系统程序（如 NVIDIA Overlay、dwm）常常偏大，仅供参考。</div>
    </section>
  );
}

type Check = { key: string; label: string; status: string; detail: string; fix: string };

function HealthChecks() {
  const [details, setDetails] = useState(false);
  const q = useQuery({ queryKey: ["health-checks"], queryFn: () => get<{ items: Check[] }>("/api/health/checks"), refetchInterval: 30_000 });
  return (
    <section className="card p-5">
      <div className="mb-3 flex items-center justify-between">
        <div className="flex shrink-0 items-center gap-2 whitespace-nowrap text-[13px] text-ink-3">
          <span className="flex size-7 items-center justify-center rounded-[8px] bg-white/[0.05] text-ink-2"><CheckCircle2 className="size-4" /></span>
          体检
        </div>
        <button type="button" className="ml-auto mr-2 text-xs text-ink-3 hover:text-lime" aria-pressed={details} onClick={()=>setDetails(!details)}>{details?"隐藏路径":"显示路径"}</button>
        <IconButton label="重新检查" onClick={() => q.refetch()}><RefreshCw className={cn("size-4", q.isFetching && "animate-spin")} /></IconButton>
      </div>
      <div className="flex flex-col gap-1">
        {(q.data?.items ?? []).map((c) => (
          <div key={c.key} className="flex items-start gap-2.5 rounded-[10px] px-2 py-1.5 text-[13px] hover:bg-white/[0.03]">
            {c.status === "ok" ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-ok" /> : c.status === "bad" ? <XCircle className="mt-0.5 size-4 shrink-0 text-bad" /> : <CircleHelp className="mt-0.5 size-4 shrink-0 text-ink-4" />}
            <div className="min-w-0 flex-1">
              <div className="flex items-baseline justify-between gap-2">
                <span className="shrink-0 text-ink-2">{c.key==="comfy_install"?"本地引擎配置":c.label}</span>
                <span className="truncate text-[12px] text-ink-4">
                  {!details && /[A-Za-z]:[\\/]|https?:\/\/|^\\\\/.test(c.detail)
                    ? c.status==="ok"?"正常":c.status==="bad"?"异常":"待确认"
                    : c.detail}
                </span>
              </div>
              {c.status !== "ok" && c.fix && <div className="mt-0.5 text-[12px] text-warn">
                {c.key==="comfy_install"?"请确认引擎目录和端口是否一致。":c.key==="comfy_flags"?"用工作台的「重启」应用启动参数。":c.fix}
              </div>}
            </div>
          </div>
        ))}
        {!q.data && <Skeleton className="h-24" />}
      </div>
    </section>
  );
}

type Alert = { id: string; level: string; code: string; title: string; body: string; created_at: number; active: boolean };

function Alerts() {
  const q = useQuery({ queryKey: ["alerts"], queryFn: () => get<{ items: Alert[] }>("/api/alerts?limit=30"), refetchInterval: 15_000 });
  const items = q.data?.items ?? [];
  return (
    <section className="card p-5">
      <div className="mb-3 flex items-center gap-2 text-[13px] text-ink-3">
        <span className="flex size-7 items-center justify-center rounded-[8px] bg-white/[0.05] text-ink-2"><AlertTriangle className="size-4" /></span>
        告警记录
      </div>
      {items.length === 0 ? (
        <div className="py-6 text-center text-[12px] text-ink-4">一切正常，还没有告警</div>
      ) : (
        <div className="flex max-h-[260px] flex-col gap-1 overflow-y-auto">
          {items.map((a) => (
            <div key={a.id} className="flex items-center gap-2.5 rounded-[10px] px-2 py-1.5 text-[13px]">
              <span className={cn("size-2 shrink-0 rounded-full", a.level === "bad" ? "bg-bad" : "bg-warn", a.active && "animate-pulse")} />
              <span className="flex-1 text-ink-2">{a.title}</span>
              {a.active && <Badge tone={a.level === "bad" ? "bad" : "warn"}>进行中</Badge>}
              <span className="num text-[12px] text-ink-4">{fmtTime(a.created_at)}</span>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

export function MonitorPage() {
  const s = useSys((st) => st.latest);
  const win = useUi((st) => st.monitorWindow);
  const setUi = useUi((st) => st.set);
  const windowSec = win * 60;
  const g = s?.gpu;
  const commitAvail = s ? s.commit_limit - s.commit_used : 0;
  const multi = (useCompute()?.backends.length ?? 1) > 1;   // with cloud machines, say which GPU these cards are
  return (
    <Page wide>
      <PageHeader
        title="监控"
        note="每秒刷新，曲线保留最近 1 小时"
        actions={
          <Segmented
            value={String(win) as "1" | "5" | "15" | "60"}
            onChange={(v) => setUi({ monitorWindow: Number(v) })}
            options={[{ value: "1", label: "1 分钟" }, { value: "5", label: "5 分钟" }, { value: "15", label: "15 分钟" }, { value: "60", label: "1 小时" }]}
          />
        }
      />
      {!s ? (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-[252px] rounded-[20px]" />)}</div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
          <Card icon={<Cpu />} title="CPU" value={`${Math.round(s.cpu)}%`} sub={s.cpu_freq ? `${(s.cpu_freq / 1000).toFixed(2)} GHz · ${s.cores.length} 线程` : `${s.cores.length} 线程`} tone={s.cpu > 95 ? "bad" : s.cpu > 85 ? "warn" : undefined} footer={<CoresHeat cores={s.cores} />}>
            <LiveChart windowSec={windowSec} height={112} yMax={100} series={[{ label: "CPU", color: "#ccff00", pick: (x) => x.cpu }]} yFmt={(v) => `${Math.round(v)}%`} />
          </Card>
          <Card
            icon={<MemoryStick />}
            title="内存"
            value={`${fmtGB(s.ram_used)} GB`}
            sub={`共 ${fmtGB(s.ram_total, 0)} GB · 可用提交 ${fmtGB(commitAvail)} GB`}
            tone={commitAvail < GB ? "bad" : commitAvail < 2 * GB ? "warn" : undefined}
            footer={
              <div className="flex gap-4 overflow-hidden whitespace-nowrap text-[12px] leading-none text-ink-3">
                <span className="flex items-center gap-1.5"><span className="h-0.5 w-3 bg-info" />内存</span>
                <span className="flex items-center gap-1.5"><span className="h-0.5 w-3 border-t border-dashed border-violet" />提交内存（上限 {fmtGB(s.commit_limit, 0)} GB）</span>
              </div>
            }
          >
            <LiveChart
              windowSec={windowSec}
              height={112}
              yMax={() => (s.commit_limit / GB) * 1.02}
              series={[
                { label: "内存", color: "#5ab8ff", pick: (x) => x.ram_used / GB },
                { label: "提交内存", color: "#a78bfa", pick: (x) => x.commit_used / GB, fill: false, dash: [4, 3] },
              ]}
              yFmt={(v) => `${Math.round(v)}G`}
            />
          </Card>
          <Card
            icon={<Gauge />}
            title={multi ? "本机 GPU" : "GPU"}
            value={g ? `${Math.round(g.util)}%` : "—"}
            sub={g ? `${g.name?.replace("NVIDIA GeForce ", "") ?? ""} · ${g.clock_sm ?? "—"} MHz` : "未检测到 NVIDIA 显卡"}
            footer={
              g && (
                <div className="flex items-center gap-4 overflow-hidden whitespace-nowrap text-[12px] leading-none text-ink-3">
                  <span className="flex items-center gap-1"><Thermometer className="size-3.5" /><span className={cn("num", g.temp > 83 ? "text-warn" : "text-ink-2")}>{Math.round(g.temp)}°C</span></span>
                  <span className="flex items-center gap-1"><Zap className="size-3.5" /><span className="num text-ink-2">{g.power ? Math.round(g.power) : "—"} W</span></span>
                  <span>风扇 <span className="num text-ink-2">{g.fan != null ? `${Math.round(g.fan)}%` : "—"}</span></span>
                  {g.throttle && g.throttle.length > 0 && <span className="truncate text-warn">降频：{g.throttle.join("、")}</span>}
                </div>
              )
            }
          >
            <LiveChart windowSec={windowSec} height={112} yMax={100} series={[{ label: "GPU", color: "#ccff00", pick: (x) => x.gpu?.util }]} yFmt={(v) => `${Math.round(v)}%`} />
          </Card>
          <Card
            icon={<MonitorCog />}
            title={multi ? "本机显存" : "显存"}
            value={g ? `${fmtGB(g.vram_used)} GB` : "—"}
            sub={g ? `共 ${fmtGB(g.vram_total, 0)} GB` : undefined}
            tone={g && g.vram_used / g.vram_total > 0.96 ? "bad" : g && g.vram_used / g.vram_total > 0.88 ? "warn" : undefined}
            footer={<VramBar s={s} />}
          >
            <LiveChart
              windowSec={windowSec}
              height={112}
              yMax={g ? g.vram_total / GB : 10}
              series={[
                { label: "显存", color: "#ccff00", pick: (x) => (x.gpu ? x.gpu.vram_used / GB : null) },
                { label: "ComfyUI", color: "#3ddc97", pick: (x) => (x.vram_split ? x.vram_split.comfy / GB : null), fill: false },
              ]}
              yFmt={(v) => `${v.toFixed(0)}G`}
            />
          </Card>
        </div>
      )}
      <div className="mt-4 grid gap-4 xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
        <ComfyPanel />
        <div className="flex flex-col gap-4">
          <HealthChecks />
          <GpuProcesses />
          <Disks />
          <Alerts />
        </div>
      </div>
    </Page>
  );
}
