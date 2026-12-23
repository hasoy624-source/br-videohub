import {useQuery} from "@tanstack/react-query";
import {useCatalog} from "../create/ApiChip";
import {jobLabel, type Job} from "@/lib/types";
import {fmtAgo} from "@/lib/format";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { Cloud, ExternalLink, Monitor, Play, Power, RefreshCw, Search, Square, Trash2, ArrowDownToLine, AlertTriangle } from "lucide-react";
import { toast } from "sonner";
import { useLive, type Machine } from "@/stores/live";
import { useRt, useTopic } from "@/lib/ws";
import { get, post, ApiError } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Badge, StatusDot } from "@/components/ui/feedback";
import { Input, Segmented } from "@/components/ui/controls";
import { confirm } from "@/components/ui/confirm";
import { cn } from "@/lib/cn";
import { fmtGB } from "@/lib/format";
import { useMeta } from "@/lib/meta";
import { machineState, useCompute } from "@/lib/compute";

type LogLine = { t?: string | null; m: string };

/** Live log of one machine's ComfyUI (history from the API, then pushed lines for that machine only). */
function LogView({ backend }: { backend: string }) {
  useTopic("log");
  const [lines, setLines] = useState<LogLine[]>([]);
  const [live, setLive] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [follow, setFollow] = useState(true);
  const [raw, setRaw] = useState(false);
  const render = (line:string) => raw ? line : line.replace(/(?:[A-Za-z]:[\\/]|https?:\/\/|\\\\)[^\r\n]*/gi, "〔路径已隐藏〕");
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let alive = true;
    get<{ lines: LogLine[]; live?: string | null }>(`/api/compute/${encodeURIComponent(backend)}/logs?tail=800`)
      .then((r) => {
        if (!alive) return;
        setLines(r.lines ?? []);
        setLive(r.live ?? null);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [backend]);
  useRt<{ backend?: string; lines: LogLine[]; live?: string | null; reset?: boolean }>("log.lines", (d) => {
    if ((d.backend ?? "local") !== backend) return;
    setLines((prev) => {
      const next = d.reset ? d.lines : [...prev, ...d.lines];
      return next.length > 1500 ? next.slice(-1500) : next;
    });
    if (d.live !== undefined) setLive(d.live ?? null);
  });
  const shown = useMemo(() => {
    if (!q.trim()) return lines;
    const k = q.toLowerCase();
    return lines.filter((l) => l.m.toLowerCase().includes(k));
  }, [lines, q]);
  useEffect(() => {
    if (follow && box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [shown, follow]);
  const color = (m: string) =>
    /error|traceback|exception|failed|out of memory/i.test(m)
      ? "text-bad"
      : /warn|warning/i.test(m)
        ? "text-warn"
        : /Prompt executed|got prompt/i.test(m)
          ? "text-lime"
          : "text-ink-3";
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2">
      <div className="flex items-center gap-2">
        <Input icon={<Search />} placeholder="搜索日志" value={q} onChange={(e) => setQ(e.target.value)} className="h-8 min-w-0 flex-1" />
        <Button size="sm" variant="ghost" aria-pressed={raw} onClick={()=>setRaw(!raw)}>{raw?"隐藏路径":"原文"}</Button>
        <Button size="sm" variant={follow ? "soft" : "outline"} icon={<ArrowDownToLine className="size-3.5" />} onClick={() => setFollow((f) => !f)}>
          {follow ? "跟随" : "已暂停"}
        </Button>
      </div>
      <div
        ref={box}
        onScroll={(e) => {
          const el = e.currentTarget;
          const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
          if (!atBottom && follow) setFollow(false);
        }}
        className="min-h-[240px] flex-1 basis-0 overflow-y-auto rounded-[12px] border border-edge bg-sunken p-3 font-mono text-[12px] leading-[1.55]"
      >
        {shown.length === 0 && <div className="py-10 text-center text-ink-4">{q ? "没有匹配的日志" : "还没有日志"}</div>}
        {shown.map((l, i) => (
          <div key={i} className={cn("whitespace-pre-wrap break-all", color(l.m))}>
            {render(l.m)}
          </div>
        ))}
      </div>
      {live && <div className="num truncate rounded-[10px] bg-lime-soft px-3 py-1.5 font-mono text-[12px] text-lime">{render(live)}</div>}
    </div>
  );
}

function Note({ tone = "neutral", children }: { tone?: "neutral" | "warn" | "bad" | "info"; children: React.ReactNode }) {
  return (
    <div
      className={cn(
        "mb-3 flex flex-wrap items-center gap-x-3 gap-y-1.5 rounded-[10px] px-3 py-2 text-[13px]",
        tone === "warn" ? "bg-warn-soft text-warn" : tone === "bad" ? "bg-bad-soft text-bad" : tone === "info" ? "bg-info-soft text-info" : "bg-white/[0.04] text-ink-3",
      )}
    >
      {children}
    </div>
  );
}

/* ---------------------------------------------------------------------------------------- this PC */
function LocalHead({ multi }: { multi: boolean }) {
  const [reveal,setReveal] = useState(false);
  const c = useLive((s) => s.comfy);
  const meta = useMeta().data;
  const [busy, setBusy] = useState<string | null>(null);
  const local = meta?.local ?? true;
  const act = async (what: "start" | "stop" | "restart" | "free") => {
    const running = !!(c && (c.running || c.queue_remaining > 0));
    let body: Record<string, unknown> = {};
    if ((what === "stop" || what === "restart") && running) {
      const ok = await confirm({
        title: what === "stop" ? "停止 ComfyUI？" : "重启 ComfyUI？",
        description: "停止引擎将中断当前任务并丢失进度。任务将标记为「丢失」，可重新加入队列。",
        confirmText: what === "stop" ? "仍然停止" : "仍然重启",
        danger: true,
      });
      if (!ok) return;
      body = { confirm: true };
    }
    setBusy(what);
    try {
      await post(`/api/comfy/${what}`, body);
      toast.success({ start: "正在启动 ComfyUI…", stop: "ComfyUI 已停止", restart: "正在重启 ComfyUI…", free: "已请求释放显存（当前任务结束后生效）" }[what]);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) toast.error(e.message);
      else toast.error((e as Error).message);
    } finally {
      setBusy(null);
    }
  };
  const state = c?.state ?? "offline";
  const tone = { offline: "bad", starting: "warn", stopping: "warn", online: "ok", busy: "lime", demo: "info" }[state] as "bad" | "warn" | "ok" | "lime" | "info";
  const label = { offline: "离线", starting: "启动中", stopping: "停止中", online: "就绪", busy: "运行中", demo: "演示" }[state];
  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <div className="flex items-center gap-2.5">
          <StatusDot tone={tone} pulse={state === "busy" || state === "starting"} className="size-2.5" />
          <h3 className="text-[16px] font-semibold">{multi ? "本机 ComfyUI" : "ComfyUI"}</h3>
          <Badge tone={tone === "lime" ? "lime" : tone}>{label}</Badge>
          {c?.version && <span className="num text-[12px] text-ink-4">v{c.version}</span>}
        </div>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          {state === "offline" ? (
            <Button size="sm" variant="primary" icon={<Play className="size-3.5" />} loading={busy === "start"} disabled={!local || !c?.can_control} onClick={() => act("start")}>
              启动
            </Button>
          ) : (
            <>
              <Button size="sm" icon={<Trash2 className="size-3.5" />} loading={busy === "free"} disabled={!local || !c?.can_control || state === "starting"} onClick={() => act("free")}>
                释放显存
              </Button>
              <Button size="sm" icon={<RefreshCw className="size-3.5" />} loading={busy === "restart"} disabled={!local || !c?.can_control} onClick={() => act("restart")}>
                重启
              </Button>
              <Button size="sm" variant="danger" icon={<Square className="size-3.5" />} loading={busy === "stop"} disabled={!local || !c?.can_control} onClick={() => act("stop")}>
                停止
              </Button>
            </>
          )}
          {c?.url && state !== "offline" && !c.demo && (
            <Button size="sm" variant="outline" icon={<ExternalLink className="size-3.5" />} onClick={() => window.open(c.url, "_blank")}>
              打开 ComfyUI
            </Button>
          )}
        </div>
      </div>
      {!local && <Note>仅主机可启停本地引擎。</Note>}
      {c?.message && <Note tone="warn">{c.message}</Note>}
      {c && c.missing_flags && c.missing_flags.length > 0 && (
        <div className="mb-3 flex items-start gap-2 rounded-[12px] border border-warn/25 bg-warn-soft px-3 py-2.5 text-[13px] text-warn">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" />
          <div>
            当前 ComfyUI 的启动参数缺少 <span className="font-mono">{c.missing_flags.join(" ")}</span>。请通过工作台重启引擎以应用配置。
          </div>
        </div>
      )}
      {c && c.install_ok === false && (
        <div className="mb-3 rounded-[12px] border border-bad/25 bg-bad-soft px-3 py-2.5 text-[13px] text-bad">
          当前运行实例与已配置的本地引擎不一致，请检查端口和 GPU 资源占用。
        </div>
      )}
      <div className="mb-4 grid grid-cols-2 gap-x-6 gap-y-2 text-[13px] sm:grid-cols-4">
        <button type="button" aria-pressed={reveal} title={reveal ? "隐藏地址" : "显示地址"} className="min-w-0 text-left" onClick={()=>setReveal(!reveal)}>
          <Info k="地址" v={reveal ? c?.url ?? "—" : "点击查看"} title={reveal ? c?.url : undefined}/>
        </button>
        <Info k="进程" v={c?.pid ? "PID "+c.pid : c?.demo ? "演示" : "—"} />
        <Info k="排队" v={c ? String(c.queue_remaining) : "—"} />
        <Info k="可用显存" v={c?.vram_free != null ? `${fmtGB(c.vram_free)} / ${fmtGB(c.vram_total ?? 0, 0)} GB` : "—"} />
      </div>
      {c?.external && c.external.length > 0 && (
        <Note tone="info">本地引擎有 {c.external.length} 个外部任务，完成后将自动恢复任务派发。</Note>
      )}
    </>
  );
}

