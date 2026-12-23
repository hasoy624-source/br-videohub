import { create } from "zustand";
import { rt } from "@/lib/ws";

export type GpuSample = {
  name?: string;
  util: number;
  mem_util?: number;
  vram_used: number;
  vram_total: number;
  temp: number;
  power?: number;
  power_limit?: number;
  fan?: number | null;
  clock_sm?: number;
  clock_mem?: number;
  throttle?: string[];
  energy_wh?: number;
};

export type SysSample = {
  ts: number;
  cpu: number;
  cores: number[];
  cpu_freq?: number;
  ram_used: number;
  ram_total: number;
  commit_used: number;
  commit_limit: number;
  gpu?: GpuSample | null;
  vram_split?: { comfy: number; other: number; free: number; comfy_shared?: number; total: number } | null;
  comfy_proc?: { pid: number; cpu: number; private: number; rss: number } | null;
  disks?: Record<string, { r: number; w: number }>;
};

export const HIST_MAX = 3600;
/** Mutable ring buffer outside React; charts read it on demand. */
export const sysHistory: SysSample[] = [];

type S = {
  latest: SysSample | null;
  version: number;
};

export const useSys = create<S>(() => ({ latest: null, version: 0 }));

let wired = false;
export function wireSys() {
  if (wired) return;
  wired = true;
  rt.on("sys.snapshot", (d: { samples: SysSample[] }) => {
    sysHistory.length = 0;
    sysHistory.push(...(d.samples ?? []).slice(-HIST_MAX));
    useSys.setState((s) => ({ latest: sysHistory[sysHistory.length - 1] ?? null, version: s.version + 1 }));
  });
  rt.on("sys.sample", (d: SysSample) => {
    const last = sysHistory[sysHistory.length - 1];
    if (last && d.ts <= last.ts) return;
    sysHistory.push(d);
    if (sysHistory.length > HIST_MAX) sysHistory.splice(0, sysHistory.length - HIST_MAX);
    useSys.setState((s) => ({ latest: d, version: s.version + 1 }));
  });
}

export function series(pick: (s: SysSample) => number | null | undefined, seconds = 60): number[] {
  const out: number[] = [];
  const start = Math.max(0, sysHistory.length - seconds);
  for (let i = start; i < sysHistory.length; i++) {
    const v = pick(sysHistory[i]);
    out.push(v == null || !isFinite(v) ? 0 : v);
  }
  return out;
}

export function level(v: number, warn: number, bad: number): "ok" | "warn" | "bad" {
  return v >= bad ? "bad" : v >= warn ? "warn" : "ok";
}
