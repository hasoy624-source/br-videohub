import { useCallback, useEffect, useMemo, useRef, useState, type MouseEvent } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import { useVirtualizer } from "@tanstack/react-virtual";
import { useQueryClient } from "@tanstack/react-query";
import { AnimatePresence, motion } from "motion/react";
import { CheckCheck, Clapperboard, Columns2, FolderKanban, Heart, RefreshCw, Search, SlidersHorizontal, ThumbsDown, ThumbsUp, Trash2, X } from "lucide-react";
import { toast } from "sonner";
import { post } from "@/lib/api";
import { useUi } from "@/stores/ui";
import { useMeta } from "@/lib/meta";
import { Input, Select, Slider } from "@/components/ui/controls";
import { Button, IconButton } from "@/components/ui/button";
import { EmptyState, Skeleton } from "@/components/ui/feedback";
import { Popover } from "@/components/ui/overlay";
import { confirm } from "@/components/ui/confirm";
import { Stars, VideoCard } from "@/components/media/VideoCard";
import type { VideoItem } from "@/lib/types";
import { cn } from "@/lib/cn";
import { useFacets, useLibFilters, useVideos } from "./useVideos";
import { ReviewOverlay } from "@/features/review/ReviewOverlay";

type Row = { type: "header"; key: string; label: string; count: number } | { type: "cards"; key: string; items: VideoItem[] };

function dayLabel(ms: number) {
  const d = new Date(ms);
  const now = new Date();
  const y = new Date(now);
  y.setDate(now.getDate() - 1);
  if (d.toDateString() === now.toDateString()) return "今天";
  if (d.toDateString() === y.toDateString()) return "昨天";
  return `${d.getMonth() + 1}月${d.getDate()}日 · 周${"日一二三四五六"[d.getDay()]}`;
}

