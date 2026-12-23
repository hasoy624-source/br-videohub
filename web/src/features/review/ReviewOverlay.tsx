import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { motion } from "motion/react";
import { Camera, ChevronDown, ChevronUp, Columns2, Copy, Heart, MoreHorizontal, PanelRightClose, PanelRightOpen, RefreshCw, RotateCcw, ScanLine, Sparkles, ThumbsDown, ThumbsUp, Trash2, Wand2, X } from "lucide-react";
import { toast } from "sonner";
import { get, patch, post } from "@/lib/api";
import { useUi } from "@/stores/ui";
import { useMeta } from "@/lib/meta";
import { useComposer } from "@/stores/composer";
import { Player, type PlayerHandle } from "@/components/media/Player";
import { Timeline } from "@/components/media/Timeline";
import { Stars } from "@/components/media/VideoCard";
import { Button, IconButton } from "@/components/ui/button";
import { Badge, Spinner } from "@/components/ui/feedback";
import { Menu, Tooltip } from "@/components/ui/overlay";
import { confirm } from "@/components/ui/confirm";
import { fmtTime } from "@/lib/format";
import type { Asset, VideoItem } from "@/lib/types";
import { cn } from "@/lib/cn";
import { VideoInfo, type VideoDetail } from "./VideoInfo";

function useDetail(id: string) {
  return useQuery({ queryKey: ["video", id], queryFn: () => get<VideoDetail>(`/api/videos/${id}`), staleTime: 5_000 });
}

