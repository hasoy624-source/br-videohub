import { useRef, useState, type DragEvent } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { motion } from "motion/react";
import { AudioLines, Images, Loader2, MoreHorizontal, Pause, Play, Search, Sparkles, Trash2, Upload } from "lucide-react";
import { toast } from "sonner";
import { del, get } from "@/lib/api";
import { useComposer } from "@/stores/composer";
import { Page, PageHeader } from "@/components/ui/page";
import { Button } from "@/components/ui/button";
import { Badge, EmptyState, Skeleton } from "@/components/ui/feedback";
import { Input, Segmented, Select } from "@/components/ui/controls";
import { Menu } from "@/components/ui/overlay";
import { uploadFiles } from "@/features/create/RefTray";
import { fmtBytes } from "@/lib/format";
import type { Asset } from "@/lib/types";
import { cn } from "@/lib/cn";

const ROLE: Record<string, string> = { character: "角色", scene: "场景", prop: "道具", voice: "声音", frame: "截帧", other: "其他" };

function AudioCard({ a }: { a: Asset }) {
  const ref = useRef<HTMLAudioElement>(null);
  const [playing, setPlaying] = useState(false);
  return (
    <div className="flex aspect-square flex-col items-center justify-center gap-2 bg-info-soft/40 text-info">
      <AudioLines className="size-7" />
      <button
        onClick={(e) => {
          e.stopPropagation();
          const el = ref.current;
          if (!el) return;
          if (el.paused) el.play();
          else el.pause();
        }}
        className="flex size-9 items-center justify-center rounded-full bg-info text-black"
        aria-label={playing ? "暂停" : "播放"}
      >
        {playing ? <Pause className="size-4 fill-current" /> : <Play className="ml-0.5 size-4 fill-current" />}
      </button>
      <audio ref={ref} src={a.url} onPlay={() => setPlaying(true)} onPause={() => setPlaying(false)} onEnded={() => setPlaying(false)} preload="none" />
    </div>
  );
}