function SearchBox({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const [v, setV] = useState(value);
  useEffect(() => setV(value), [value]);
  useEffect(() => {
    const t = setTimeout(() => v !== value && onChange(v), 300);
    return () => clearTimeout(t);
  }, [v]); // eslint-disable-line react-hooks/exhaustive-deps
  return <Input icon={<Search />} placeholder="搜索提示词、标题、备注、文件名" value={v} onChange={(e) => setV(e.target.value)} className="h-9 w-full min-w-[180px] sm:w-auto sm:max-w-[300px] sm:flex-1" />;
}

export function LibraryPage() {
  const { videoId } = useParams();
  const nav = useNavigate();
  const [sp] = useSearchParams();
  const [f, setF] = useLibFilters();
  const q = useVideos(f);
  const facets = useFacets().data;
  const meta = useMeta().data;
  const qc = useQueryClient();
  const cardSize = useUi((s) => s.cardSize);
  const setUi = useUi((s) => s.set);
  const [sel, setSel] = useState<Set<string>>(new Set());
  const lastSel = useRef<string | null>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(1200);
  const items = q.data?.items ?? [];

  useEffect(() => {
    const el = scroller.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWidth(el.clientWidth));
    ro.observe(el);
    setWidth(el.clientWidth);
    return () => ro.disconnect();
  }, []);

  const pad = width < 640 ? 16 : 32;
  const gap = 14;
  const inner = Math.max(200, Math.min(1680, width) - pad * 2);
  const cols = Math.max(1, Math.floor((inner + gap) / (Math.min(cardSize, inner) + gap)));
  const cardW = (inner - gap * (cols - 1)) / cols;
  const cardH = cardW * (9 / 16) + 60;

  const rows: Row[] = useMemo(() => {
    const groups: { key: string; label: string; items: VideoItem[] }[] = [];
    const by = new Map<string, { key: string; label: string; items: VideoItem[] }>();
    for (const v of items) {
      let key = "all";
      let label = "";
      if (f.group === "day") {
        const t = v.finished_at ?? v.mtime;
        const d = new Date(t);
        key = d.toDateString();
        label = dayLabel(t);
      } else if (f.group === "project") {
        key = v.project_id ?? "none";
        label = v.project_name ?? "未归档";
      } else if (f.group === "folder") {
        key = v.folder || "根目录";
        label = v.folder || "根目录";
      }
      let g = by.get(key);
      if (!g) {
        g = { key, label, items: [] };
        by.set(key, g);
        groups.push(g);
      }
      g.items.push(v);
    }
    const out: Row[] = [];
    for (const g of groups) {
      if (f.group !== "none") out.push({ type: "header", key: "h:" + g.key, label: g.label, count: g.items.length });
      for (let i = 0; i < g.items.length; i += cols) out.push({ type: "cards", key: g.key + ":" + i, items: g.items.slice(i, i + cols) });
    }
    return out;
  }, [items, f.group, cols]);

  const virt = useVirtualizer({
    count: rows.length,
    getScrollElement: () => scroller.current,
    estimateSize: (i) => (rows[i]?.type === "header" ? 46 : cardH + gap),
    overscan: 4,
  });
  useEffect(() => virt.measure(), [cardH, rows.length]); // eslint-disable-line react-hooks/exhaustive-deps

  const onSelect = useCallback(
    (v: VideoItem, e: MouseEvent) => {
      setSel((prev) => {
        const next = new Set(prev);
        if (e.shiftKey && lastSel.current) {
          const ids = items.map((x) => x.id);
          const a = ids.indexOf(lastSel.current);
          const b = ids.indexOf(v.id);
          if (a >= 0 && b >= 0) {
            for (let i = Math.min(a, b); i <= Math.max(a, b); i++) next.add(ids[i]);
            return next;
          }
        }
        if (next.has(v.id)) next.delete(v.id);
        else next.add(v.id);
        lastSel.current = v.id;
        return next;
      });
    },
    [items],
  );
  const onOpen = useCallback((v: VideoItem) => nav(`/library/${v.id}?${sp.toString()}`), [nav, sp]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (videoId) return;
      const t = e.target as HTMLElement;
      if (["INPUT", "TEXTAREA"].includes(t.tagName)) return;
      if (e.key === "Escape") setSel(new Set());
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a") {
        e.preventDefault();
        setSel(new Set(items.map((x) => x.id)));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [items, videoId]);

  const bulk = async (body: Record<string, unknown>, msg: string) => {
    try {
      await post("/api/videos/bulk", { ids: [...sel], ...body });
      toast.success(msg);
      qc.invalidateQueries({ queryKey: ["videos"] });
      if (body.action === "trash") setSel(new Set());
    } catch (e) {
      toast.error((e as Error).message);
    }
  };
  const scanNow = async () => {
    try {
      const r = await post<{ found: number }>("/api/library/scan");
      toast.success(r.found ? `找到 ${r.found} 个新视频` : "没有新视频");
      qc.invalidateQueries({ queryKey: ["videos"] });
    } catch (e) {
      toast.error((e as Error).message);
    }
  };
  const c = facets?.counts;
  const statusOpts = [
    { v: "", label: "全部", n: c?.total },
    { v: "pending", label: "待审", n: c?.pending },
    { v: "adopted", label: "采用", n: c?.adopted },
    { v: "rejected", label: "废弃", n: c?.rejected },
    { v: "favorite", label: "收藏", n: c?.favorite },
  ];

  return (
    <div ref={scroller} className="h-full overflow-y-auto">
      <div className="sticky top-0 z-20 border-b border-edge bg-base/85 backdrop-blur-xl">
        {/* one row, every control 36px high; same height as the global bar above it */}
        <div className="mx-auto flex min-h-14 max-w-[1680px] flex-wrap items-center gap-2 px-4 py-2.5 md:px-8">
          <SearchBox value={f.q} onChange={(v) => setF({ q: v })} />
          <div className="flex items-center gap-0.5 rounded-[10px] border border-edge bg-sunken p-[3px]">
            {statusOpts.map((o) => (
              <button
                key={o.v}
                onClick={() => setF({ status: o.v })}
                className={cn("flex h-7 items-center gap-1.5 rounded-[7px] px-3 text-[13px] transition-colors", f.status === o.v ? "bg-raised-2 text-ink shadow-[0_1px_0_rgb(255_255_255/0.05)_inset]" : "text-ink-3 hover:text-ink-2")}
              >
                {o.label}
                {o.n != null && <span className="num text-[11px] text-ink-4">{o.n}</span>}
              </button>
            ))}
          </div>
          <Select size="md" className="w-40" value={f.project || "__all"} onChange={(v) => setF({ project: v === "__all" ? "" : v })} options={[{ value: "__all", label: "所有项目" }, { value: "__none", label: "未归档" }, ...(facets?.projects ?? []).map((p) => ({ value: p.id, label: p.name, hint: String(p.n) }))]} />
          <Popover
            align="end"
            trigger={
              <Button size="md" variant="outline" icon={<SlidersHorizontal className="size-4" />}>
                筛选
                {(f.folder || f.mode || f.rating > 0) && <span className="size-1.5 rounded-full bg-lime" />}
              </Button>
            }
            className="w-[300px] p-4"
          >
            <div className="flex flex-col gap-4">
              <div>
                <div className="mb-1.5 text-[12px] text-ink-3">文件夹</div>
                <Select value={f.folder || "__all"} onChange={(v) => setF({ folder: v === "__all" ? "" : v })} className="w-full" options={[{ value: "__all", label: "所有文件夹" }, ...(facets?.folders ?? []).map((x) => ({ value: x.folder || "", label: x.folder || "根目录", hint: String(x.n) }))].filter((o) => o.value !== "" || o.label === "所有文件夹")} />
              </div>
              <div>
                <div className="mb-1.5 text-[12px] text-ink-3">排序</div>
                <Select value={f.sort} onChange={(v) => setF({ sort: v })} className="w-full" options={[{ value: "newest", label: "最新的在前" }, { value: "oldest", label: "最早的在前" }, { value: "rating", label: "评分高的在前" }, { value: "run", label: "生成用时长的在前" }, { value: "duration", label: "视频长的在前" }, { value: "size", label: "文件大的在前" }, { value: "name", label: "文件名" }]} />
              </div>
              <div>
                <div className="mb-1.5 text-[12px] text-ink-3">分组</div>
                <Select value={f.group} onChange={(v) => setF({ group: v })} className="w-full" options={[{ value: "day", label: "按天" }, { value: "project", label: "按项目" }, { value: "folder", label: "按文件夹" }, { value: "none", label: "不分组" }]} />
              </div>
              <div>
                <div className="mb-1.5 text-[12px] text-ink-3">模式</div>
                <Select value={f.mode || "__all"} onChange={(v) => setF({ mode: v === "__all" ? "" : v })} className="w-full" options={[{ value: "__all", label: "全部" }, { value: "ref2va", label: "参考生视频" }, { value: "t2v", label: "文生视频" }, { value: "i2v", label: "图生视频" }]} />
              </div>
              <div>
                <div className="mb-1.5 text-[12px] text-ink-3">至少几星</div>
                <Stars value={f.rating} onChange={(v) => setF({ rating: v })} size={18} />
              </div>
              <div>
                <div className="mb-1.5 flex justify-between text-[12px] text-ink-3"><span>卡片大小</span><span className="num">{cardSize}px</span></div>
                <Slider value={cardSize} onChange={(v) => setUi({ cardSize: v })} min={180} max={480} step={10} />
              </div>
            </div>
          </Popover>
          <div className="ml-auto flex items-center gap-2 text-[12px] text-ink-4">
            <span className="num">{q.data ? `${q.data.total} 个视频` : ""}</span>
            <IconButton label="重新扫描文件夹" onClick={scanNow}><RefreshCw className="size-4" /></IconButton>
          </div>
        </div>
      </div>

      <div className="mx-auto max-w-[1680px] pb-24 pt-2" style={{ paddingLeft: pad, paddingRight: pad }}>
        {q.isLoading ? (
          <div className="grid gap-[14px] pt-4" style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))` }}>
            {Array.from({ length: cols * 2 }).map((_, i) => <Skeleton key={i} className="rounded-[16px]" />)}
          </div>
        ) : items.length === 0 ? (
          <EmptyState
            icon={<Clapperboard />}
            title={f.q || f.status || f.project || f.folder ? "没有符合条件的视频" : "视频库是空的"}
            description={f.q || f.status ? "换个筛选条件试试。" : "生成的视频、以及 ComfyUI 输出文件夹里的视频都会出现在这里（只读索引，不移动文件）。"}
            action={f.q || f.status || f.project || f.folder ? <Button onClick={() => setF({ q: "", status: "", project: "", folder: "", mode: "", rating: 0 })}>清除筛选</Button> : <Button variant="primary" onClick={() => nav("/")}>去创作</Button>}
          />
        ) : (
          <div style={{ height: virt.getTotalSize(), position: "relative" }}>
            {virt.getVirtualItems().map((vr) => {
              const row = rows[vr.index];
              return (
                <div key={row.key} data-index={vr.index} style={{ position: "absolute", top: 0, left: 0, right: 0, transform: `translateY(${vr.start}px)` }}>
                  {row.type === "header" ? (
                    <div className="flex h-[46px] items-end pb-2.5">
                      <span className="text-[14px] font-semibold text-ink">{row.label}</span>
                      <span className="num ml-2 text-[12px] text-ink-4">{row.count}</span>
                    </div>
                  ) : (
                    <div className="grid" style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))`, gap, paddingBottom: gap }}>
                      {row.items.map((v) => (
                        <VideoCard key={v.id} v={v} selected={sel.has(v.id)} selecting={sel.size > 0} onOpen={onOpen} onSelect={onSelect} />
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>

      <AnimatePresence>
        {sel.size > 0 && (
          <motion.div
            initial={{ y: 80, opacity: 0 }}
            animate={{ y: 0, opacity: 1 }}
            exit={{ y: 80, opacity: 0 }}
            transition={{ type: "spring", stiffness: 420, damping: 34 }}
            className="fixed bottom-6 left-1/2 z-40 flex -translate-x-1/2 items-center gap-2 rounded-[16px] border border-edge-2 bg-raised px-3 py-2 shadow-[var(--shadow-pop)]"
          >
            <span className="num px-2 text-[13px] text-ink-2">已选 {sel.size}</span>
            <div className="h-5 w-px bg-edge-2" />
            <Stars value={0} onChange={(r) => bulk({ patch: { rating: r } }, `已给 ${sel.size} 个视频打 ${r} 星`)} size={16} />
            <IconButton label="采用" onClick={() => bulk({ patch: { status: "adopted" } }, "已标为采用")}><ThumbsUp className="size-4" /></IconButton>
            <IconButton label="废弃" onClick={() => bulk({ patch: { status: "rejected" } }, "已标为废弃")}><ThumbsDown className="size-4" /></IconButton>
            <IconButton label="收藏" onClick={() => bulk({ patch: { favorite: true } }, "已收藏")}><Heart className="size-4" /></IconButton>
            <Popover
              side="top"
              trigger={<span><IconButton label="加入项目"><FolderKanban className="size-4" /></IconButton></span>}
              className="w-56 p-1.5"
            >
              {(facets?.projects ?? []).map((p) => (
                <button key={p.id} onClick={() => bulk({ patch: { project_id: p.id } }, `已加入「${p.name}」`)} className="w-full truncate rounded-[8px] px-3 py-2 text-left text-[13px] text-ink-2 hover:bg-white/[0.06]">
                  {p.name}
                </button>
              ))}
              {!facets?.projects?.length && <div className="px-3 py-2 text-[12px] text-ink-4">还没有项目</div>}
            </Popover>
            {sel.size >= 2 && sel.size <= 4 && (
              <Button size="sm" variant="soft" icon={<Columns2 className="size-4" />} onClick={() => nav(`/compare?ids=${[...sel].join(",")}`)}>
                对比
              </Button>
            )}
            {meta?.local && (
              <IconButton
                label="移到回收站"
                onClick={async () => {
                  if (await confirm({ title: `把 ${sel.size} 个视频移到回收站？`, description: "文件会进 Windows 回收站，可以从回收站恢复。只允许删除 ComfyUI 输出目录里的文件。", confirmText: "移到回收站", danger: true })) bulk({ action: "trash" }, "已移到回收站");
                }}
              >
                <Trash2 className="size-4" />
              </IconButton>
            )}
            <IconButton label="全选" onClick={() => setSel(new Set(items.map((x) => x.id)))}><CheckCheck className="size-4" /></IconButton>
            <IconButton label="取消选择" shortcut="Esc" onClick={() => setSel(new Set())}><X className="size-4" /></IconButton>
          </motion.div>
        )}
      </AnimatePresence>

      <AnimatePresence>{videoId && <ReviewOverlay key="review" videoId={videoId} list={items} />}</AnimatePresence>
    </div>
  );
}
