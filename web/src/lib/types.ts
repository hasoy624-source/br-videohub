export type Mode = "ref2va" | "t2v" | "i2v";
export type Attention = "dense" | "int8" | "int8_sparse";

export type Asset = {
  id: string;
  sha256: string;
  kind: "image" | "audio" | "video";
  ext: string;
  size: number;
  width?: number | null;
  height?: number | null;
  duration?: number | null;
  name: string;
  url: string;
  thumb: string;
  tags: string[];
  created_at: number;
  projects?: { project_id: string; project_name: string; role: string; display_name?: string | null }[];
  used_in_shots?: number;
};

export type RefItem = { asset_id: string; kind: "image" | "audio" | "video"; asset?: Asset };

export type Spec = {
  mode: Mode;
  prompt: string;
  seconds: number;
  aspect: string;
  megapixels: number;
  steps: number;
  attention: Attention;
  turbo: boolean;
  sampler: string;
  scheduler: string;
  seed?: number;
  ref_image_size?: string;
  refs: RefItem[];
};

export type Warning = { code: string; level: "info" | "warn" | "block"; text: string };

export type Estimate = {
  p50: number;
  p10: number;
  p90: number;
  step_s: number;
  parts: { prep: number; load: number; sample: number; decode: number; save: number };
  family: string;
  kappa: number;
  samples: number;
  derived: { frames: number; width: number; height: number; tokens: number; steps: number; family: string; seconds_actual: number };
  cold_unet: boolean;
  why: string[];
  backend?: string;
};

export type EstimateResp =
  | { ok: false; error: string; warnings: Warning[] }
  | { ok: true; estimate: Estimate; ahead: number; start_at: number; finish_at: number; total_s: number; warnings: Warning[]; blocked: boolean; blocked_reasons: string[]; offline?: boolean; backend?: string; price?: number; cost?: number };

export type JobError = { kind: string; title: string; hint?: string; message?: string; node?: string };

export type Job = {
  id: string;
  title: string;
  mode: Mode;
  state: string;
  hold: boolean;
  priority: number;
  attempt: number;
  prompt_id?: string | null;
  project_id?: string | null;
  episode_id?: string | null;
  shot_id?: string | null;
  created_at: number;
  queued_at?: number | null;
  submitted_at?: number | null;
  started_at?: number | null;
  first_step_at?: number | null;
  sampling_end_at?: number | null;
  finished_at?: number | null;
  steps_total?: number | null;
  steps_done?: number;
  output_video_id?: string | null;
  poster?: string;
  spec?: Spec;
  derived?: Estimate["derived"] & { unet?: string; attention?: string; turbo?: boolean };
  eta?: Estimate;
  error?: JobError | null;
  resources?: Resources | null;
  phases?: Record<string, number> | null;
  step_times?: number[] | null;
  warnings?: Warning[] | null;
  terminal?: boolean;
  backend?: string;
};

export type Resources = {
  samples: number;
  peak_vram: number;
  peak_comfy_vram?: number;
  peak_comfy_shared?: number;
  min_commit_avail?: number | null;
  min_ram_avail?: number | null;
  gpu_util_avg: number | null;
  gpu_util_max: number;
  cpu_avg?: number | null;
  max_temp: number;
  energy_wh: number | null;
  machine?: string;          // cloud runs: which machine the figures come from
};

export type VideoItem = {
  id: string;
  name: string;
  path: string;
  folder: string;
  source: string;
  job_id?: string | null;
  project_id?: string | null;
  project_name?: string | null;
  shot_id?: string | null;
  size: number;
  mtime: number;
  duration: number;
  width: number;
  height: number;
  fps: number;
  frames: number;
  mode?: Mode | null;
  prompt_text?: string | null;
  prompt_excerpt?: string | null;
  params: Record<string, any>;
  run_seconds?: number | null;
  run_exact?: number;
  finished_at?: number | null;
  rating: number;
  status: "pending" | "adopted" | "rejected";
  favorite: number;
  title?: string | null;
  note: string;
  tags: string[];
  missing: number;
  poster_url?: string | null;
  sprite_url?: string | null;
  sprite_cols?: number | null;
  sprite_rows?: number | null;
  sprite_n?: number | null;
  file_url: string;
  analysis_state: string;
  cuts?: number[] | null;
};

export const ASPECTS: { value: string; short: string; w: number; h: number }[] = [
  { value: "16:9 (Widescreen)", short: "16:9", w: 16, h: 9 },
  { value: "9:16 (Portrait Widescreen)", short: "9:16", w: 9, h: 16 },
  { value: "1:1 (Square)", short: "1:1", w: 1, h: 1 },
  { value: "4:3 (Standard)", short: "4:3", w: 4, h: 3 },
  { value: "3:4 (Portrait Standard)", short: "3:4", w: 3, h: 4 },
  { value: "3:2 (Photo)", short: "3:2", w: 3, h: 2 },
  { value: "2:3 (Portrait Photo)", short: "2:3", w: 2, h: 3 },
  { value: "21:9 (Ultrawide)", short: "21:9", w: 21, h: 9 },
];

export const MODE_LABEL: Record<Mode, string> = { ref2va: "参考生视频", t2v: "文生视频", i2v: "图生视频" };
export const ATT_LABEL: Record<string, string> = { dense: "原始", int8: "INT8", int8_sparse: "INT8+稀疏" };

export function framesFor(seconds: number) {
  const a = Math.round(seconds * 24);
  const base = Math.max(5, a);
  return base + ((5 - (base % 17)) % 17);
}

export function resolutionFor(aspect: string, mp: number, multiple = 32): [number, number] {
  const a = ASPECTS.find((x) => x.value === aspect) ?? ASPECTS[0];
  const total = mp * 1024 * 1024;
  const scale = Math.sqrt(total / (a.w * a.h));
  const round = (v: number) => {
    // Python's round(): banker's rounding
    const f = Math.floor(v);
    const diff = v - f;
    if (diff > 0.5) return f + 1;
    if (diff < 0.5) return f;
    return f % 2 === 0 ? f : f + 1;
  };
  return [round((a.w * scale) / multiple) * multiple, round((a.h * scale) / multiple) * multiple];
}

export const STATE_LABEL: Record<string, string> = {
  queued: "排队中",
  preparing: "准备中",
  submitting: "提交中",
  submitted: "等待 ComfyUI",
  running: "生成中",
  cancelling: "取消中",
  finalizing: "收尾中",
  succeeded: "已完成",
  failed: "失败",
  cancelled: "已取消",
  lost: "丢失",
};

/** Video providers publish states, not ComfyUI sampler steps. */
export const VIDEO_STAGES = [
  { key: "submitting", label: "提交中" },
  { key: "submitted", label: "平台排队中" },
  { key: "running", label: "生成中" },
  { key: "finalizing", label: "取回成片" },
];

export function jobLabel(job: { state: string; backend?: string }) {
  const stage = job.backend === "video-api" && VIDEO_STAGES.find(s => s.key === job.state);
  return stage ? stage.label : STATE_LABEL[job.state] ?? job.state;
}
