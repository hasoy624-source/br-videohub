import {useCompute} from "@/lib/compute";
import { useRef, useState, type DragEvent } from "react";
import { DndContext, PointerSensor, closestCenter, useSensor, useSensors, type DragEndEvent } from "@dnd-kit/core";
import { SortableContext, horizontalListSortingStrategy, useSortable } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { useQuery } from "@tanstack/react-query";
import { AnimatePresence, motion } from "motion/react";
import { AudioLines, Loader2, Plus, Upload, X } from "lucide-react";
import { toast } from "sonner";
import { api, get } from "@/lib/api";
import { useComposer, labelsOf, type TrayItem } from "@/stores/composer";
import { Popover } from "@/components/ui/overlay";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/controls";
import type { Asset } from "@/lib/types";
import { cn } from "@/lib/cn";

export async function uploadFiles(files: File[], projectId?: string | null): Promise<Asset[]> {
  const fd = new FormData();
  files.forEach((f) => fd.append("files", f, f.name));
  if (projectId) fd.append("project_id", projectId);
  const r = await api<{ items: Asset[]; errors: { name: string; error: string }[] }>("/api/assets", { method: "POST", form: fd });
  r.errors.forEach((e) => toast.error(`${e.name}：${e.error}`));
  return r.items;
}

/** Tag the prompt uses for a tray item: 图2 -> <Picture 2>, 音1 -> <Audio 1>. */
export function tagOf(item: TrayItem, label: string): string {
  if(item.kind==="video")return `<Video ${label.slice(1)}>`;
  return item.kind === "image" ? `<Picture ${label.slice(1)}>` : `<Audio ${label.slice(1)}>`;
}

function Tile({ item, label, hint, onRemove, onClick }: { item: TrayItem; label: string; hint: string; onRemove: () => void; onClick?: () => void }) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: item.asset.id });
  return (
    <div
      ref={setNodeRef}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      className={cn("group relative size-14 shrink-0 cursor-pointer touch-none overflow-hidden rounded-[8px] border border-edge-2 bg-sunken", isDragging && "z-10 cursor-grabbing ring-2 ring-lime/60")}
      {...attributes}
      {...listeners}
      onClick={onClick}
      title={`${label}：${item.asset.name}\n${hint}`}
    >
      {item.kind !== "audio" ? (
        <img src={item.asset.thumb} alt={item.asset.name} className="size-full object-cover" draggable={false} />
      ) : (
        <div className="flex size-full flex-col items-center justify-center gap-0.5 bg-info-soft text-info">
          <AudioLines className="size-4" />
          <span className="num text-[11px] leading-none">{item.asset.duration ? `${item.asset.duration.toFixed(1)}s` : "音频"}</span>
        </div>
      )}
      <span className={cn("absolute bottom-0 left-0 rounded-tr-[6px] px-1.5 py-0.5 text-[11px] font-medium leading-none", item.kind === "image" ? "bg-lime text-on-lime" : "bg-info text-[#04121f]")}>{label}</span>
      <button
        type="button"
        onPointerDown={(e) => e.stopPropagation()}
        onClick={(e) => {
          e.stopPropagation();
          onRemove();
        }}
        className="absolute right-0.5 top-0.5 flex size-[18px] items-center justify-center rounded-full bg-black/70 text-white opacity-0 transition group-hover:opacity-100 focus-visible:opacity-100"
        aria-label={`移除 ${label}`}
      >
        <X className="size-3" />
      </button>
    </div>
  );
}

function LibraryPicker({ onPick }: { onPick: (a: Asset) => void }) {
  const [q, setQ] = useState("");
  const list = useQuery({ queryKey: ["assets", "picker", q], queryFn: () => get<{ items: Asset[] }>(`/api/assets?limit=60${q ? `&q=${encodeURIComponent(q)}` : ""}`) });
  const apiMode=useCompute()?.default==="video-api";
  const items = (list.data?.items ?? []).filter((a) => apiMode||a.kind !== "video");
  return (
    <>
      <Input placeholder="搜索素材名" value={q} onChange={(e) => setQ(e.target.value)} className="mb-2 h-8" />
      <div className="grid max-h-[264px] grid-cols-5 gap-1.5 overflow-y-auto">
        {items.map((a) => (
          <button key={a.id} type="button" onClick={() => onPick(a)} className="relative aspect-square overflow-hidden rounded-[8px] border border-edge bg-sunken transition hover:border-lime-line" title={a.name}>
            {a.kind === "image" ? <img src={a.thumb} alt="" className="size-full object-cover" loading="lazy" /> : <div className="flex size-full items-center justify-center text-info"><AudioLines className="size-4" /></div>}
          </button>
        ))}
      </div>
      {list.data && !items.length && <div className="py-6 text-center text-[12px] text-ink-4">素材库里还没有东西</div>}
    </>
  );
}

