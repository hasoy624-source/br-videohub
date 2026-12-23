import { jobLabel } from "@/lib/types";
import { useCallback } from "react";
import { useNavigate } from "react-router";
import { Cpu, MemoryStick, Search, Thermometer, Gauge, MonitorCog } from "lucide-react";
import { useSys, series, level, type SysSample } from "@/stores/sys";
import { useLive } from "@/stores/live";
import { fmtYuan, machineState, useCompute } from "@/lib/compute";
import { Popover, Tooltip } from "@/components/ui/overlay";
import { Sparkline } from "@/components/charts/Sparkline";
import { ProgressRing, StatusDot } from "@/components/ui/feedback";
import { cn } from "@/lib/cn";
import { fmtGB, fmtClock, fmtPct } from "@/lib/format";
import { Logo } from "./Sidebar";

const toneColor = { ok: "#ccff00", warn: "#ffb547", bad: "#ff5a5f" } as const;

function Meter({
  icon,
  label,
  value,
  pct,
  warn,
  bad,
  pick,
  max,
  detail,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
  pct: number;
  warn: number;
  bad: number;
  pick: (s: SysSample) => number | null | undefined;
  max?: number;
  detail?: React.ReactNode;
}) {
  const version = useSys((s) => s.version);
  const lv = level(pct, warn, bad);
  const getData = useCallback(() => series(pick, 60), [pick]);
  return (
    <Popover
      align="end"
      trigger={
        <button
          className={cn(
            "group flex h-8 items-center gap-1.5 rounded-[10px] px-2 text-[12px] transition-colors hover:bg-white/[0.05]",
            lv === "bad" ? "text-bad" : lv === "warn" ? "text-warn" : "text-ink-2",
          )}
          aria-label={`${label} ${value}`}
        >
          <span className={cn("[&>svg]:size-3.5", lv === "ok" && "text-ink-4 group-hover:text-ink-3")}>{icon}</span>
          <span className="num font-medium">{value}</span>
        </button>
      }
      className="w-[280px] p-3"
    >
      <div className="mb-2 flex items-baseline justify-between">
        <span className="text-[13px] font-semibold text-ink">{label}</span>
        <span className="num text-[13px]" style={{ color: toneColor[lv] }}>
          {value}
        </span>
      </div>
      <Sparkline getData={getData} width={254} height={64} color={toneColor[lv]} max={max} version={version} />
      <div className="mt-1 flex justify-between text-[11px] text-ink-4">
        <span>60 秒前</span>
        <span>现在</span>
      </div>
      {detail && <div className="mt-2 space-y-1 border-t border-edge pt-2 text-[12px] text-ink-3">{detail}</div>}
    </Popover>
  );
}

function Row({ k, v }: { k: string; v: React.ReactNode }) {
  return (
    <div className="flex justify-between gap-3">
      <span>{k}</span>
      <span className="num text-ink-2">{v}</span>
    </div>
  );
}

