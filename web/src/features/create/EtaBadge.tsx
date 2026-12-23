import {resourceReason} from "@/lib/resourceReason";
import { useEffect, useState } from "react";
import { Clock, CloudOff, ShieldAlert } from "lucide-react";
import { post } from "@/lib/api";
import { Tooltip } from "@/components/ui/overlay";
import { fmtDur, fmtRange, fmtTime } from "@/lib/format";
import { fmtYuan } from "@/lib/compute";
import type { EstimateResp, Spec } from "@/lib/types";
import type { Machine } from "@/stores/live";
import { cn } from "@/lib/cn";

export function useEstimate(spec: Spec | null, count: number, backend?: string | null) {
  const [data, setData] = useState<EstimateResp | null>(null);
  const key = spec ? JSON.stringify({ ...spec, prompt: spec.prompt.length > 0 ? "x" : "", count, backend }) : "";
  useEffect(() => {
    if (!spec) return;
    const ctrl = new AbortController();
    const t = setTimeout(async () => {
      try {
        const r = await post<EstimateResp>("/api/estimate", { spec: { ...spec, prompt: spec.prompt || "x" }, count, backend: backend || undefined });
        if (!ctrl.signal.aborted) setData(r);
      } catch {
        /* backend busy or offline */
      }
    }, 350);
    return () => {
      clearTimeout(t);
      ctrl.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return data;
}

/** Plain text next to the 生成 button: just the time (and, on a paid machine, roughly what it costs).
 *  Everything else (breakdown, queue, finish time) is in the tooltip. */
export function EtaBadge({ est, machine }: { est: EstimateResp | null; machine?: Machine }) {
  if (!est) return <div className="skeleton h-4 w-[88px] rounded-[6px]" />;
  if (!est.ok) return <div className="max-w-[240px] truncate text-[12px] text-warn" title={est.error}>{est.error}</div>;
  const e = est.estimate;
  const parts = e.parts;
  const cloud = !!machine && machine.kind !== "local";
  const who = machine?.name ?? "本机";
  const guardReasons = est.blocked_reasons.map(resourceReason).filter((r) => !r.startsWith("云端还没连上"));
  const paused = guardReasons.includes("队列已暂停");
  const head = est.offline
    ? `${who}还没连上：任务先排队，连上后开始`
    : est.blocked
      ? `${paused ? "队列已暂停，继续后" : "资源守护暂停中，解除后"}预计 ${fmtTime(est.finish_at)} 完成`
      : `${est.ahead > 0 ? `前面还有 ${est.ahead} 个任务，` : ""}预计 ${fmtTime(est.finish_at)} 完成`;
  return (
    <Tooltip
      content={
        <div className="flex max-w-[300px] flex-col gap-1 py-0.5">
          <div className="font-medium text-ink">{head}</div>
          {!est.offline && guardReasons.length > 0 && <div className="text-warn">{guardReasons.join("；")}</div>}
          <div className="num mt-0.5 grid grid-cols-2 gap-x-4 border-t border-edge pt-1.5 text-ink-3">
            <span>准备</span><span className="text-right">{fmtDur(parts.prep, true)}</span>
            {parts.load > 0 && <><span>加载模型</span><span className="text-right">{fmtDur(parts.load, true)}</span></>}
            <span>采样 {e.derived.steps} 步 × {e.step_s.toFixed(1)} 秒</span><span className="text-right">{fmtDur(parts.sample, true)}</span>
            <span>解码 + 保存</span><span className="text-right">{fmtDur(parts.decode + parts.save, true)}</span>
          </div>
          {cloud && !!est.cost && (
            <div className="text-ink-3">
              约 {fmtYuan(est.cost)}：按 {fmtYuan(est.price)}/小时 折算。云端按开机时长计费，空闲时也在计费。
            </div>
          )}
          {e.why.length > 0 && <div className="text-warn">{e.why.join("；")}</div>}
          {e.samples > 0 && <div className="text-[11px] text-ink-4">按{who} {e.samples} 条同类任务的真实耗时估算</div>}
        </div>
      }
    >
      <div className={cn("flex h-8 shrink-0 cursor-default items-center gap-1.5 whitespace-nowrap px-1 text-[13px]", est.blocked || est.offline ? "text-warn" : "text-ink-3")}>
        {est.offline ? <CloudOff className="size-4" /> : est.blocked ? <ShieldAlert className="size-4" /> : <Clock className="size-4 text-ink-4" />}
        <span className="num">{fmtRange(e.p10, e.p90)}</span>
        {cloud && !!est.cost && <span className="num hidden text-ink-4 @md:inline">· {fmtYuan(est.cost)}</span>}
        {e.why.length > 0 && !est.blocked && !est.offline && <span className="size-1.5 rounded-full bg-warn" />}
      </div>
    </Tooltip>
  );
}