export function AssetsPage() {
  const [sp, setSp] = useSearchParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const composer = useComposer();
  const [kind, setKind] = useState<"" | "image" | "audio">("");
  const [q, setQ] = useState("");
  const project = sp.get("project") ?? "";
  const projects = useQuery({ queryKey: ["projects", "mini"], queryFn: () => get<{ items: { id: string; name: string }[] }>("/api/projects?mini=1") });
  const list = useQuery({
    queryKey: ["assets", kind, q, project],
    queryFn: () => get<{ items: Asset[] }>(`/api/assets?limit=600${kind ? `&kind=${kind}` : ""}${q ? `&q=${encodeURIComponent(q)}` : ""}${project ? `&project_id=${project}` : ""}`),
  });
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const depth = useRef(0);
  const handle = async (files: File[]) => {
    if (!files.length) return;
    setBusy(true);
    try {
      const items = await uploadFiles(files, project || null);
      toast.success(`已加入 ${items.length} 个素材`);
      qc.invalidateQueries({ queryKey: ["assets"] });
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const items = list.data?.items ?? [];
  return (
    <Page
      wide
      className={cn(over && "outline outline-2 -outline-offset-8 outline-dashed outline-lime/50")}
    >
      <div
        onDragEnter={(e: DragEvent) => { if (e.dataTransfer.types.includes("Files")) { depth.current++; setOver(true); } }}
        onDragLeave={() => { depth.current = Math.max(0, depth.current - 1); if (!depth.current) setOver(false); }}
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => { e.preventDefault(); depth.current = 0; setOver(false); handle(Array.from(e.dataTransfer.files)); }}
        className="min-h-[70vh]"
      >
        <PageHeader
          title="素材"
          note="同一个文件只存一份，也只上传给 ComfyUI 一次"
          actions={
            <>
              <input ref={file} type="file" multiple accept="image/*,audio/*" className="hidden" onChange={(e) => { handle(Array.from(e.target.files ?? [])); e.target.value = ""; }} />
              <Button variant="primary" icon={busy ? <Loader2 className="size-4 animate-spin" /> : <Upload className="size-4" />} onClick={() => file.current?.click()}>上传</Button>
            </>
          }
        />
        <div className="mb-5 flex flex-wrap items-center gap-2">
          <Input icon={<Search />} placeholder="搜索文件名" value={q} onChange={(e) => setQ(e.target.value)} className="w-64" />
          <Segmented value={kind} onChange={setKind} options={[{ value: "", label: "全部" }, { value: "image", label: "图片" }, { value: "audio", label: "音频" }]} />
          <Select className="w-48" value={project || "__all"} onChange={(v) => { if (v === "__all") sp.delete("project"); else sp.set("project", v); setSp(sp, { replace: true }); }} options={[{ value: "__all", label: "所有项目" }, ...(projects.data?.items ?? []).map((p) => ({ value: p.id, label: p.name }))]} />
          <span className="num ml-auto text-[12px] text-ink-4">{items.length} 个</span>
        </div>
        {list.isLoading ? (
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-4 xl:grid-cols-6 2xl:grid-cols-8">{Array.from({ length: 12 }).map((_, i) => <Skeleton key={i} className="aspect-square rounded-[12px]" />)}</div>
        ) : !items.length ? (
          <div className="card"><EmptyState icon={<Images />} title="还没有素材" description="把三视图、场景图、道具图或参考音频拖到这里。生成时用过的参考、审片时截的帧也会自动进来。" action={<Button variant="primary" icon={<Upload className="size-4" />} onClick={() => file.current?.click()}>上传素材</Button>} /></div>
        ) : (
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-4 xl:grid-cols-6 2xl:grid-cols-8">
            {items.map((a, i) => (
              <motion.div key={a.id} initial={{ opacity: 0, scale: 0.97 }} animate={{ opacity: 1, scale: 1 }} transition={{ delay: Math.min(i * 0.01, 0.3) }} className="group overflow-hidden rounded-[12px] border border-edge bg-surface transition hover:border-edge-3">
                <div className="relative">
                  {a.kind === "image" ? <img src={a.thumb} alt={a.name} className="aspect-square w-full object-cover" loading="lazy" /> : <AudioCard a={a} />}
                  <div className="absolute right-1.5 top-1.5 opacity-0 transition group-hover:opacity-100">
                    <Menu
                      trigger={<button className="flex size-7 items-center justify-center rounded-full bg-black/60 text-white" aria-label="更多"><MoreHorizontal className="size-4" /></button>}
                      items={[
                        { label: "用作创作页的参考", icon: <Sparkles />, onSelect: () => { composer.addAssets([a]); toast.success("已加入创作页的参考托盘", { action: { label: "去创作", onClick: () => nav("/") } }); } },
                        { type: "separator" },
                        { label: "从素材库移除", icon: <Trash2 />, danger: true, onSelect: async () => { await del(`/api/assets/${a.id}`); qc.invalidateQueries({ queryKey: ["assets"] }); toast("已移除（已经用到的任务不受影响）"); } },
                      ]}
                    />
                  </div>
                </div>
                {/* three fixed lines, each on one line: name, size, where it is used */}
                <div className="p-2.5">
                  <div className="truncate text-[13px] leading-5 text-ink-2" title={a.name}>{a.name}</div>
                  <div className="num truncate text-[12px] leading-5 text-ink-4">
                    {a.kind === "image" && a.width ? `${a.width}×${a.height}` : a.duration ? `${a.duration.toFixed(1)} 秒` : ""} · {fmtBytes(a.size)}
                  </div>
                  <div className="mt-1 flex h-5 items-center justify-between gap-2 text-[12px] text-ink-4">
                    {a.projects?.length ? <Badge className="h-5 min-w-0 shrink px-1.5 text-[11px]"><span className="truncate">{ROLE[a.projects[0].role] ?? a.projects[0].role} · {a.projects[0].project_name}</span></Badge> : <span>未归档</span>}
                    {a.used_in_shots ? <span className="num shrink-0" title="被这么多片段用到">{a.used_in_shots} 段在用</span> : null}
                  </div>
                </div>
              </motion.div>
            ))}
          </div>
        )}
      </div>
    </Page>
  );
}
