import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Dialog as D } from "radix-ui";
import { AnimatePresence, motion } from "motion/react";
import { AudioLines, Check, ImagePlus, Loader2, Play, Plus, Sparkles, Trash2, TriangleAlert, Wand2, X } from "lucide-react";
import { toast } from "sonner";
import { ApiError, api, del, get, patch, post } from "@/lib/api";
import { useLive } from "@/stores/live";
import { useComposer } from "@/stores/composer";
import { Button, IconButton } from "@/components/ui/button";
import { Badge, ProgressRing } from "@/components/ui/feedback";
import { Input } from "@/components/ui/controls";
import { Popover } from "@/components/ui/overlay";
import { confirm } from "@/components/ui/confirm";
import { Stars } from "@/components/media/VideoCard";
import { PromptEditor, type PromptEditorHandle } from "@/features/create/PromptEditor";
import { uploadFiles } from "@/features/create/RefTray";
import { fmtClock, fmtTime } from "@/lib/format";
import type { Asset } from "@/lib/types";
import { cn } from "@/lib/cn";

export type Shot = {
  id: string;
  project_id: string;
  episode_id: string | null;
  code: string;
  title: string;
  prompt: string;
  seconds: number;
  mode: string;
  spec: Record<string, any>;
  refs: { asset_id: string; kind: "image" | "audio"; asset: Asset | null }[];
  takes: { id: string; name: string; duration: number; rating: number; status: string; favorite: number; poster_url: string; seed?: number; finished_at?: number; mtime: number; run_seconds?: number }[];
  status: "empty" | "queued" | "running" | "review" | "picked" | "failed";
  active_jobs: string[];
  picked_video_id: string | null;
  source_changed?: boolean | null;
  notes?: string;
};

function AssetPicker({ projectId, onPick }: { projectId: string; onPick: (a: Asset) => void }) {
  const list = useQuery({ queryKey: ["assets", "project", projectId], queryFn: () => get<{ items: Asset[] }>(`/api/assets?limit=200`) });
  return (
    <div className="grid max-h-[300px] w-[340px] grid-cols-5 gap-1.5 overflow-y-auto">
      {(list.data?.items ?? []).filter((a) => a.kind !== "video").map((a) => (
        <button key={a.id} onClick={() => onPick(a)} className="relative aspect-square overflow-hidden rounded-[8px] border border-edge bg-sunken hover:border-lime-line" title={a.name}>
          {a.kind === "image" ? <img src={a.thumb} alt="" className="size-full object-cover" loading="lazy" /> : <div className="flex size-full items-center justify-center text-info"><AudioLines className="size-4" /></div>}
        </button>
      ))}
    </div>
  );
}