export function ReviewOverlay({ videoId, list }: { videoId: string; list: VideoItem[] }) {
  const nav = useNavigate();
  const [sp] = useSearchParams();
  const qc = useQueryClient();
  const meta = useMeta().data;
  const local = meta?.local ?? true;
  const panel = useUi((s) => s.reviewPanel);
  const setUi = useUi((s) => s.set);
  const composer = useComposer();
  const d = useDetail(videoId);
  const v = d.data;
  const player = useRef<PlayerHandle>(null);
  const [time, setTime] = useState(0);
  const [loop, setLoop] = useState<[number, number] | null>(null);
  const [rate, setRate] = useState(1);
  const inbox = sp.get("status") === "pending";
  const idx = list.findIndex((x) => x.id === videoId);
  const prevId = idx > 0 ? list[idx - 1].id : null;
  const nextId = idx >= 0 && idx < list.length - 1 ? list[idx + 1].id : null;

  const go = useCallback((id: string | null) => id && nav(`/library/${id}?${sp.toString()}`, { replace: true }), [nav, sp]);
  const close = useCallback(() => nav(`/library?${sp.toString()}`), [nav, sp]);

  const peaks = useQuery({ queryKey: ["peaks", videoId, v?.peaks_url], queryFn: () => get<number[]>(v!.peaks_url!), enabled: !!v?.peaks_url, staleTime: Infinity });
  const lint = useQuery({
    queryKey: ["vlint", videoId],
    queryFn: () => post<{ info: { cut_times?: number[] } }>("/api/lint", { prompt: v?.prompt_text ?? "", seconds: v?.duration }),
    enabled: !!v?.prompt_text && /^subject_definitions:/m.test(v.prompt_text),
    staleTime: Infinity,
  });
  useEffect(() => {
    setLoop(null);
    if (v && v.analysis_state !== "done") post(`/api/videos/${v.id}/analyze`).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [videoId, v?.id]);

  const save = useCallback(
    async (p: Record<string, unknown>, advance = false) => {
      qc.setQueryData<VideoDetail>(["video", videoId], (old) => (old ? ({ ...old, ...p } as VideoDetail) : old));
      try {
        await patch(`/api/videos/${videoId}`, p);
        qc.invalidateQueries({ queryKey: ["videos"] });
        if (advance && inbox) setTimeout(() => (nextId ? go(nextId) : close()), 250);
      } catch (e) {
        toast.error((e as Error).message);
        qc.invalidateQueries({ queryKey: ["video", videoId] });
      }
    },
    [qc, videoId, inbox, nextId, go, close],
  );

  const capture = useCallback(async () => {
    if (!v) return;
    const t = player.current?.time() ?? 0;
    try {
      const a = await post<Asset>(`/api/videos/${v.id}/frame`, { t });
      toast.success(`已截取 ${t.toFixed(2)} 秒这一帧，存进素材库`, {
        action: { label: "用作参考", onClick: () => { composer.addAssets([a]); toast("已加入创作页的参考托盘"); } },
      });
    } catch (e) {
      toast.error((e as Error).message);
    }
  }, [v, composer]);

  const rerun = useCallback(
    async (seed: "same" | "new") => {
      try {
        const r = await post<{ jobs: string[] }>(`/api/videos/${videoId}/rerun`, { seed });
        toast.success(seed === "same" ? "已按原参数加入队列" : "已换种子加入队列", { action: { label: "去任务页", onClick: () => nav("/tasks") } });
        void r;
      } catch (e) {
        toast.error((e as Error).message);
      }
    },
    [videoId, nav],
  );

  const editRerun = useCallback(async () => {
    try {
      const spec = await get<Record<string, any>>(`/api/videos/${videoId}/spec`);
      const tray = (spec.refs ?? []).filter((r: { asset?: Asset }) => r.asset).map((r: { asset: Asset; kind: "image" | "audio" }) => ({ asset: r.asset, kind: r.kind }));
      composer.set({
        mode: spec.mode ?? "ref2va",
        prompt: spec.prompt ?? "",
        seconds: spec.seconds ?? 10,
        aspect: spec.aspect ?? "16:9 (Widescreen)",
        megapixels: spec.megapixels ?? 0.4,
        steps: spec.steps ?? 20,
        attention: spec.attention ?? "int8",
        turbo: !!spec.turbo,
        scheduler: spec.scheduler ?? "simple",
        sampler: spec.sampler ?? "res_multistep",
        seedPolicy: "fixed",
        seed: spec.seed ?? 0,
        ...(tray.length ? { tray } : {}),
      });
      if (!tray.length && (spec.ref_names?.length ?? 0) > 0) toast("参考图在 ComfyUI 的 input 文件夹里，请在创作页重新放进参考托盘");
      nav("/");
    } catch (e) {
      toast.error((e as Error).message);
    }
  }, [videoId, composer, nav]);

  const trash = useCallback(async () => {
    if (!v) return;
    try {
      await post(`/api/videos/${v.id}/trash`);
      qc.invalidateQueries({ queryKey: ["videos"] });
      const id = v.id;
      toast("已移到回收站", { duration: 8000, action: { label: "撤销", onClick: () => post(`/api/videos/${id}/untrash`).then(() => qc.invalidateQueries({ queryKey: ["videos"] })).catch((e) => toast.error(e.message)) } });
      if (nextId) go(nextId);
      else close();
    } catch (e) {
      toast.error((e as Error).message);
    }
  }, [v, qc, nextId, go, close]);

  const addMarker = useCallback(async () => {
    const t = player.current?.time() ?? 0;
    const text = window.prompt(`在 ${t.toFixed(2)} 秒记一条问题：`);
    if (!text) return;
    try {
      await post(`/api/videos/${videoId}/markers`, { t, text });
      qc.invalidateQueries({ queryKey: ["video", videoId] });
    } catch (e) {
      toast.error((e as Error).message);
    }
  }, [videoId, qc]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName) || t.isContentEditable) return;
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      const p = player.current;
      const k = e.key;
      const handled = () => e.preventDefault();
      if (k === "Escape") return handled(), close();
      if (k === " " || k.toLowerCase() === "k") return handled(), p?.toggle();
      if (k.toLowerCase() === "j") return handled(), p?.nudge(-2);
      if (k.toLowerCase() === "l") return handled(), p?.nudge(2);
      if (k === "ArrowLeft") return handled(), e.shiftKey ? p?.nudge(-1) : p?.step(-1);
      if (k === "ArrowRight") return handled(), e.shiftKey ? p?.nudge(1) : p?.step(1);
      if (k === "ArrowUp") return handled(), go(prevId);
      if (k === "ArrowDown") return handled(), go(nextId);
      if (/^[0-5]$/.test(k)) return handled(), save({ rating: Number(k) }, Number(k) > 0);
      if (k.toLowerCase() === "a") return handled(), save({ status: v?.status === "adopted" ? "pending" : "adopted" }, true);
      if (k.toLowerCase() === "x") return handled(), save({ status: v?.status === "rejected" ? "pending" : "rejected" }, true);
      if (k.toLowerCase() === "f") return handled(), save({ favorite: !v?.favorite });
      if (k.toLowerCase() === "c") return handled(), capture();
      if (k.toLowerCase() === "m") return handled(), addMarker();
      if (k.toLowerCase() === "i") return handled(), setUi({ reviewPanel: !panel });
      if (k === "[") return handled(), setLoop((lp) => [p?.time() ?? 0, lp?.[1] && lp[1] > (p?.time() ?? 0) ? lp[1] : v?.duration ?? 0]);
      if (k === "]") return handled(), setLoop((lp) => [lp?.[0] ?? 0, p?.time() ?? 0]);
      if (k === "\\") return handled(), setLoop(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [close, go, prevId, nextId, save, v, capture, addMarker, panel, setUi]);

  const sprite = useMemo(() => (v?.sprite_url && v.sprite_cols && v.sprite_rows && v.sprite_n ? { url: v.sprite_url, cols: v.sprite_cols, rows: v.sprite_rows, n: v.sprite_n } : null), [v]);
  const title = v?.title || (v?.prompt_text ?? "").split("\n").find((l) => l.trim() && !/^[a-z_]+:\s*$/.test(l))?.replace(/^[a-z_]+:\s*/, "").slice(0, 80) || v?.name;

  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.18 }}
      className="fixed inset-0 z-50 flex flex-col bg-[#07090d]/97 backdrop-blur-xl"
    >
      <div className="flex h-14 shrink-0 items-center gap-3 border-b border-edge px-4">
        <IconButton label="关闭" shortcut="Esc" onClick={close}><X className="size-4" /></IconButton>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span className="truncate text-[14px] font-medium">{title ?? "…"}</span>
            {v?.status === "adopted" && <Badge tone="lime">采用</Badge>}
            {v?.status === "rejected" && <Badge tone="bad">废弃</Badge>}
            {inbox && <Badge tone="info">待审模式 · 打分或采用后自动下一条</Badge>}
          </div>
          <div className="num truncate text-[12px] text-ink-4">
            {v ? `${v.folder ? v.folder + " / " : ""}${v.name} · ${v.width}×${v.height} · ${v.duration?.toFixed(2)} 秒 · ${fmtTime(v.finished_at ?? v.mtime)}` : ""}
            {idx >= 0 ? ` · 第 ${idx + 1}/${list.length} 条` : ""}
          </div>
        </div>
        <IconButton label="上一条" shortcut="↑" onClick={() => go(prevId)} disabled={!prevId}><ChevronUp className="size-4" /></IconButton>
        <IconButton label="下一条" shortcut="↓" onClick={() => go(nextId)} disabled={!nextId}><ChevronDown className="size-4" /></IconButton>
        <IconButton label={panel ? "隐藏信息面板" : "显示信息面板"} shortcut="I" onClick={() => setUi({ reviewPanel: !panel })}>
          {panel ? <PanelRightClose className="size-4" /> : <PanelRightOpen className="size-4" />}
        </IconButton>
      </div>

      {/* phones/tablets: one scrolling column with the info panel under the controls; desktop: side panel */}
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto lg:flex-row lg:overflow-hidden">
        <div className="flex min-w-0 flex-col gap-3 p-4 lg:flex-1">
          {v ? (
            <>
              <Player ref={player} src={v.file_url} poster={v.poster_url} onTime={setTime} loop={loop} rate={rate} onRate={setRate} className="aspect-video w-full shrink-0 lg:aspect-auto lg:min-h-0 lg:flex-1" />
              <div className="rounded-[12px] border border-edge bg-surface/70 px-3 pb-3 pt-6">
                <Timeline duration={v.duration} time={time} onSeek={(t) => player.current?.seek(t)} sprite={sprite} peaks={peaks.data} cuts={v.cuts} writtenCuts={lint.data?.info?.cut_times} speech={v.speech} markers={v.markers} loop={loop} />
                <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-ink-4">
                  <span className="flex items-center gap-1.5"><span className="h-3 w-[2px] bg-lime" />检测到的切点{v.cuts ? ` ${v.cuts.length} 个` : ""}</span>
                  {lint.data?.info?.cut_times?.length ? <span className="flex items-center gap-1.5"><span className="h-3 border-l-2 border-dashed border-warn" />提示词写的切点（上方是差值）</span> : null}
                  {v.speech?.length ? <span className="flex items-center gap-1.5"><span className="h-2 w-3 rounded-sm bg-ok/80" />有声音的区间</span> : null}
                  {v.analysis_state !== "done" && <span className="flex items-center gap-1.5"><Spinner className="size-3" />正在分析切点和波形…</span>}
                  <span className="ml-auto hidden md:inline">← → 逐帧 · J/L 快退快进 · [ ] 区间循环 · M 记标记</span>
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Stars value={v.rating} onChange={(r) => save({ rating: r }, r > 0)} size={20} />
                <div className="mx-1 h-6 w-px bg-edge-2" />
                <Tooltip content="采用" shortcut="A">
                  <Button size="sm" variant={v.status === "adopted" ? "primary" : "secondary"} icon={<ThumbsUp className="size-4" />} onClick={() => save({ status: v.status === "adopted" ? "pending" : "adopted" }, true)}>采用</Button>
                </Tooltip>
                <Tooltip content="废弃" shortcut="X">
                  <Button size="sm" variant={v.status === "rejected" ? "danger" : "secondary"} icon={<ThumbsDown className="size-4" />} onClick={() => save({ status: v.status === "rejected" ? "pending" : "rejected" }, true)}>废弃</Button>
                </Tooltip>
                <IconButton label="收藏" shortcut="F" variant="secondary" active={!!v.favorite} onClick={() => save({ favorite: !v.favorite })}><Heart className={cn("size-4", v.favorite && "fill-current")} /></IconButton>
                <IconButton label="截当前帧存为素材" shortcut="C" variant="secondary" onClick={capture}><Camera className="size-4" /></IconButton>
                <div className="ml-auto flex flex-wrap items-center gap-2">
                  <Button size="sm" variant="secondary" icon={<RotateCcw className="size-4" />} onClick={() => rerun("same")}>同参数再来</Button>
                  <Button size="sm" variant="secondary" icon={<Sparkles className="size-4" />} onClick={() => rerun("new")}>换种子再来</Button>
                  <Button size="sm" variant="soft" icon={<Wand2 className="size-4" />} onClick={editRerun}>编辑后重跑</Button>
                  <Menu
                    trigger={<button className="flex size-8 items-center justify-center rounded-[10px] border border-edge-2 bg-raised-2 text-ink-2 hover:text-ink" aria-label="更多"><MoreHorizontal className="size-4" /></button>}
                    items={[
                      ...(nextId ? [{ label: "和下一条并排对比", icon: <Columns2 />, onSelect: () => nav(`/compare?ids=${videoId},${nextId}`) }] : []),
                      { label: "复制文件路径", icon: <Copy />, onSelect: () => navigator.clipboard?.writeText(v.path).then(() => toast.success("路径已复制")) },
                      ...(local ? [{ label: "在资源管理器中显示", icon: <ScanLine />, onSelect: () => post(`/api/videos/${v.id}/reveal`).catch((e) => toast.error(e.message)) }] : []),
                      { label: "重新分析切点和波形", icon: <RefreshCw />, onSelect: () => post(`/api/videos/${v.id}/analyze`).then(() => toast("已排进分析队列")) },
                      ...(local
                        ? [{ type: "separator" as const }, { label: "移到回收站", icon: <Trash2 />, danger: true, onSelect: async () => { if (await confirm({ title: "把这个视频移到回收站？", description: "8 秒内可以撤销；之后可以从 Windows 回收站恢复。", confirmText: "移到回收站", danger: true })) trash(); } }]
                        : []),
                    ]}
                  />
                </div>
              </div>
            </>
          ) : (
            <div className="flex flex-1 items-center justify-center"><Spinner className="size-6" /></div>
          )}
        </div>
        {panel && v && (
          <motion.aside initial={{ x: 40, opacity: 0 }} animate={{ x: 0, opacity: 1 }} transition={{ type: "spring", stiffness: 400, damping: 36 }} className="shrink-0 border-t border-edge bg-surface/60 lg:w-[380px] lg:border-l lg:border-t-0">
            <VideoInfo v={v} local={local} onSave={(p) => save(p)} onSeek={(t) => player.current?.seek(t)} />
          </motion.aside>
        )}
      </div>
    </motion.div>
  );
}