export function RefTray({ mode, onInsert }: { mode: string; onInsert?: (tag: string) => void }) {
  const tray = useComposer((s) => s.tray);
  const target = useComposer((s) => s.target);
  const addAssets = useComposer((s) => s.addAssets);
  const removeAt = useComposer((s) => s.removeAt);
  const move = useComposer((s) => s.move);
  const [busy, setBusy] = useState(false);
  const [over, setOver] = useState(false);
  const depth = useRef(0);
  const file = useRef<HTMLInputElement>(null);
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 4 } }));
  const ref2va = mode === "ref2va";
  const apiMode=useCompute()?.default==="video-api";
  const accept = ref2va&&apiMode?"image/*,audio/*,video/*":ref2va ? "image/*,audio/*" : "image/*";
  const maxImgs = mode === "i2v" ? 2 : 9;
  const nImages = tray.filter((t) => t.kind === "image").length;
  let img = 0;
  const labels = ref2va ? labelsOf(tray) : tray.map((t) => (t.kind === "image" ? (img++ === 0 ? "首帧" : "尾帧") : "音频"));

  const handle = async (files: File[]) => {
    const ok = files.filter((f) => (apiMode&&ref2va&&f.type.startsWith("video/"))||f.type.startsWith("image/") || (ref2va && f.type.startsWith("audio/")) || /\.(png|jpe?g|webp|wav|mp3|flac|m4a|ogg)$/i.test(f.name));
    if (!ok.length) return;
    setBusy(true);
    try {
      addAssets(await uploadFiles(ok, target.project_id));
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    depth.current = 0;
    setOver(false);
    handle(Array.from(e.dataTransfer.files));
  };
  const onEnd = (e: DragEndEvent) => {
    if (!e.over || e.active.id === e.over.id) return;
    const from = tray.findIndex((t) => t.asset.id === e.active.id);
    const to = tray.findIndex((t) => t.asset.id === e.over!.id);
    move(from, to);
    if (ref2va) toast("参考顺序变了：提示词里的 <Picture N> 也要对应调整", { duration: 3500 });
  };
  if (mode === "t2v") return null;
  const canAdd = ref2va || nImages < maxImgs;
  return (
    <div
      onDragEnter={(e) => {
        if (!e.dataTransfer.types.includes("Files")) return;
        depth.current++;
        setOver(true);
      }}
      onDragLeave={() => {
        depth.current = Math.max(0, depth.current - 1);
        if (!depth.current) setOver(false);
      }}
      onDragOver={(e) => e.preventDefault()}
      onDrop={onDrop}
      className={cn("flex items-center gap-2 overflow-x-auto rounded-[10px] transition-colors", over && "bg-lime-soft outline outline-2 outline-offset-4 outline-dashed outline-lime/50")}
    >
      <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onEnd}>
        <SortableContext items={tray.map((t) => t.asset.id)} strategy={horizontalListSortingStrategy}>
          <AnimatePresence initial={false}>
            {tray.map((t, i) => (
              <motion.div key={t.asset.id} initial={{ opacity: 0, scale: 0.85 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0, scale: 0.85 }} transition={{ type: "spring", stiffness: 500, damping: 32 }}>
                <Tile
                  item={t}
                  label={labels[i]}
                  hint={ref2va ? `点一下：把 ${tagOf(t, labels[i])} 插到提示词里；拖动：调整顺序` : "拖动：调整顺序"}
                  onRemove={() => removeAt(i)}
                  onClick={ref2va && onInsert ? () => onInsert(tagOf(t, labels[i])) : undefined}
                />
              </motion.div>
            ))}
          </AnimatePresence>
        </SortableContext>
      </DndContext>
      <input ref={file} type="file" multiple accept={accept} className="hidden" onChange={(e) => { handle(Array.from(e.target.files ?? [])); e.target.value = ""; }} />
      {canAdd && (
        <Popover
          align="start"
          className="w-[352px] p-3"
          trigger={
            <button
              type="button"
              className="flex size-14 shrink-0 items-center justify-center rounded-[8px] border border-dashed border-edge-3 text-ink-3 transition hover:border-lime-line hover:bg-lime-soft hover:text-lime data-[state=open]:border-lime-line data-[state=open]:text-lime"
              aria-label={mode === "i2v" ? "添加首帧图" : apiMode ? "添加参考图、音频或视频" : "添加参考图或参考音频"}
              title={mode === "i2v" ? "添加首帧图（第 2 张作为尾帧）" : apiMode ? "添加参考图 / 参考音频 / 参考视频" : "添加参考图 / 参考音频"}
            >
              {busy ? <Loader2 className="size-5 animate-spin" /> : <Plus className="size-5" />}
            </button>
          }
        >
          <Button variant="secondary" size="sm" className="w-full" icon={<Upload className="size-4" />} onClick={() => file.current?.click()}>
            从电脑上传
          </Button>
          <div className="mb-2 mt-3 text-[12px] text-ink-3">或者从素材库选</div>
          <LibraryPicker onPick={(a) => addAssets([a])} />
        </Popover>
      )}
      {!tray.length && (
        <div className="min-w-0 truncate text-[12px] text-ink-4">
          {mode === "i2v" ? "首帧图：点 +、拖进来或直接粘贴" : apiMode?"参考图 / 音频 / 视频：点 +、拖进来或直接粘贴，按顺序编号": "参考图 / 音频：点 +、拖进来或直接粘贴，按顺序就是 <Picture 1>、<Picture 2>…"}
        </div>
      )}
    </div>
  );
}