/** Same status header, metrics and activity area as the local engine. */
function ApiHead({m}:{m:Machine}) {
  const nav = useNavigate();
  const status = machineState(m);
  const {data} = useCatalog();
  const q = useLive(s=>s.queue);
  const active = q?.actives?.find(a=>a.backend===m.id);
  const pending = q?.items.filter(a=>a.backend===m.id).length;
  const recent = useQuery({queryKey:["jobs","monitor-api"],queryFn:()=>get<{items:Job[]}>("/api/jobs?limit=60"),refetchInterval:15000});
  const jobs = recent.data?.items.filter(j=>j.backend===m.id).slice(0,12);
  return <>
    <div className="mb-4 flex flex-wrap items-center gap-3">
      <div className="flex min-w-0 items-center gap-2.5">
        <StatusDot tone={active?"lime":status.tone} pulse={!!active} className="size-2.5"/>
        <h3 className="truncate text-[16px] font-semibold">{m.name}</h3>
        <Badge tone={status.tone}>{status.text}</Badge>
      </div>
      <div className="ml-auto flex flex-wrap items-center gap-2">
        <Button size="sm" variant={m.online?"outline":"primary"} onClick={()=>nav("/settings#s-compute")}>接口设置</Button>
        <Button size="sm" variant="ghost" onClick={()=>nav("/tasks")}>查看任务</Button>
      </div>
    </div>
    <div className="mb-4 grid grid-cols-2 gap-x-6 gap-y-2 text-[13px] sm:grid-cols-4">
      <Info k="可用模型" v={String(data?.models.length??"—")}/>
      <Info k="当前任务" v={active?jobLabel(active):q?"空闲":"—"}/>
      <Info k="排队" v={String(pending??"—")}/>
      <Info k="同步时余额" v={data?.balance!=null?data.balance+" 积分":"—"}/>
    </div>
    <Note tone="info">{m.demo?"演示模式不上传素材，不消耗积分。":"按平台实际计费，提交后不可取消。完成后自动加入视频库。"}</Note>
    <div className="mb-2 flex items-center gap-2 text-[12px] text-ink-4"><Power className="size-3.5" /> 最近任务</div>
    <div className="min-h-[240px] flex-1 basis-0 overflow-y-auto rounded-[12px] border border-edge bg-sunken p-3">
      {!jobs?.length && <div className="py-10 text-center text-xs text-ink-4">{recent.isError?"任务加载失败":recent.isLoading?"正在加载…":"最近没有接口任务"}</div>}
      {jobs?.map(j=><button key={j.id} className="flex w-full items-center gap-3 border-b border-edge py-2 text-left text-xs text-ink-3 hover:text-ink" onClick={()=>nav(j.output_video_id?"/library/"+j.output_video_id:"/tasks")}>
        <span className="min-w-0 flex-1 truncate">{j.title||"未命名"}</span>
        <span>{jobLabel(j)}</span><span className="num text-ink-4">{fmtAgo(j.created_at)}</span>
      </button>)}
    </div>
  </>;
}