export function MiniMeters() {
  const s = useSys((st) => st.latest);
  if (!s) return <div className="hidden h-8 w-[300px] skeleton lg:block" />;
  const ramPct = s.ram_total ? s.ram_used / s.ram_total : 0;
  const commitPct = s.commit_limit ? s.commit_used / s.commit_limit : 0;
  const g = s.gpu;
  const vramPct = g && g.vram_total ? g.vram_used / g.vram_total : 0;
  return (
    <div className="hidden items-center gap-0.5 lg:flex">
      <Meter
        icon={<Cpu />}
        label="CPU"
        value={`${Math.round(s.cpu)}%`}
        pct={s.cpu / 100}
        warn={0.8}
        bad={0.95}
        pick={(x) => x.cpu}
        max={100}
        detail={<Row k="频率" v={s.cpu_freq ? `${(s.cpu_freq / 1000).toFixed(2)} GHz` : "—"} />}
      />
      <Meter
        icon={<MemoryStick />}
        label="内存"
        value={`${fmtGB(s.ram_used)} G`}
        pct={Math.max(ramPct, commitPct)}
        warn={0.85}
        bad={0.94}
        pick={(x) => x.ram_used / 1024 ** 3}
        max={s.ram_total / 1024 ** 3}
        detail={
          <>
            <Row k="内存" v={`${fmtGB(s.ram_used)} / ${fmtGB(s.ram_total)} GB`} />
            <Row k="提交内存" v={`${fmtGB(s.commit_used)} / ${fmtGB(s.commit_limit)} GB`} />
            <Row k="可用提交" v={`${fmtGB(s.commit_limit - s.commit_used)} GB`} />
          </>
        }
      />
      {g && (
        <>
          <Meter
            icon={<Gauge />}
            label="GPU"
            value={`${Math.round(g.util)}%`}
            pct={g.util / 100}
            warn={2}
            bad={3}
            pick={(x) => x.gpu?.util}
            max={100}
            detail={
              <>
                <Row k="型号" v={g.name ?? "—"} />
                <Row k="功耗" v={g.power ? `${Math.round(g.power)} / ${Math.round(g.power_limit ?? 0)} W` : "—"} />
                <Row k="核心频率" v={g.clock_sm ? `${g.clock_sm} MHz` : "—"} />
              </>
            }
          />
          <Meter
            icon={<MonitorCog />}
            label="显存"
            value={`${fmtGB(g.vram_used)}/${fmtGB(g.vram_total, 0)} G`}
            pct={vramPct}
            warn={0.88}
            bad={0.96}
            pick={(x) => (x.gpu ? x.gpu.vram_used / 1024 ** 3 : 0)}
            max={g.vram_total / 1024 ** 3}
            detail={
              s.vram_split ? (
                <>
                  <Row k="ComfyUI" v={`${fmtGB(s.vram_split.comfy)} GB`} />
                  <Row k="其他程序" v={`${fmtGB(s.vram_split.other)} GB`} />
                  <Row k="空闲" v={`${fmtGB(s.vram_split.free)} GB`} />
                  {s.vram_split.comfy_shared ? <Row k="ComfyUI 共享显存" v={`${fmtGB(s.vram_split.comfy_shared)} GB`} /> : null}
                </>
              ) : (
                <Row k="使用率" v={fmtPct(vramPct)} />
              )
            }
          />
          <Meter
            icon={<Thermometer />}
            label="GPU 温度"
            value={`${Math.round(g.temp)}°`}
            pct={g.temp / 100}
            warn={0.8}
            bad={0.86}
            pick={(x) => x.gpu?.temp}
            max={100}
          />
        </>
      )}
    </div>
  );
}

/** With cloud machines: one pill, one dot per machine (this PC first). */
function ComputePill() {
  const snap = useCompute();
  const c = useLive((s) => s.comfy);
  const nav = useNavigate();
  if (!snap || snap.backends.length < 2) return <ComfyPill />;
  const warn = !!(c && c.missing_flags && c.missing_flags.length > 0);
  const states = snap.backends.map((m) => ({ m, s: machineState(m) }));
  const anyBusy = states.some(({ s }) => s.pulse);
  return (
    <Tooltip
      content={
        <div className="flex min-w-[200px] flex-col gap-1 py-0.5">
          {states.map(({ m, s }) => (
            <div key={m.id} className="flex items-center gap-2">
              <StatusDot tone={s.tone} />
              <span className="text-ink">{m.name}</span>
              <span className="ml-auto pl-3 text-ink-3">
                {s.short}
                {m.kind !== "local" && m.kind !== "api" && m.today_cost ? ` · 今天约 ${fmtYuan(m.today_cost)}` : ""}
              </span>
            </div>
          ))}
          {warn && <div className="text-warn">本机 ComfyUI 启动参数缺少 {c!.missing_flags!.join(" ")}</div>}
        </div>
      }
    >
      <button
        onClick={() => nav("/monitor")}
        className={cn(
          "flex h-8 items-center gap-2 rounded-full border px-3 text-[12px] font-medium transition-colors",
          warn ? "border-warn/30 bg-warn-soft text-warn" : "border-edge-2 bg-raised text-ink-2 hover:border-edge-3 hover:text-ink",
        )}
        aria-label={`算力：${states.map(({ m, s }) => `${m.name}${s.short}`).join("，")}`}
      >
        <span className="flex items-center gap-1">
          {states.map(({ m, s }) => (
            <StatusDot key={m.id} tone={warn && m.kind === "local" ? "warn" : s.tone} pulse={s.pulse && anyBusy} />
          ))}
        </span>
        <span className="hidden sm:inline">算力</span>
      </button>
    </Tooltip>
  );
}

