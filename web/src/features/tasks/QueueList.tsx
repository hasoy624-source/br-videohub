import { useEffect, useState } from "react";
import { DndContext, PointerSensor, KeyboardSensor, closestCenter, useSensor, useSensors, type DragEndEvent } from "@dnd-kit/core";
import { SortableContext, arrayMove, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { AnimatePresence, motion } from "motion/react";
import { ArrowLeftRight, ArrowUpToLine, Cloud, GripVertical, Monitor, MoreHorizontal, Pause, Play, Repeat, Trash2, X } from "lucide-react";
import { toast } from "sonner";
import type { Machine, QueueItem } from "@/stores/live";
import { patch, post } from "@/lib/api";
import { Badge } from "@/components/ui/feedback";
import { IconButton } from "@/components/ui/button";
import { Menu } from "@/components/ui/overlay";
import { fmtRange, fmtTime } from "@/lib/format";
import { cn } from "@/lib/cn";
import { ATT_LABEL, MODE_LABEL, type Mode } from "@/lib/types";

function Row({ it, index, machines }: { it: QueueItem; index: number; machines?: Machine[] }) {
  const mine = machines?.find((m) => m.id === (it.backend || "local"));
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: it.id });
  const act = async (fn: () => Promise<unknown>, ok?: string) => {
    try {
      await fn();
      if (ok) toast(ok);
    } catch (e) {
      toast.error((e as Error).message);
    }
  };
  return (
    <div
      ref={setNodeRef}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      className={cn(
        "group flex items-center gap-3 rounded-[12px] border border-edge bg-surface px-3 py-2.5 transition-shadow",
        isDragging && "z-10 border-lime-line/50 shadow-[var(--shadow-pop)]",
        it.hold && "opacity-60",
      )}
    >
      <button {...attributes} {...listeners} className="cursor-grab touch-none rounded p-1 text-ink-4 hover:text-ink-2 active:cursor-grabbing" aria-label="拖动排序">
        <GripVertical className="size-4" />
      </button>
      <span className="num w-5 text-center text-[12px] text-ink-4">{index + 1}</span>
      <div className="size-11 shrink-0 overflow-hidden rounded-[10px] border border-edge bg-sunken">
        {it.thumb ? <img src={it.thumb} alt="" className="size-full object-cover" loading="lazy" /> : <div className="grid-dots size-full" />}
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <span className="truncate text-[14px] font-medium text-ink">{it.title || "未命名"}</span>
          {it.hold && <Badge tone="warn">已暂缓</Badge>}
          {it.model_switch && <Badge tone="info">换模型</Badge>}
          {it.turbo && <Badge tone="warn">Turbo</Badge>}
        </div>
        <div className="mt-0.5 flex flex-wrap items-center gap-x-2 text-[12px] text-ink-4">
          {mine && (
            <span className={cn("flex items-center gap-1", mine.kind !== "local" ? "text-info" : "text-ink-3")}>
              {mine.kind !== "local" ? <Cloud className="size-3" /> : <Monitor className="size-3" />}
              {mine.name}
            </span>
          )}
          <span>{mine ? "· " : ""}{MODE_LABEL[it.mode as Mode] ?? it.mode}</span>
          {it.seconds ? <span>· {it.seconds} 秒</span> : null}
          {it.steps ? <span>· {it.steps} 步</span> : null}
          {it.attention ? <span>· {ATT_LABEL[it.attention] ?? it.attention}</span> : null}
        </div>
      </div>
      <div className="hidden text-right sm:block">
        <div className="num text-[13px] text-ink-2">{it.eta_start ? `${fmtTime(it.eta_start)} 开始` : it.hold ? "暂缓中" : "—"}</div>
        <div className="num text-[11px] text-ink-4">{it.eta_lo != null ? fmtRange(it.eta_lo, it.eta_hi) : ""}{it.eta_finish ? ` · ${fmtTime(it.eta_finish)} 完成` : ""}</div>
      </div>
      <div className="flex items-center gap-0.5 opacity-60 transition-opacity group-hover:opacity-100">
        <IconButton label="置顶" onClick={() => act(() => patch(`/api/jobs/${it.id}`, { top: true }))}>
          <ArrowUpToLine className="size-4" />
        </IconButton>
        <Menu
          trigger={
            <button className="flex size-8 items-center justify-center rounded-[8px] text-ink-3 hover:bg-white/[0.07] hover:text-ink" aria-label="更多">
              <MoreHorizontal className="size-4" />
            </button>
          }
          items={[
            it.hold
              ? { label: "恢复", icon: <Play />, onSelect: () => act(() => patch(`/api/jobs/${it.id}`, { hold: false })) }
              : { label: "暂缓（跳过，先跑后面的）", icon: <Pause />, onSelect: () => act(() => patch(`/api/jobs/${it.id}`, { hold: true })) },
            { label: "复制一份（换种子）", icon: <Repeat />, onSelect: () => act(() => post(`/api/jobs/${it.id}/retry`, { seed: "new" }), "已加入队列") },
            ...(machines ?? [])
              .filter((m) => m.id !== (it.backend || "local"))
              .map((m) => ({ label: `改到${m.name}上跑`, icon: <ArrowLeftRight />, onSelect: () => act(() => patch(`/api/jobs/${it.id}`, { backend: m.id }), `已改到${m.name}`) })),
            { type: "separator" },
            { label: "从队列移除", icon: <Trash2 />, danger: true, onSelect: () => act(() => post(`/api/jobs/${it.id}/cancel`, {}), "已移除") },
          ]}
        />
      </div>
    </div>
  );
}

export function QueueList({ items, machines }: { items: QueueItem[]; machines?: Machine[] }) {
  const [order, setOrder] = useState(items.map((i) => i.id));
  useEffect(() => setOrder(items.map((i) => i.id)), [items]);
  const byId = new Map(items.map((i) => [i.id, i]));
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 4 } }), useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }));
  const onEnd = async (e: DragEndEvent) => {
    if (!e.over || e.active.id === e.over.id) return;
    const from = order.indexOf(String(e.active.id));
    const to = order.indexOf(String(e.over.id));
    const next = arrayMove(order, from, to);
    setOrder(next);
    try {
      await post("/api/queue/reorder", { ids: next });
    } catch (err) {
      toast.error((err as Error).message);
    }
  };
  return (
    <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onEnd}>
      <SortableContext items={order} strategy={verticalListSortingStrategy}>
        <div className="flex flex-col gap-2">
          <AnimatePresence initial={false}>
            {order.map((id, i) => {
              const it = byId.get(id);
              if (!it) return null;
              return (
                <motion.div key={id} layout initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, height: 0 }} transition={{ duration: 0.2 }}>
                  <Row it={it} index={i} machines={machines} />
                </motion.div>
              );
            })}
          </AnimatePresence>
        </div>
      </SortableContext>
    </DndContext>
  );
}

export function ExternalList() {
  return null;
}

export const _x = X;