export function ComfyPanel() {
  const snap = useCompute();
  const machines = snap?.backends ?? [];
  const [params, setParams] = useSearchParams();
  const want = params.get("m") || "local";
  const m = machines.find((b) => b.id === want) ?? machines[0];
  const bid = m?.id ?? "local";
  const multi = machines.length > 1;
  return (
    <section className="card flex min-h-[520px] flex-col p-5">
      {multi && (
        <div className="-mx-1 mb-4 overflow-x-auto px-1 [scrollbar-width:none]">
          <Segmented
            size="sm"
            value={bid}
            onChange={(v) =>
              setParams(
                (p) => {
                  p.set("m", v);
                  return p;
                },
                { replace: true },
              )
            }
            options={machines.map((b) => {
              const s = machineState(b);
              return {
                value: b.id,
                label: b.name,
                icon: b.kind === "local" ? <Monitor className="size-3.5" /> : <Cloud className="size-3.5" />,
                badge: <StatusDot tone={s.tone} />,
              };
            })}
          />
        </div>
      )}
      {!m || m.kind === "local" ? <LocalHead multi={multi} /> : <ApiHead m={m} />}
      {bid==="local"&&<><div className="mb-2 flex items-center gap-2 text-[12px] text-ink-4">
        <Power className="size-3.5" /> 实时日志{multi ? `（${m?.name ?? "本机"}）` : ""}
      </div>
      <LogView key={bid} backend={bid} /></>}
    </section>
  );
}

function Info({ k, v, title }: { k: string; v: string; title?: string }) {
  return (
    <div className="min-w-0" title={title}>
      <div className="text-ink-4">{k}</div>
      <div className="num truncate text-ink-2">{v}</div>
    </div>
  );
}

export function useHealth() {
  return { fetch: () => get<{ items: { key: string; label: string; status: string; detail: string; fix: string }[] }>("/api/health/checks") };
}
