import { memo, useRef, useState, type MouseEvent } from "react";
import { motion } from "motion/react";
import { Check, Heart, Play, Star, TriangleAlert } from "lucide-react";
import { cn } from "@/lib/cn";
import { fmtClock } from "@/lib/format";
import type { VideoItem } from "@/lib/types";

export function Stars({ value, onChange, size = 14, className }: { value: number; onChange?: (v: number) => void; size?: number; className?: string }) {
  const [hover, setHover] = useState(0);
  const shown = hover || value;
  return (
    <div className={cn("flex items-center gap-0.5", className)} onMouseLeave={() => setHover(0)}>
      {[1, 2, 3, 4, 5].map((i) => (
        <button
          key={i}
          type="button"
          disabled={!onChange}
          onMouseEnter={() => onChange && setHover(i)}
          onClick={(e) => {
            e.stopPropagation();
            onChange?.(value === i ? 0 : i);
          }}
          className={cn("transition-transform", onChange && "hover:scale-110")}
          aria-label={`${i} 星`}
        >
          <Star style={{ width: size, height: size }} className={cn(i <= shown ? "fill-lime text-lime" : "text-ink-4")} strokeWidth={1.8} />
        </button>
      ))}
    </div>
  );
}

const STATUS = {
  adopted: { label: "采用", cls: "bg-lime text-on-lime" },
  rejected: { label: "废弃", cls: "bg-bad/90 text-white" },
  pending: null,
} as const;

export const VideoCard = memo(function VideoCard({
  v,
  selected,
  onOpen,
  onSelect,
  selecting,
}: {
  v: VideoItem;
  selected: boolean;
  selecting: boolean;
  onOpen: (v: VideoItem) => void;
  onSelect: (v: VideoItem, e: MouseEvent) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [frame, setFrame] = useState<number | null>(null);
  const n = v.sprite_n ?? 0;
  const cols = v.sprite_cols ?? 1;
  const rows = v.sprite_rows ?? 1;
  const onMove = (e: MouseEvent) => {
    if (!v.sprite_url || !n || !box.current) return;
    const r = box.current.getBoundingClientRect();
    const x = Math.min(0.999, Math.max(0, (e.clientX - r.left) / r.width));
    setFrame(Math.floor(x * n));
  };
  const status = STATUS[v.status];
  const title = v.title || v.prompt_excerpt?.split("\n").find((l) => l.trim() && !/^[a-z_]+:\s*$/.test(l.trim()))?.replace(/^[a-z_]+:\s*/, "") || v.name;
  return (
    <motion.div
      layout="position"
      className={cn(
        "group relative overflow-hidden rounded-[16px] border bg-surface transition-[border-color,transform,box-shadow] duration-200",
        selected ? "border-lime shadow-[0_0_0_1px_var(--color-lime)]" : "border-edge hover:-translate-y-0.5 hover:border-edge-3 hover:shadow-[var(--shadow-pop)]",
      )}
    >
      <div
        ref={box}
        className="relative aspect-video cursor-pointer overflow-hidden bg-sunken"
        onMouseMove={onMove}
        onMouseLeave={() => setFrame(null)}
        onClick={(e) => (selecting || e.ctrlKey || e.metaKey || e.shiftKey ? onSelect(v, e) : onOpen(v))}
      >
        {v.poster_url ? (
          <img src={v.poster_url} alt="" loading="lazy" className={cn("absolute inset-0 size-full object-cover transition-opacity duration-150", frame != null && v.sprite_url && "opacity-0")} />
        ) : (
          <div className="grid-dots absolute inset-0" />
        )}
        {frame != null && v.sprite_url && (
          <div
            className="absolute inset-0"
            style={{
              backgroundImage: `url(${v.sprite_url})`,
              backgroundSize: `${cols * 100}% ${rows * 100}%`,
              backgroundPosition: `${cols > 1 ? ((frame % cols) / (cols - 1)) * 100 : 0}% ${rows > 1 ? (Math.floor(frame / cols) / (rows - 1)) * 100 : 0}%`,
            }}
          />
        )}
        {frame != null && n > 0 && (
          <div className="absolute inset-x-0 bottom-0 h-[3px] bg-black/40">
            <div className="h-full bg-lime" style={{ width: `${((frame + 1) / n) * 100}%` }} />
          </div>
        )}
        <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-black/60 via-transparent to-black/20 opacity-70" />
        <span className="num absolute bottom-2 right-2 rounded-[6px] bg-black/70 px-1.5 py-0.5 text-[11px] font-medium text-white">{fmtClock(v.duration)}</span>
        {status && <span className={cn("absolute left-2 top-2 rounded-[6px] px-1.5 py-0.5 text-[11px] font-semibold", status.cls)}>{status.label}</span>}
        {v.missing ? (
          <span className="absolute left-2 top-2 flex items-center gap-1 rounded-[6px] bg-warn px-1.5 py-0.5 text-[11px] font-semibold text-black">
            <TriangleAlert className="size-3" />文件不见了
          </span>
        ) : null}
        <button
          onClick={(e) => {
            e.stopPropagation();
            onSelect(v, e);
          }}
          className={cn(
            "absolute right-2 top-2 flex size-6 items-center justify-center rounded-full border-2 transition",
            selected ? "border-lime bg-lime text-on-lime" : "border-white/70 bg-black/30 text-transparent opacity-0 group-hover:opacity-100",
            selecting && "opacity-100",
          )}
          aria-label="选择"
        >
          <Check className="size-3.5" strokeWidth={3} />
        </button>
        <span className="absolute inset-0 flex items-center justify-center opacity-0 transition group-hover:opacity-100">
          {frame == null && <Play className="size-8 fill-white/90 text-white/90 drop-shadow" />}
        </span>
      </div>
      <div className="px-3 pb-2.5 pt-2">
        <div className="flex items-start justify-between gap-2">
          <div className="line-clamp-1 text-[13px] font-medium text-ink-2" title={title}>{title}</div>
          {v.favorite ? <Heart className="mt-0.5 size-3.5 shrink-0 fill-bad text-bad" /> : null}
        </div>
        <div className="mt-1 flex items-center justify-between gap-2">
          <div className="num truncate text-[11px] text-ink-4">
            {v.width}×{v.height}
            {v.params?.attention && v.params.attention !== "dense" ? ` · ${v.params.attention === "int8" ? "INT8" : "INT8+稀疏"}` : ""}
            {v.run_seconds ? ` · ${v.run_exact ? "" : "约"}${fmtClock(v.run_seconds)}` : ""}
          </div>
          {v.rating ? <Stars value={v.rating} size={11} /> : null}
        </div>
      </div>
    </motion.div>
  );
});