export function ShotDrawer({ shotId, onClose }: { shotId: string | null; onClose: () => void }) {
  const qc = useQueryClient();
  const nav = useNavigate();
  const composer = useComposer();
  const progress = useLive((s) => s.progress);
  const q = useQuery({ queryKey: ["shot", shotId], queryFn: () => get<Shot>(`/api/shots/${shotId}`), enabled: !!shotId, refetchInterval: 5000 });
  const s = q.data;
  const [prompt, setPrompt] = useState("");
  const [title, setTitle] = useState("");
  const [seconds, setSeconds] = useState(10);
  const [busy, setBusy] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const editor = useRef<PromptEditorHandle>(null);
  useEffect(() => {
    if (s) {
      setPrompt(s.prompt);
      setTitle(s.title);
      setSeconds(s.seconds);
    }
  }, [s?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["shot", shotId] });
    qc.invalidateQueries({ queryKey: ["project"] });
  };
  const save = async (p: Record<string, unknown>) => {
    if (!s) return;
    try {
      await patch(`/api/shots/${s.id}`, p);
      refresh();
    } catch (e) {
      toast.error((e as Error).message);
    }
  };
  const setRefs = (refs: { asset_id: string; kind: string }[]) => save({ refs });
  const addAssets = (assets: Asset[]) => {
    if (!s) return;
    const cur = s.refs.map((r) => ({ asset_id: r.asset_id, kind: r.kind }));
    for (const a of assets) if (!cur.some((c) => c.asset_id === a.id) && (a.kind === "image" || a.kind === "audio")) cur.push({ asset_id: a.id, kind: a.kind });
    setRefs(cur);
  };
  const generate = async (count: number, force = false) => {
    if (!s) return;
    if (prompt !== s.prompt || seconds !== s.seconds || title !== s.title) await save({ prompt, seconds, title });
    setBusy(true);
    try {
      await api(`/api/shots/${s.id}/generate`, { method: "POST", body: { count, force } });
      toast.success(`已加入队列（${count} 条）`);
      refresh();
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        const blocks = ((e.data as { blocks?: { text: string }[] })?.blocks ?? []).map((b) => b.text).join("\n");
        if (await confirm({ title: "提交前请确认", description: blocks, confirmText: "仍然生成", danger: true })) {
          setBusy(false);
          return generate(count, true);
        }
      } else toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const pick = async (vid: string | null) => {
    if (!s) return;
    await post(`/api/shots/${s.id}/pick`, { video_id: vid });
    toast.success(vid ? "已采用这个版本" : "已取消采用");
    refresh();
  };
  const toComposer = () => {
    if (!s) return;
    composer.set({ mode: s.mode as "ref2va", prompt, seconds, tray: s.refs.filter((r) => r.asset).map((r) => ({ asset: r.asset!, kind: r.kind })), target: { project_id: s.project_id, episode_id: s.episode_id, shot_id: s.id, label: `${s.code} ${s.title}` } });
    nav("/");
  };
  let imgN = 0;
  let audN = 0;
  return (
    <D.Root open={!!shotId} onOpenChange={(o) => !o && onClose()}>
      <AnimatePresence>
        {shotId && (
          <D.Portal forceMount>
            <D.Overlay asChild forceMount>
              <motion.div className="fixed inset-0 z-[55] bg-black/50" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} />
            </D.Overlay>
            <D.Content asChild forceMount>
              <motion.div
                className="fixed inset-y-0 right-0 z-[56] flex w-full max-w-[720px] flex-col border-l border-edge-2 bg-surface shadow-[var(--shadow-pop)] outline-none"
                initial={{ x: "100%" }}
                animate={{ x: 0 }}
                exit={{ x: "100%" }}
                transition={{ type: "spring", stiffness: 380, damping: 38 }}
              >
                <D.Title className="sr-only">片段</D.Title>
                <D.Description className="sr-only">编辑片段、生成和选择版本</D.Description>
                {!s ? (
                  <div className="flex flex-1 items-center justify-center"><Loader2 className="size-5 animate-spin text-ink-4" /></div>
                ) : (
                  <>
                    <div className="flex items-center gap-3 border-b border-edge px-5 py-3.5">
                      <Badge tone="lime">{s.code}</Badge>
                      <input value={title} onChange={(e) => setTitle(e.target.value)} onBlur={() => title !== s.title && save({ title })} className="min-w-0 flex-1 bg-transparent text-[16px] font-semibold outline-none" placeholder="片段标题" />
                      <IconButton label="关闭" onClick={onClose}><X className="size-4" /></IconButton>
                    </div>
                    <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
                      {s.source_changed && (
                        <div className="mb-3 flex items-center gap-2 rounded-[10px] bg-warn-soft px-3 py-2 text-[13px] text-warn">
                          <TriangleAlert className="size-4" />源提示词文件被改过了。这里保存的是导入时的版本。
                        </div>
                      )}
                      <div className="mb-2 text-[12px] font-semibold text-ink-3">参考（按顺序对应 &lt;Picture N&gt;）</div>
                      <div className="flex flex-wrap items-center gap-2">
                        {s.refs.map((r, i) => {
                          const label = r.kind === "image" ? `图${++imgN}` : `音${++audN}`;
                          return (
                            <div key={r.asset_id + i} className="group relative size-[64px] overflow-hidden rounded-[10px] border border-edge-2 bg-sunken" title={r.asset?.name}>
                              {r.kind === "image" && r.asset ? <img src={r.asset.thumb} alt="" className="size-full object-cover" /> : <div className="flex size-full items-center justify-center text-info"><AudioLines className="size-5" /></div>}
                              <span className={cn("absolute left-1 top-1 rounded px-1 text-[11px] font-bold", r.kind === "image" ? "bg-lime text-on-lime" : "bg-info text-black")}>{label}</span>
                              <button onClick={() => setRefs(s.refs.filter((_, j) => j !== i).map((x) => ({ asset_id: x.asset_id, kind: x.kind })))} className="absolute right-1 top-1 hidden size-5 items-center justify-center rounded-full bg-black/70 text-white group-hover:flex" aria-label="移除"><X className="size-3" /></button>
                            </div>
                          );
                        })}
                        <input ref={file} type="file" multiple accept="image/*,audio/*" className="hidden" onChange={async (e) => { const f = Array.from(e.target.files ?? []); e.target.value = ""; if (f.length) addAssets(await uploadFiles(f, s.project_id)); }} />
                        <button onClick={() => file.current?.click()} className="flex size-[64px] flex-col items-center justify-center gap-0.5 rounded-[10px] border border-dashed border-edge-3 text-[11px] text-ink-3 hover:border-lime-line hover:text-lime"><ImagePlus className="size-4" />上传</button>
                        <Popover trigger={<button className="flex size-[64px] flex-col items-center justify-center gap-0.5 rounded-[10px] border border-edge-2 text-[11px] text-ink-3 hover:text-ink"><Plus className="size-4" />素材库</button>}>
                          <AssetPicker projectId={s.project_id} onPick={(a) => addAssets([a])} />
                        </Popover>
                      </div>
                      <div className="mb-2 mt-5 flex items-center justify-between">
                        <span className="text-[12px] font-semibold text-ink-3">提示词</span>
                        <span className="flex items-center gap-2 text-[12px] text-ink-4">
                          时长
                          <Input type="number" value={seconds} step={0.5} min={1} max={15} onChange={(e) => setSeconds(Number(e.target.value) || 10)} onBlur={() => seconds !== s.seconds && save({ seconds })} className="h-7 w-20" />
                          秒
                        </span>
                      </div>
                      <div className="field px-2 py-1">
                        <PromptEditor ref={editor} value={prompt} onChange={setPrompt} onSubmit={() => generate(1)} minHeight={140} maxHeight={320} />
                      </div>
                      {prompt !== s.prompt && (
                        <div className="mt-2 flex justify-end gap-2">
                          <Button size="xs" variant="ghost" onClick={() => setPrompt(s.prompt)}>撤销修改</Button>
                          <Button size="xs" variant="soft" onClick={() => save({ prompt })}>保存提示词</Button>
                        </div>
                      )}
                      <div className="mt-4 flex flex-wrap items-center gap-2">
                        <Button variant="primary" icon={busy ? <Loader2 className="size-4 animate-spin" /> : <Sparkles className="size-4" />} onClick={() => generate(1)} disabled={busy}>生成</Button>
                        <Button onClick={() => generate(2)} disabled={busy}>生成 ×2</Button>
                        <Button variant="ghost" icon={<Wand2 className="size-4" />} onClick={toComposer}>在创作页打开</Button>
                        <span className="ml-auto text-[12px] text-ink-4">参数用项目默认值（设置里改），Ctrl+Enter 生成</span>
                      </div>
                      <div className="mb-2 mt-6 flex items-center justify-between">
                        <span className="text-[12px] font-semibold text-ink-3">版本 {s.takes.length ? <span className="num text-ink-4">{s.takes.length}</span> : null}</span>
                        {s.active_jobs.length > 0 && <span className="text-[12px] text-lime">{s.active_jobs.length} 个任务进行中</span>}
                      </div>
                      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                        {s.active_jobs.map((jid) => {
                          const p = progress[jid];
                          return (
                            <div key={jid} className="flex aspect-video flex-col items-center justify-center gap-2 rounded-[12px] border border-lime-line/40 bg-lime-soft/40">
                              <ProgressRing value={p?.pct ?? 0} size={34} stroke={3.4} indeterminate={!p} />
                              <span className="text-[12px] text-lime">{p ? p.phase_text : "排队中"}</span>
                            </div>
                          );
                        })}
                        {s.takes.map((t) => (
                          <div key={t.id} className={cn("group overflow-hidden rounded-[12px] border bg-sunken", s.picked_video_id === t.id ? "border-lime shadow-[0_0_0_1px_var(--color-lime)]" : "border-edge")}>
                            <button onClick={() => nav(`/library/${t.id}?project=${s.project_id}`)} className="relative block aspect-video w-full">
                              <img src={t.poster_url} alt="" className="size-full object-cover" loading="lazy" />
                              <span className="absolute inset-0 flex items-center justify-center bg-black/30 opacity-0 transition group-hover:opacity-100"><Play className="size-6 fill-white text-white" /></span>
                              {s.picked_video_id === t.id && <span className="absolute left-1.5 top-1.5 rounded bg-lime px-1.5 text-[11px] font-bold text-on-lime">已采用</span>}
                              <span className="num absolute bottom-1.5 right-1.5 rounded bg-black/70 px-1 text-[11px] text-white">{fmtClock(t.duration)}</span>
                            </button>
                            <div className="flex items-center justify-between gap-1 px-2 py-1.5">
                              <Stars value={t.rating} size={11} />
                              {s.picked_video_id === t.id ? (
                                <button onClick={() => pick(null)} className="text-[11px] text-ink-4 hover:text-ink-2">取消采用</button>
                              ) : (
                                <button onClick={() => pick(t.id)} className="flex items-center gap-0.5 text-[12px] font-medium text-lime hover:underline"><Check className="size-3" />采用</button>
                              )}
                            </div>
                            <div className="num px-2 pb-1.5 text-[11px] text-ink-4">{fmtTime(t.finished_at ?? t.mtime)}{t.seed ? ` · 种子 ${t.seed}` : ""}</div>
                          </div>
                        ))}
                        {!s.takes.length && !s.active_jobs.length && <div className="col-span-full rounded-[12px] border border-dashed border-edge-2 py-8 text-center text-[13px] text-ink-4">还没有版本，点「生成」</div>}
                      </div>
                    </div>
                    <div className="flex items-center justify-between border-t border-edge px-5 py-3">
                      <Button size="sm" variant="ghost" icon={<Trash2 className="size-4" />} onClick={async () => { if (await confirm({ title: "删除这个片段？", description: "只删片段记录，已生成的视频会留在视频库里。", confirmText: "删除", danger: true })) { await del(`/api/shots/${s.id}`); refresh(); onClose(); } }}>删除片段</Button>
                      <span className="text-[12px] text-ink-4">{s.prompt.length} 字符</span>
                    </div>
                  </>
                )}
              </motion.div>
            </D.Content>
          </D.Portal>
        )}
      </AnimatePresence>
    </D.Root>
  );
}
