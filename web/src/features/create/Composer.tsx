import { ApiAdvanced, ApiChip, ApiCost, useVideo } from "./ApiChip";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { ArrowUp, Braces, Eraser, ImageOff, Loader2, MoreHorizontal } from "lucide-react";
import { toast } from "sonner";
import { api, ApiError } from "@/lib/api";
import { useComposer, SKELETON } from "@/stores/composer";
import { useSettings } from "@/lib/settings";
import { Button } from "@/components/ui/button";
import { Menu, Tooltip } from "@/components/ui/overlay";
import { confirm } from "@/components/ui/confirm";
import { fmtTime } from "@/lib/format";
import type { Job, Spec } from "@/lib/types";
import { RefTray, uploadFiles } from "./RefTray";
import { AdvancedChip, CountChip, ModeChip, SettingsChip, TargetTag } from "./ParamPills";
import { PromptEditor, type PromptEditorHandle } from "./PromptEditor";
import { EtaBadge, useEstimate } from "./EtaBadge";
import { MachineChip } from "./MachineChip";
import { useCompute } from "@/lib/compute";
import { LintStrip, lintVisible, useLint } from "./LintStrip";
import { cn } from "@/lib/cn";

export function useSpec(): Spec {
  const c = useComposer();
  return useMemo(
    () => ({
      mode: c.mode,
      prompt: c.prompt,
      seconds: c.seconds,
      aspect: c.aspect,
      megapixels: c.megapixels,
      steps: c.steps,
      attention: c.attention,
      turbo: c.turbo,
      sampler: c.sampler,
      scheduler: c.scheduler,
      seed: c.seedPolicy === "fixed" ? c.seed : undefined,
      refs: c.mode === "t2v" ? [] : c.tray.map((t) => ({ asset_id: t.asset.id, kind: t.kind })),
    }),
    [c.mode, c.prompt, c.seconds, c.aspect, c.megapixels, c.steps, c.attention, c.turbo, c.sampler, c.scheduler, c.seedPolicy, c.seed, c.tray],
  );
}

const PLACEHOLDER: Record<string, string> = {
  ref2va: "描述你想要的画面，或者粘贴六段式提示词…",
  t2v: "描述画面、镜头和声音…",
  i2v: "描述从首帧开始发生什么…",
};

/**
 * One box, three rows: references, the prompt, and a single row of controls
 * (mode · ratio/quality/length · count · advanced … estimate · 生成).
 */
