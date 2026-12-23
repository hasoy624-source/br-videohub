// Live state pushed over the websocket: ComfyUI status, queue snapshot, per-job progress.
import { create } from "zustand";
import { rt } from "@/lib/ws";
import { queryClient } from "@/lib/query";

export type ExternalJob = {
  prompt_id: string;
  number: number;
  running: boolean;
  mode?: string | null;
  title?: string;
  frames?: number | null;
  steps?: number | null;
  eta_s?: number | null;
  elapsed_s?: number | null;
  step?: number | null;
  steps_total?: number | null;
};

export type ComfyStatus = {
  state: "offline" | "starting" | "online" | "busy" | "stopping" | "demo";
  url: string;
  pid?: number | null;
  install?: string | null;
  install_ok?: boolean;
  version?: string | null;
  missing_flags?: string[];
  queue_remaining: number;
  running?: { prompt_id: string; ours: boolean; job_id?: string | null } | null;
  external: ExternalJob[];
  vram_free?: number | null;
  vram_total?: number | null;
  message?: string | null;
  can_control?: boolean;
  log_tail_ok?: boolean;
  log_mode?: string | null;
  demo?: boolean;
};

export type JobProgress = {
  id: string;
  state: string;
  phase: string;
  phase_text: string;
  step: number;
  steps: number;
  pct: number;
  eta_s: number | null;
  eta_lo: number | null;
  eta_hi: number | null;
  finish_at: number | null;
  elapsed_s: number;
  since_submit_s?: number;
  step_s_est: number | null;
  step_s_last: number | null;
  step_times: number[];
  warnings: { level: string; code: string; text: string }[];
  preview_rev: number;
  phases: { key: string; label: string; state: "pending" | "active" | "done" | "skipped"; seconds?: number | null }[];
};

export type QueueItem = {
  id: string;
  title: string;
  state: string;
  mode: string;
  hold: boolean;
  priority: number;
  eta_start: number | null;
  eta_finish: number | null;
  eta_s: number | null;
  eta_lo?: number | null;
  eta_hi?: number | null;
  family?: string;
  model_switch?: boolean;
  project_id?: string | null;
  shot_id?: string | null;
  seconds?: number;
  steps?: number;
  attention?: string;
  turbo?: boolean;
  created_at: number;
  thumb?: string | null;
  backend?: string;
};

export type Lane = { backend: string; finish_at: number | null; queued: number; active: boolean };

export type QueueSnap = {
  paused: boolean;
  guard: { blocked: boolean; reasons: string[]; codes?: string[]; resume_at?: number | null; emergency?: string | null };
  schedule?: { enabled: boolean; start: string; end: string } | null;
  start_at?: number | null;
  items: QueueItem[];
  active: QueueItem | null;
  actives?: QueueItem[];
  lanes?: Lane[];
  counts: { queued: number; active: number; done_today: number; failed_today: number; gpu_s_today: number; cloud_cost_today?: number };
  eta_all_s: number | null;
  finish_all_at: number | null;
};

/* ---- compute: this PC + cloud machines ---- */
export type DeployState = {
  state: "idle" | "running" | "done" | "failed" | "cancelled";
  step?: string;
  msg?: string;
  pct?: number;
  file?: string;
  done?: number;
  total?: number;
  speed?: number;
  error?: string;
  started_at?: number;
  finished_at?: number;
  gpu?: string;
  torch?: string;
};

export type TestResult = {
  ok: boolean;
  at: number;
  error?: string;
  kind?: string;
  ms?: number;
  gpu?: string | null;
  vram_mib?: number | null;
  driver?: string | null;
  python?: string | null;
  root?: string;
  root_exists?: boolean;
  root_writable?: boolean;
  root_mount?: string | null;
  root_avail?: number | null;
  root_on_system_disk?: boolean | null;
  disks?: { target: string; fstype: string; size: number | null; avail: number | null }[];
  deployed?: boolean;
  comfy_up?: boolean;
  setup_running?: boolean;
};

export type Machine = {
  id: string;
  kind: "local" | "ssh" | "url" | "api";
  name: string;
  provider?: string | null;
  provider_label?: string | null;
  console?: string | null;
  host?: string | null;
  port?: number | null;
  user?: string | null;
  root?: string | null;
  has_key?: boolean | null;
  price: number;
  speed: number;
  gpu_name?: string | null;
  gpu?: { name: string; util: number | null; vram_used: number; vram_total: number; temp: number | null; power: number | null; t: number } | null;
  tunnel?: { state: "down" | "connecting" | "up" | "error"; error?: string | null; error_kind?: string | null; since?: number | null; local_port?: number | null } | null;
  comfy: ComfyStatus;
  online: boolean;
  today_s: number;
  today_cost: number;
  test?: TestResult | null;
  deploy: DeployState;
  delete_remote_output: boolean;
  models: string;
  demo: boolean;
};

export type Provider = { label: string; root: string; price: number; speed: number; console: string; user: string; hints: Record<string, string> };

export type ComputeSnap = { default: string; backends: Machine[]; providers: Record<string, Provider>; setup_script: boolean };

type Live = {
  comfy: ComfyStatus | null;
  queue: QueueSnap | null;
  progress: Record<string, JobProgress>;
  compute: ComputeSnap | null;
  deployLog: Record<string, string[]>;
};

export const useLive = create<Live>(() => ({ comfy: null, queue: null, progress: {}, compute: null, deployLog: {} }));

let wired = false;
export function wireLive() {
  if (wired) return;
  wired = true;
  rt.on("comfy.status", (d: ComfyStatus) => useLive.setState({ comfy: d }));
  rt.on("queue.snapshot", (d: QueueSnap) => useLive.setState({ queue: d }));
  rt.on("compute.status", (d: ComputeSnap) => useLive.setState({ compute: d }));
  rt.on("compute.deploy", (d: { id: string; deploy: DeployState; log: string[] }) =>
    useLive.setState((s) => ({
      deployLog: { ...s.deployLog, [d.id]: d.log },
      compute: s.compute ? { ...s.compute, backends: s.compute.backends.map((b) => (b.id === d.id ? { ...b, deploy: d.deploy } : b)) } : s.compute,
    })),
  );
  rt.on("job.progress", (d: JobProgress) =>
    useLive.setState((s) => ({ progress: { ...s.progress, [d.id]: d } })),
  );
  rt.on("job.update", (d: { id: string; state: string; terminal?: boolean }) => {
    queryClient.invalidateQueries({ queryKey: ["jobs"] });
    queryClient.invalidateQueries({ queryKey: ["job", d.id] });
    if (d.terminal) {
      queryClient.invalidateQueries({ queryKey: ["videos"] });
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      queryClient.invalidateQueries({ queryKey: ["project"] });
      useLive.setState((s) => {
        const p = { ...s.progress };
        delete p[d.id];
        return { progress: p };
      });
    }
  });
  rt.on("library.changed", () => {
    queryClient.invalidateQueries({ queryKey: ["videos"] });
    queryClient.invalidateQueries({ queryKey: ["video"] });
  });
}
