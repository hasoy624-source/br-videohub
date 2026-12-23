import {useLive} from "./live";
import { create } from "zustand";
import { persist } from "zustand/middleware";
import { safeStorage } from "./ui";
import type { Asset, Attention, Mode } from "@/lib/types";

export type TrayItem = { asset: Asset; kind: "image" | "audio" | "video" };

export type Target = { project_id?: string | null; episode_id?: string | null; shot_id?: string | null; label?: string | null };

export type ComposerState = {
  mode: Mode;
  prompt: string;
  tray: TrayItem[];
  seconds: number;
  aspect: string;
  megapixels: number;
  steps: number;
  attention: Attention;
  turbo: boolean;
  scheduler: string;
  sampler: string;
  seedPolicy: "random" | "fixed";
  seed: number;
  count: number;
  target: Target;
  initialized: boolean;
  set: (p: Partial<ComposerState>) => void;
  addAssets: (assets: Asset[]) => void;
  removeAt: (i: number) => void;
  move: (from: number, to: number) => void;
  clearDraft: () => void;
};

export const useComposer = create<ComposerState>()(
  persist(
    (set, get) => ({
      mode: "ref2va",
      prompt: "",
      tray: [],
      seconds: 10,
      aspect: "16:9 (Widescreen)",
      megapixels: 0.4,
      steps: 20,
      attention: "int8",
      turbo: false,
      scheduler: "simple",
      sampler: "res_multistep",
      seedPolicy: "random",
      seed: 20261114,
      count: 1,
      target: {},
      initialized: false,
      set: (p) => set(p),
      addAssets: (assets) => {
        const cur = get().tray;
        const next = [...cur];
        for (const a of assets) {
          const api=useLive.getState().compute?.default==="video-api";
          if (!api&&a.kind==="video")continue;
          if (next.some((t) => t.asset.id === a.id)) continue;
          const imgs = next.filter((t) => t.kind === "image").length;
          const auds = next.filter((t) => t.kind === "audio").length;
          if (a.kind === "image" && imgs >= (api?50:9)) continue;
          if (a.kind === "audio" && auds >= (api?10:3)) continue;
          next.push({ asset: a, kind: a.kind });
        }
        set({ tray: next });
      },
      removeAt: (i) => set({ tray: get().tray.filter((_, j) => j !== i) }),
      move: (from, to) => {
        const t = [...get().tray];
        const [x] = t.splice(from, 1);
        t.splice(to, 0, x);
        set({ tray: t });
      },
      clearDraft: () => set({ prompt: "", tray: [], target: {} }),
    }),
    { name: "h3wb-composer", storage: safeStorage, version: 1 },
  ),
);

export function labelsOf(tray: TrayItem[]): string[] {
  let img = 0;
  let aud = 0,vid=0;
  return tray.map((t) => (t.kind === "image" ? `图${++img}` : t.kind==="video"?`视${++vid}`:`音${++aud}`));
}

export const SKELETON = `subject_definitions:
<Subject 1> is the woman in <Picture 1>, in her mid-twenties, with long black hair; she wears the outfit shown in <Picture 1>.
summary:
[reference generation] <Subject 1> ... (one paragraph: who, where, what happens).
retention_analysis:
<Subject 1> (appears in [Shot 1], [Shot 2]): fully_preserved - face, hair and outfit match <Picture 1>.
detailed_description:
Realistic live-action cinematic look, soft natural light, shallow depth of field. [Shot 1] Medium shot: <Subject 1> (S1) ... At about 1.0 seconds she says <d>[Chinese] 台词写在这里。</d>
[Shot 2] At 00:05.000, the camera cuts to a close-up of <Subject 1> ...
overall_soundscape:
Quiet room tone with soft rain outside the window.
non_diegetic_music:
N/A
`;
