import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router";
import { Download, Film, FolderOpen, Loader2, Play, TriangleAlert } from "lucide-react";
import { toast } from "sonner";
import { get, post } from "@/lib/api";
import { useRt, useTopic } from "@/lib/ws";
import { Button } from "@/components/ui/button";
import { Badge, ProgressBar } from "@/components/ui/feedback";
import { Dialog } from "@/components/ui/overlay";
import { Segmented } from "@/components/ui/controls";
import { fmtBytes, fmtClock, fmtTime } from "@/lib/format";
import { useMeta } from "@/lib/meta";
import { FolderBrowser } from "./ImportWizard";

type Plan = {
  episode: { id: string; title: string };
  items: { shot_id: string; code: string; title: string; video_id: string; duration: number; poster: string }[];
  missing: { shot_id: string; code: string; title: string }[];
  total_seconds: number;
  copy_ok: boolean;
};

type ExportRow = { id: string; episode_id: string; title: string; mode: string; state: string; progress: number; out_path: string; size?: number; duration?: number; video_id?: string; error?: string; created_at: number };

function Playlist({ items, open, onOpenChange }: { items: Plan["items"]; open: boolean; onOpenChange: (o: boolean) => void }) {
  const [i, setI] = useState(0);
  const a = useRef<HTMLVideoElement>(null);
  const b = useRef<HTMLVideoElement>(null);
  useEffect(() => { if (open) setI(0); }, [open]);
  // double-buffer: the next clip is preloaded in the hidden element so switching has no black gap
  const front = i % 2 === 0 ? a : b;
  const back = i % 2 === 0 ? b : a;
  useEffect(() => {
    const f = front.current;
    const bk = back.current;
    if (!open || !f) return;
    f.play().catch(() => {});
    if (bk && items[i + 1]) {
      bk.src = `/api/videos/${items[i + 1].video_id}/file`;
      bk.load();
    }
  }, [i, open]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!items.length) return null;
  return (
    <Dialog open={open} onOpenChange={onOpenChange} width={960} title={`连播预览 · ${i + 1}/${items.length} · ${items[i]?.code}`}>
      <div className="relative aspect-video overflow-hidden rounded-[12px] bg-black">
        {[a, b].map((r, k) => (
          <video
            key={k}
            ref={r}
            src={k === 0 ? `/api/videos/${items[0].video_id}/file` : undefined}
            className="absolute inset-0 size-full object-contain transition-opacity duration-75"
            style={{ opacity: (i % 2 === 0) === (k === 0) ? 1 : 0 }}
            onEnded={() => setI((x) => (x + 1 < items.length ? x + 1 : x))}
            playsInline
            controls={false}
          />
        ))}
      </div>
      <div className="mt-3 flex gap-1.5 overflow-x-auto">
        {items.map((it, k) => (
          <button key={it.shot_id} onClick={() => { setI(k); const el = (k % 2 === 0 ? a : b).current; if (el) { el.src = `/api/videos/${it.video_id}/file`; el.play().catch(() => {}); } }} className={`relative h-12 w-20 shrink-0 overflow-hidden rounded-[8px] border ${k === i ? "border-lime" : "border-edge"}`}>
            <img src={it.poster} alt="" className="size-full object-cover" />
            <span className="absolute bottom-0.5 left-1 text-[11px] font-semibold text-white drop-shadow">{it.code}</span>
          </button>
        ))}
      </div>
    </Dialog>
  );
}