function ComfyPill() {
  const c = useLive((s) => s.comfy);
  const nav = useNavigate();
  const state = c?.state ?? "offline";
  const map = {
    offline: { tone: "bad" as const, text: "ComfyUI 离线" },
    starting: { tone: "warn" as const, text: "ComfyUI 启动中" },
    stopping: { tone: "warn" as const, text: "ComfyUI 停止中" },
    online: { tone: "ok" as const, text: "ComfyUI 就绪" },
    busy: { tone: "lime" as const, text: "ComfyUI 运行中" },
    demo: { tone: "info" as const, text: "演示 ComfyUI" },
  }[state];
  const warn = c && c.missing_flags && c.missing_flags.length > 0;
  return (
    <Tooltip content={warn ? `启动参数缺少 ${c!.missing_flags!.join(" ")}，可能卡住或很慢` : c?.version ? `ComfyUI ${c.version}` : "打开监控页"}>
      <button
        onClick={() => nav("/monitor")}
        className={cn(
          "flex h-8 items-center gap-2 rounded-full border px-3 text-[12px] font-medium transition-colors",
          warn ? "border-warn/30 bg-warn-soft text-warn" : "border-edge-2 bg-raised text-ink-2 hover:border-edge-3 hover:text-ink",
        )}
      >
        <StatusDot tone={warn ? "warn" : map.tone} pulse={state === "busy" || state === "starting"} />
        <span className="hidden sm:inline">{warn ? "参数需检查" : map.text}</span>
      </button>
    </Tooltip>
  );
}

function JobRing() {
  const q = useLive((s) => s.queue);
  const progress = useLive((s) => s.progress);
  const nav = useNavigate();
  const active = q?.active;
  const actives = q?.actives ?? (active ? [active] : []);
  if (actives.length > 1) {
    const ps = actives.map((a) => progress[a.id]);
    const mean = ps.reduce((acc, p) => acc + (p?.pct ?? 0), 0) / actives.length;
    return (
      <Tooltip content={<div className="flex flex-col gap-0.5">{actives.map((a, i) => <span key={a.id}>{a.title || "任务"} · {ps[i] ? fmtPct(ps[i]!.pct) : a.backend === "video-api" ? jobLabel(a) : "准备中"}</span>)}</div>}>
        <button onClick={() => nav("/tasks")} className="flex h-8 items-center gap-2 rounded-full border border-lime-line/40 bg-lime-soft pl-1 pr-3 text-[12px] text-lime">
          <ProgressRing value={mean} size={24} stroke={2.6} indeterminate={ps.every((p) => !p)} />
          <span className="num font-semibold">{actives.length} 个在跑</span>
        </button>
      </Tooltip>
    );
  }
  if (!active) {
    const n = q?.counts.queued ?? 0;
    if (!n) return null;
    return (
      <button onClick={() => nav("/tasks")} className="flex h-8 items-center gap-1.5 rounded-full border border-edge-2 bg-raised px-3 text-[12px] text-ink-2">
        排队 <span className="num font-semibold text-ink">{n}</span>
        {q?.paused && <span className="text-warn">· 已暂停</span>}
      </button>
    );
  }
  const p = progress[active.id];
  const apiPhase = active.backend === "video-api" ? jobLabel(active) : null;
  return (
    <Tooltip content={`${active.title || "当前任务"} · ${p?.phase_text ?? apiPhase ?? "准备中"}`}>
      <button
        onClick={() => nav("/tasks")}
        className="flex h-8 items-center gap-2 rounded-full border border-lime-line/40 bg-lime-soft pl-1 pr-3 text-[12px] text-lime"
      >
        <ProgressRing value={p?.pct ?? 0} size={24} stroke={2.6} indeterminate={!p || p.phase === "queued"} />
        <span className="num font-semibold">{p ? fmtPct(p.pct) : apiPhase ?? "…"}</span>
        {p?.eta_s != null && <span className="num hidden text-lime/70 xl:inline">剩 {fmtClock(p.eta_s)}</span>}
      </button>
    </Tooltip>
  );
}

/** Global bar: search on the left, machine and ComfyUI status on the right. Page titles live in the pages. */
export function TopBar({ onSearch }: { onSearch: () => void }) {
  return (
    <header className="relative z-20 flex h-14 shrink-0 items-center gap-3 border-b border-edge bg-base/80 px-4 backdrop-blur-xl md:px-8">
      <div className="md:hidden">
        <Logo collapsed />
      </div>
      <button
        onClick={onSearch}
        className="flex h-8 items-center gap-2 rounded-[10px] border border-edge bg-white/[0.03] pl-2.5 pr-1.5 text-[13px] text-ink-4 transition-colors hover:border-edge-2 hover:text-ink-3 max-md:ml-auto md:w-[280px]"
        aria-label="搜索与命令"
      >
        <Search className="size-4 shrink-0" />
        <span className="hidden flex-1 text-left md:inline">搜索视频、项目，或输入命令</span>
        <span className="kbd hidden md:inline-flex">Ctrl K</span>
      </button>
      <div className="flex items-center gap-2 md:ml-auto">
        <MiniMeters />
        <div className="mx-1 hidden h-4 w-px bg-edge-2 lg:block" />
        <JobRing />
        <ComputePill />
      </div>
    </header>
  );
}