export function Composer() {
  const c = useComposer();
  const settings = useSettings().data;
  const spec = useSpec();
  const nav = useNavigate();
  const editor = useRef<PromptEditorHandle>(null);
  const [busy, setBusy] = useState(false);
  const compute = useCompute();
  const machine = compute?.backends.find((b) => b.id === compute.default);
  const remote=machine?.kind==="api";
  const v=useVideo(remote,c.seconds,c.aspect,c.count);
  const estimate=useEstimate(remote?null:spec,c.count,machine?.id);
  const est=remote?null:estimate;
  const nImages = c.tray.filter((t) => t.kind === "image").length;
  const nAudio = c.tray.filter((t) => t.kind === "audio").length;
  const lint = useLint(c.prompt, remote ? v.spec.duration ?? c.seconds : c.seconds, c.mode === "ref2va" ? nImages : 0, c.mode === "ref2va" ? nAudio : 0);

  // first run: take defaults from settings
  useEffect(() => {
    if (c.initialized || !settings) return;
    const d = settings.defaults;
    c.set({ mode: d.mode, seconds: d.seconds, aspect: d.aspect, megapixels: d.megapixels, steps: d.steps, attention: d.mode === "ref2va" ? d.attention : d.attention_t2v, scheduler: d.scheduler, sampler: d.sampler, seedPolicy: d.seed_policy, seed: d.seed, initialized: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [settings]);

  // paste images anywhere on the page
  useEffect(() => {
    const onPaste = async (e: ClipboardEvent) => {
      const files = Array.from(e.clipboardData?.files ?? []).filter((f) => f.type.startsWith("image/") || f.type.startsWith("audio/") || (remote && c.mode === "ref2va" && f.type.startsWith("video/")));
      if (!files.length || c.mode === "t2v") return;
      e.preventDefault();
      try {
        c.addAssets(await uploadFiles(files, c.target.project_id));
        toast.success(`已加入 ${files.length} 个参考`);
      } catch (err) {
        toast.error((err as Error).message);
      }
    };
    window.addEventListener("paste", onPaste);
    return () => window.removeEventListener("paste", onPaste);
  }, [c, remote]);

  const submit = async (force = false) => {
    if (busy || (remote && (!v.m || !v.r))) return;
    if (!c.prompt.trim()) {
      toast.error("先写提示词");
      editor.current?.focus();
      return;
    }
    if (c.mode === "i2v" && nImages === 0) {
      toast.error("图生视频需要一张首帧图");
      return;
    }
    setBusy(true);
    try {
      const r = await api<{ jobs: Job[] }>("/api/jobs", {
        method: "POST",
        body: { spec:remote?{...spec,video_api:v.spec}:spec, count: c.count, seed_policy: c.seedPolicy, target: c.target.project_id ? { project_id: c.target.project_id, episode_id: c.target.episode_id, shot_id: c.target.shot_id } : null, force, backend: machine?.id },
      });
      const finish = est?.ok ? est.finish_at : null;
      const where = machine && compute && compute.backends.length > 1 ? `（${machine.name}）` : "";
      toast.success(`已加入队列${where}${r.jobs.length > 1 ? ` · ${r.jobs.length} 条` : ""}`, {
        description: est?.ok && est.offline ? `${machine?.name ?? "云端"}还没连上，连上后开始` : finish ? `预计 ${fmtTime(finish)} 完成` : undefined,
        action: { label: "去任务页", onClick: () => nav("/tasks") },
      });
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        const blocks = ((e.data as { blocks?: { text: string }[] })?.blocks ?? []).map((b) => b.text);
        const ok = await confirm({
          title: "提交前请确认",
          description: (
            <div className="flex flex-col gap-2">
              {blocks.map((b, i) => (
                <div key={i} className="rounded-[10px] bg-bad-soft px-3 py-2 text-bad">{b}</div>
              ))}
              <div className="text-ink-3">请核对以上参数，再确认是否继续生成。</div>
            </div>
          ),
          confirmText: "仍然生成",
          danger: true,
        });
        if (ok) {
          setBusy(false);
          return submit(true);
        }
      } else toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const insertSkeleton = async () => {
    if (c.prompt.trim() && !(await confirm({ title: "用六段式骨架替换当前提示词？", confirmText: "替换" }))) return;
    c.set({ prompt: SKELETON });
  };

  return (
    <div className="@container relative rounded-[20px] border border-edge-2 bg-surface shadow-[var(--shadow-card)] transition-[border-color,box-shadow] duration-200 focus-within:border-lime-line/50 focus-within:shadow-[0_0_0_4px_rgb(204_255_0/0.05),var(--shadow-card)]">
      <div className="px-4 pt-4">
        {c.mode !== "t2v" && (
          <div className="mb-3 pr-10">
            <RefTray mode={c.mode} onInsert={(tag) => editor.current?.insert(tag)} />
          </div>
        )}
        <div className={cn(c.mode === "t2v" && "pr-10")}>
          <PromptEditor ref={editor} value={c.prompt} onChange={(v) => c.set({ prompt: v })} onSubmit={() => submit()} placeholder={PLACEHOLDER[c.mode]} minHeight={c.mode === "t2v" ? 120 : 88} />
        </div>
        {lintVisible(lint) && (
          <div className="mt-2">
            <LintStrip lint={lint} />
          </div>
        )}
      </div>

      <div className="absolute right-3 top-3">
        <Menu
          trigger={
            <button type="button" className="flex size-7 items-center justify-center rounded-[8px] text-ink-4 transition-colors hover:bg-white/[0.06] hover:text-ink-2 data-[state=open]:bg-white/[0.08] data-[state=open]:text-ink" aria-label="更多操作">
              <MoreHorizontal className="size-4" />
            </button>
          }
          items={[
            ...(c.mode === "ref2va" ? [{ label: "插入六段式骨架", icon: <Braces />, onSelect: insertSkeleton }] : []),
            { label: "清空提示词", icon: <Eraser />, disabled: !c.prompt, onSelect: () => c.set({ prompt: "" }) },
            ...(c.mode !== "t2v" ? [{ label: "清空参考", icon: <ImageOff />, disabled: !c.tray.length, onSelect: () => c.set({ tray: [] }) }] : []),
          ]}
        />
      </div>

      {/* wide box: one row. narrow box (phone, tablet): chips get their own row, estimate + 生成 go underneath on the right */}
      <div className="mt-2 flex flex-wrap items-center gap-2 px-2.5 pb-2.5">
        <div className="flex min-w-0 flex-1 basis-full items-center gap-0.5 overflow-x-auto [scrollbar-width:none] @2xl:basis-0 [&::-webkit-scrollbar]:hidden">
          <ModeChip />
          {remote?<ApiChip v={v}/>:<SettingsChip />}
          <CountChip api={remote} />
          <AdvancedChip api={remote ? <ApiAdvanced v={v} /> : undefined} />
          <TargetTag />
        </div>
        <div className="ml-auto flex shrink-0 items-center gap-1">
          <MachineChip />
          {remote ? <ApiCost v={v} /> : <EtaBadge est={est} machine={machine} />}
          <Tooltip content="生成" shortcut="Ctrl Enter">
            <Button variant="primary" className="shrink-0 px-4" onClick={() => submit()} disabled={busy || (remote && (!v.m || !v.r))} icon={busy ? <Loader2 className="size-4 animate-spin" /> : <ArrowUp className="size-4" strokeWidth={2.6} />}>
              生成
            </Button>
          </Tooltip>
        </div>
      </div>
    </div>
  );
}
