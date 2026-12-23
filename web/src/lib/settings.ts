import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { get, put } from "./api";

export type Settings = {
  comfy: { url: string; root: string; python: string; main_dir: string; flags: string[]; preview: boolean; required_flags: string[] };
  library: { roots: string[]; scan_interval_s: number; trash_roots: string[] };
  defaults: {
    mode: "ref2va" | "t2v" | "i2v";
    seconds: number;
    aspect: string;
    megapixels: number;
    steps: number;
    attention: "dense" | "int8" | "int8_sparse";
    attention_t2v: "dense" | "int8" | "int8_sparse";
    sampler: string;
    scheduler: string;
    ref_image_size: string;
    seed_policy: "random" | "fixed";
    seed: number;
    count: number;
    turbo: boolean;
  };
  guard: {
    enabled: boolean;
    game_processes: string[];
    detect_fullscreen: boolean;
    detect_gpu_3d: boolean;
    gpu_3d_threshold: number;
    min_commit_gb: number;
    min_commit_warm_gb: number;
    min_vram_gb: number;
    emergency_enabled: boolean;
    emergency_commit_gb: number;
    emergency_seconds: number;
    cooldown_s: number;
    cancel_on_game: boolean;
    schedule: { enabled: boolean; start: string; end: string };
    start_at: number | null;
    free_vram_idle_min: number;
  };
  notify: { desktop: boolean; sound: boolean; title_progress: boolean };
  lan: { enabled: boolean; code_set: boolean };
  ui: { motion: string; density: string };
  exit: { handoff_default: string };
  compute?: { default: string; idle_remind_min: number };
};

export function useSettings() {
  return useQuery({ queryKey: ["settings"], queryFn: () => get<Settings>("/api/settings"), staleTime: 30_000 });
}

type DeepPartial<T> = { [K in keyof T]?: T[K] extends object ? (T[K] extends unknown[] ? T[K] : DeepPartial<T[K]>) : T[K] };

export function useSaveSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (patch: DeepPartial<Settings>) => put<Settings>("/api/settings", patch),
    onSuccess: (data) => {
      qc.setQueryData(["settings"], data);
    },
    onError: (e: Error) => toast.error(e.message),
  });
}
