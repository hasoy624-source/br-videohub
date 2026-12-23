// Compute machines (this PC + cloud machines): one status vocabulary for every place that shows them.
import { toast } from "sonner";
import { useLive, type ComputeSnap, type Machine } from "@/stores/live";
import { put } from "@/lib/api";

type Tone = "neutral" | "lime" | "ok" | "warn" | "bad" | "info";
export type MachineState = { tone: Tone; text: string; short: string; pulse?: boolean };

/** The status a person cares about: can I send a job there right now? */
export function machineState(m: Machine): MachineState {
  if(m.kind==="api")return m.demo?{tone:"info",text:"演示 · 不扣费",short:"演示"}:m.online?{tone:"ok",text:"接口已配置",short:"已配置"}:{tone:"neutral",text:"请到设置连接接口",short:"未配置"};
  const c = m.comfy?.state ?? "offline";
  if (m.kind === "local") {
    return (
      {
        offline: { tone: "bad", text: "ComfyUI 离线", short: "离线" },
        starting: { tone: "warn", text: "ComfyUI 启动中", short: "启动中", pulse: true },
        stopping: { tone: "warn", text: "ComfyUI 停止中", short: "停止中" },
        online: { tone: "ok", text: "就绪", short: "就绪" },
        busy: { tone: "lime", text: "运行中", short: "运行中", pulse: true },
        demo: { tone: "info", text: "演示", short: "演示" },
      } as Record<string, MachineState>
    )[c] ?? { tone: "neutral", text: c, short: c };
  }
  if (m.kind === "ssh") {
    const t = m.tunnel?.state ?? "down";
    if (t === "error") return { tone: "bad", text: m.tunnel?.error || "连接出错", short: "出错" };
    if (t === "connecting") return { tone: "warn", text: "正在连接…", short: "连接中", pulse: true };
    if (t === "down") return m.tunnel?.error ? { tone: "warn", text: m.tunnel.error, short: "断开" } : { tone: "neutral", text: "未连接", short: "未连接" };
  }
  // tunnel up (or the demo cloud): what its ComfyUI says
  if (c === "busy") return { tone: "lime", text: "运行中", short: "运行中", pulse: true };
  if (c === "online" || c === "demo") return { tone: "ok", text: m.kind === "url" ? "就绪（模拟）" : "已连接 · 就绪", short: "就绪" };
  if (c === "starting") return { tone: "warn", text: "云端 ComfyUI 启动中", short: "启动中", pulse: true };
  if (c === "stopping") return { tone: "warn", text: "云端 ComfyUI 停止中", short: "停止中" };
  return { tone: "warn", text: "已连接，但云端 ComfyUI 没在运行", short: "ComfyUI 未启动" };
}

export function isCloud(m: Machine | undefined | null): boolean {
  return !!m && m.kind !== "local";
}

/** Short GPU name: "RTX 4090 24GB" instead of "NVIDIA GeForce RTX 4090". */
export function gpuShort(m: Machine | undefined | null): string | null {
  const n = m?.gpu?.name || m?.gpu_name;
  return n ? n.replace("NVIDIA ", "").replace("GeForce ", "") : null;
}

export function fmtYuan(v: number | null | undefined): string {
  if (v == null) return "—";
  return v < 0.1 && v > 0 ? `¥${v.toFixed(2)}` : `¥${v.toFixed(v >= 100 ? 0 : 2)}`;
}

export function useCompute(): ComputeSnap | null {
  return useLive((s) => s.compute);
}

export function useMachine(id: string | null | undefined): Machine | undefined {
  return useLive((s) => s.compute?.backends.find((b) => b.id === (id || "local")));
}

/** "本机" / "BitaHub" / an id that is gone. */
export function machineName(snap: ComputeSnap | null | undefined, id: string | null | undefined): string {
  const bid = id || "local";
  return snap?.backends.find((b) => b.id === bid)?.name ?? (bid === "local" ? "本机" : bid);
}

/** The machine the composer sends to; it is also the default for batch runs and "同参数再来". */
export async function setDefaultMachine(id: string) {
  const prev = useLive.getState().compute;
  if (prev) useLive.setState({ compute: { ...prev, default: id } });
  try {
    await put("/api/compute/default", { backend: id });
  } catch (e) {
    if (prev) useLive.setState({ compute: prev });
    toast.error((e as Error).message);
  }
}