export function AssemblePanel({ episodeId }: { episodeId: string }) {
  useTopic("exports");
  const qc = useQueryClient();
  const nav = useNavigate();
  const meta = useMeta().data;
  const plan = useQuery({ queryKey: ["assemble", episodeId], queryFn: () => get<Plan>(`/api/episodes/${episodeId}/assemble`) });
  const exports = useQuery({ queryKey: ["exports", episodeId], queryFn: () => get<{ items: ExportRow[] }>("/api/exports") });
  const [mode, setMode] = useState<"auto" | "copy" | "reencode">("auto");
  const [target, setTarget] = useState<string | null>(null);
  const [browse, setBrowse] = useState(false);
  const [preview, setPreview] = useState(false);
  const [live, setLive] = useState<Record<string, { progress: number; state: string }>>({});
  useRt<{ id: string; episode_id?: string | null; progress?: number; state: string }>("export.progress", (d) => {
    // every episode panel hears every export: only react to our own
    if (d.episode_id && d.episode_id !== episodeId) return;
    setLive((s) => ({ ...s, [d.id]: { progress: d.progress ?? s[d.id]?.progress ?? 0, state: d.state } }));
    if (d.state === "done" || d.state === "failed") {
      qc.invalidateQueries({ queryKey: ["exports"] });
      // same id = one toast, even if several panels see an export without an episode
      if (d.state === "done") toast.success("成片导出完成", { id: `export:${d.id}` });
      else toast.error("导出失败", { id: `export:${d.id}` });
    }
  });
  const p = plan.data;
  const mine = (exports.data?.items ?? []).filter((x) => x.episode_id === episodeId);
  const start = async () => {
    try {
      await post("/api/exports", { episode_id: episodeId, mode, target_dir: target });
      qc.invalidateQueries({ queryKey: ["exports"] });
      toast("开始导出…");
    } catch (e) {
      toast.error((e as Error).message);
    }
  };
  if (!p) return <div className="h-24 skeleton rounded-[16px]" />;
  return (
    <div className="rounded-[16px] border border-edge bg-surface p-4">
      <div className="flex flex-wrap items-center gap-3">
        <Film className="size-4 text-lime" />
        <span className="text-[14px] font-semibold">{p.episode.title}</span>
        <Badge>{p.items.length} 段已采用</Badge>
        {p.missing.length > 0 && <Badge tone="warn">{p.missing.length} 段还没采用</Badge>}
        <span className="num text-[12px] text-ink-4">总长 {fmtClock(p.total_seconds)}</span>
        <div className="ml-auto flex items-center gap-2">
          <Button size="sm" icon={<Play className="size-3.5" />} disabled={!p.items.length} onClick={() => setPreview(true)}>连播预览</Button>
          <Segmented size="sm" value={mode} onChange={setMode} options={[{ value: "auto", label: "自动" }, { value: "copy", label: "无损拼接", disabled: !p.copy_ok }, { value: "reencode", label: "重新编码" }]} />
          <Button size="sm" variant="primary" icon={<Download className="size-3.5" />} disabled={!p.items.length} onClick={start}>导出</Button>
        </div>
      </div>
      <div className="mt-3 flex gap-1.5 overflow-x-auto pb-1">
        {p.items.map((it) => (
          <div key={it.shot_id} className="w-28 shrink-0">
            <div className="relative aspect-video overflow-hidden rounded-[8px] border border-edge"><img src={it.poster} alt="" className="size-full object-cover" /><span className="num absolute bottom-0.5 right-1 text-[11px] text-white drop-shadow">{fmtClock(it.duration)}</span></div>
            <div className="mt-0.5 truncate text-[11px] text-ink-3">{it.code}</div>
          </div>
        ))}
        {p.missing.map((m) => (
          <div key={m.shot_id} className="w-28 shrink-0">
            <div className="flex aspect-video items-center justify-center rounded-[8px] border border-dashed border-warn/40 text-warn"><TriangleAlert className="size-4" /></div>
            <div className="mt-0.5 truncate text-[11px] text-warn">{m.code} 未采用</div>
          </div>
        ))}
      </div>
      {meta?.local && (
        <div className="mt-2 flex items-center gap-2 text-[12px] text-ink-4">
          保存到：<span className="truncate text-ink-3">{target ?? "工作台的 data\\exports 文件夹"}</span>
          <button className="text-lime hover:underline" onClick={() => setBrowse((b) => !b)}>{browse ? "收起" : "换个文件夹"}</button>
          {target && <button className="hover:text-ink-2" onClick={() => setTarget(null)}>恢复默认</button>}
        </div>
      )}
      {browse && <div className="mt-2"><FolderBrowser value={target ?? ""} onPick={(f) => { setTarget(f); setBrowse(false); }} /></div>}
      {mine.length > 0 && (
        <div className="mt-3 flex flex-col gap-1.5">
          {mine.slice(0, 4).map((x) => {
            const lv = live[x.id];
            const state = lv?.state ?? x.state;
            const prog = lv?.progress ?? x.progress;
            return (
              <div key={x.id} className="flex items-center gap-3 rounded-[10px] bg-sunken px-3 py-2 text-[12px]">
                {state === "running" ? <Loader2 className="size-3.5 animate-spin text-lime" /> : state === "done" ? <Film className="size-3.5 text-ok" /> : <TriangleAlert className="size-3.5 text-bad" />}
                <span className="min-w-0 flex-1 truncate text-ink-2" title={x.out_path}>{x.out_path.split("\\").pop()}</span>
                {state === "running" ? <ProgressBar value={prog} running className="w-40" /> : <span className="num text-ink-4">{x.size ? fmtBytes(x.size) : ""} · {x.mode === "copy" ? "无损" : "重编码"} · {fmtTime(x.created_at)}</span>}
                {state === "done" && x.video_id && <button onClick={() => nav(`/library/${x.video_id}`)} className="text-lime hover:underline">看成片</button>}
                {state === "done" && meta?.local && x.video_id && <button onClick={() => post(`/api/videos/${x.video_id}/reveal`)} className="text-ink-3 hover:text-ink" title="打开文件夹"><FolderOpen className="size-3.5" /></button>}
              </div>
            );
          })}
        </div>
      )}
      <Playlist items={p.items} open={preview} onOpenChange={setPreview} />
    </div>
  );
}
