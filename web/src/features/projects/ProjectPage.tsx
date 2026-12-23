import { useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { DndContext, PointerSensor, closestCenter, useSensor, useSensors, type DragEndEvent } from "@dnd-kit/core";
import { SortableContext, arrayMove, rectSortingStrategy, useSortable } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { motion } from "motion/react";
import { ArrowLeft, ChevronDown, Clapperboard, Images, ListPlus, Loader2, MoreHorizontal, Play, Plus, Sparkles, Trash2, TriangleAlert } from "lucide-react";
import { toast } from "sonner";
import { del, get, patch, post } from "@/lib/api";
import { useLive } from "@/stores/live";
import { Page, StatBar } from "@/components/ui/page";
import { Button } from "@/components/ui/button";
import { Badge, EmptyState, ProgressRing, Skeleton } from "@/components/ui/feedback";
import { Menu } from "@/components/ui/overlay";
import { Segmented } from "@/components/ui/controls";
import { confirm } from "@/components/ui/confirm";
import { fmtClock, fmtDur, fmtPct } from "@/lib/format";
import { cn } from "@/lib/cn";
import { ShotDrawer, type Shot } from "./ShotDrawer";
import { AssemblePanel } from "./AssemblePanel";

type Board = {
  project: { id: string; name: string; description: string; source_dir?: string | null; defaults: Record<string, any> };
  episodes: { id: string; title: string; number: number | null; shots: Shot[] }[];
  loose: Shot[];
  stats: { jobs_ok: number; jobs_failed: number; gpu_s: number; energy_wh: number; avg_job_s: number | null; success_rate: number | null; shots: number; picked: number; videos: number; adopted: number; rejected: number };
};

const STATUS: Record<Shot["status"], { label: string; tone: "neutral" | "lime" | "ok" | "warn" | "bad" | "info" }> = {
  empty: { label: "未生成", tone: "neutral" },
  queued: { label: "排队中", tone: "info" },
  running: { label: "生成中", tone: "lime" },
  review: { label: "待审", tone: "warn" },
  picked: { label: "已采用", tone: "ok" },
  failed: { label: "失败", tone: "bad" },
};

/** One line that tells shots apart: the summary section of a six-section prompt, else the start of the text. */
function excerpt(prompt: string): string {
  const m = /^summary:\s*\n([\s\S]*?)(?=\n[a-z_]+:\s*(?:\n|$))/m.exec(prompt);
  const text = (m ? m[1] : prompt.replace(/^[a-z_]+:\s*$/gm, "")).replace(/\[reference generation\]\s*/i, "").replace(/\s+/g, " ").trim();
  return text.slice(0, 140);
}

function ShotCard({ s, onOpen }: { s: Shot; onOpen: () => void }) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: s.id });
  const progress = useLive((st) => (s.active_jobs[0] ? st.progress[s.active_jobs[0]] : undefined));
  const picked = s.takes.find((t) => t.id === s.picked_video_id);
  const cover = picked ?? s.takes[0];
  const st = STATUS[s.status];
  return (
    <div
      ref={setNodeRef}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      {...attributes}
      {...listeners}
      onClick={onOpen}
      className={cn(
        "group cursor-pointer overflow-hidden rounded-[12px] border bg-surface transition-[border-color,box-shadow,transform]",
        isDragging ? "z-10 border-lime-line shadow-[var(--shadow-pop)]" : s.status === "picked" ? "border-ok/30 hover:border-ok/60" : "border-edge hover:border-edge-3",
      )}
    >
      <div className="relative aspect-video bg-sunken">
        {cover ? (
          <img src={cover.poster_url} alt="" className="size-full object-cover" loading="lazy" draggable={false} />
        ) : (
          // not generated yet: a quiet placeholder with the references it will use, not a big dimmed photo
          <div className="grid-dots flex size-full items-end p-2">
            <div className="flex -space-x-1.5">
              {s.refs.filter((r) => r.asset?.kind === "image").slice(0, 5).map((r) => (
                <img key={r.asset!.id} src={r.asset!.thumb} alt="" className="size-7 rounded-[6px] border border-base object-cover opacity-80" loading="lazy" draggable={false} />
              ))}
            </div>
          </div>
        )}
        {(s.status === "running" || s.status === "queued") && (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-1.5 bg-black/50">
            <ProgressRing value={progress?.pct ?? 0} size={36} stroke={3.5} indeterminate={!progress} />
            <span className="text-[11px] text-lime">{progress ? `${Math.round(progress.pct * 100)}% · ${progress.phase_text}` : "排队中"}</span>
          </div>
        )}
        <span className="absolute left-2 top-2"><Badge tone={st.tone} dot={s.status === "running"} className="border-transparent bg-black/70 backdrop-blur-sm">{st.label}{s.status === "review" ? ` · ${s.takes.length}` : ""}</Badge></span>
        {s.takes.length > 1 && s.status !== "review" && <span className="num absolute right-2 top-2 rounded bg-black/70 px-1.5 text-[11px] text-white">{s.takes.length} 版</span>}
        {s.source_changed && <TriangleAlert className="absolute bottom-2 right-2 size-4 text-warn" />}
      </div>
      <div className="p-3">
        <div className="flex items-center gap-2 leading-5">
          <span className="num shrink-0 text-[12px] font-medium text-lime">{s.code}</span>
          <span className="truncate text-[13px] text-ink">{s.title}</span>
          <span className="num ml-auto shrink-0 text-[12px] text-ink-4">{s.seconds} 秒</span>
        </div>
        <div className="mt-1 line-clamp-2 h-9 text-[12px] leading-[18px] text-ink-4">{excerpt(s.prompt) || "还没有提示词"}</div>
      </div>
    </div>
  );
}

function ShotGrid({ shots, episodeId, onOpen }: { shots: Shot[]; episodeId: string | null; onOpen: (id: string) => void }) {
  const qc = useQueryClient();
  const [order, setOrder] = useState<string[] | null>(null);
  const ids = order ?? shots.map((s) => s.id);
  const by = new Map(shots.map((s) => [s.id, s]));
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }));
  const onEnd = async (e: DragEndEvent) => {
    if (!e.over || e.active.id === e.over.id) return;
    const next = arrayMove(ids, ids.indexOf(String(e.active.id)), ids.indexOf(String(e.over.id)));
    setOrder(next);
    try {
      await post("/api/shots/reorder", { ids: next, episode_id: episodeId ?? "" });
      await qc.invalidateQueries({ queryKey: ["project"] });
    } finally {
      setOrder(null);
    }
  };
  return (
    <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onEnd}>
      <SortableContext items={ids} strategy={rectSortingStrategy}>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-6">
          {ids.map((id) => by.get(id)).filter(Boolean).map((s) => <ShotCard key={s!.id} s={s!} onOpen={() => onOpen(s!.id)} />)}
        </div>
      </SortableContext>
    </DndContext>
  );
}

export function ProjectPage() {
  const { projectId } = useParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["project", projectId], queryFn: () => get<Board>(`/api/projects/${projectId}`), refetchInterval: 8000 });
  const [tab, setTab] = useState<"board" | "assemble">("board");
  const [shot, setShot] = useState<string | null>(null);
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const b = q.data;
  const all = useMemo(() => (b ? [...b.episodes.flatMap((e) => e.shots), ...b.loose] : []), [b]);
  if (q.isLoading) return <Page><Skeleton className="h-28 rounded-[20px]" /><Skeleton className="mt-4 h-96 rounded-[20px]" /></Page>;
  if (!b) return <Page><EmptyState title="项目不存在" action={<Button onClick={() => nav("/projects")}>回到项目列表</Button>} /></Page>;
  const st = b.stats;
  const todo = all.filter((s) => s.status === "empty" || s.status === "failed");
  const addEpisode = async () => {
    const n = b.episodes.length + 1;
    await post(`/api/projects/${b.project.id}/episodes`, { title: `第${n}集`, number: n });
    qc.invalidateQueries({ queryKey: ["project", projectId] });
  };
  const addShot = async (episodeId: string | null) => {
    const s = await post<Shot>(`/api/projects/${b.project.id}/shots`, { episode_id: episodeId, title: "新片段", seconds: 10 });
    await qc.invalidateQueries({ queryKey: ["project", projectId] });
    setShot(s.id);
  };
  const genAll = async (shots: Shot[]) => {
    if (!shots.length) return;
    const ok = await confirm({ title: `把 ${shots.length} 个片段都排进队列？`, description: "每个片段生成 1 个版本，参数用项目默认值。队列会按顺序跑；可以随时在任务页暂停或调整顺序。", confirmText: "全部排队" });
    if (!ok) return;
    try {
      const r = await post<{ queued: number; errors: { shot: string; error: string }[] }>(`/api/projects/${b.project.id}/generate`, { shot_ids: shots.map((s) => s.id) });
      toast.success(`已排队 ${r.queued} 个`, { description: r.errors.length ? `${r.errors.length} 个没排上：${r.errors.map((e) => e.shot).join("、")}` : undefined, action: { label: "去任务页", onClick: () => nav("/tasks") } });
      qc.invalidateQueries({ queryKey: ["project", projectId] });
    } catch (e) {
      toast.error((e as Error).message);
    }
  };
  return (
    <Page wide>
      <div className="mb-5 flex min-h-9 flex-wrap items-center gap-x-3 gap-y-2">
        <button onClick={() => nav("/projects")} className="-ml-1.5 flex size-9 shrink-0 items-center justify-center rounded-[10px] text-ink-3 transition-colors hover:bg-white/[0.06] hover:text-ink" aria-label="回到项目列表">
          <ArrowLeft className="size-5" />
        </button>
        <input
          defaultValue={b.project.name}
          aria-label="项目名称"
          title={b.project.description || (b.project.source_dir ? `来自 ${b.project.source_dir}` : undefined)}
          onBlur={(e) => e.target.value.trim() && e.target.value !== b.project.name && patch(`/api/projects/${b.project.id}`, { name: e.target.value.trim() }).then(() => qc.invalidateQueries({ queryKey: ["projects"] }))}
          className="h-9 min-w-[200px] flex-1 truncate bg-transparent text-[20px] font-semibold tracking-tight outline-none"
        />
        <div className="flex flex-wrap items-center gap-2">
          {todo.length > 0 && <Button variant="primary" icon={<Sparkles className="size-4" />} onClick={() => genAll(todo)}>生成 {todo.length} 个未完成片段</Button>}
          <Button icon={<ListPlus className="size-4" />} onClick={addEpisode}>加一集</Button>
          <Menu
            trigger={<button className="flex size-9 items-center justify-center rounded-[10px] border border-edge-2 bg-raised-2 text-ink-2 hover:text-ink" aria-label="更多"><MoreHorizontal className="size-4" /></button>}
            items={[
              { label: "看这个项目的视频", icon: <Clapperboard />, onSelect: () => nav(`/library?project=${b.project.id}`) },
              { label: "看这个项目的素材", icon: <Images />, onSelect: () => nav(`/assets?project=${b.project.id}`) },
              { type: "separator" },
              { label: "删除项目（保留视频）", icon: <Trash2 />, danger: true, onSelect: async () => { if (await confirm({ title: "删除这个项目？", description: "只删项目、分集和片段的记录。视频文件和视频库里的条目都保留（会变成未归档）。", confirmText: "删除项目", danger: true })) { await del(`/api/projects/${b.project.id}`); qc.invalidateQueries({ queryKey: ["projects"] }); nav("/projects"); } } },
            ]}
          />
        </div>
      </div>

      <StatBar
        items={[
          {
            label: "已采用 / 片段",
            value: `${st.picked} / ${st.shots}`,
            lead: (
              <ProgressRing value={st.shots ? st.picked / st.shots : 0} size={40} stroke={4}>
                <span className="num text-[11px]">{st.shots ? Math.round((st.picked / st.shots) * 100) : 0}%</span>
              </ProgressRing>
            ),
          },
          { label: "视频", value: st.videos, sub: `采用 ${st.adopted} · 废弃 ${st.rejected}` },
          { label: "累计 GPU 时长", value: fmtClock(st.gpu_s), sub: st.avg_job_s ? `平均每条 ${fmtDur(st.avg_job_s, true)}` : "—" },
          { label: "成功率", value: st.success_rate != null ? fmtPct(st.success_rate) : "—", sub: `${st.jobs_ok} 成功 · ${st.jobs_failed} 失败`, tone: st.jobs_failed ? "warn" : undefined },
          { label: "耗电", value: `${st.energy_wh} Wh`, sub: "生成期间显卡的能耗" },
        ]}
      />

      <div className="mb-4 mt-6 flex items-center justify-between gap-3">
        <Segmented value={tab} onChange={setTab} options={[{ value: "board", label: "分镜" }, { value: "assemble", label: "成片" }]} />
        <span className="hidden truncate text-[12px] text-ink-4 sm:block">{tab === "board" ? "拖动卡片调整顺序，点开卡片编辑和挑版本" : "每集按顺序用已采用的版本拼成一条"}</span>
      </div>

      {tab === "board" ? (
        <div className="flex flex-col gap-8">
          {b.episodes.map((ep) => {
            const open = !collapsed.has(ep.id);
            const picked = ep.shots.filter((s) => s.status === "picked").length;
            return (
              <motion.section key={ep.id} layout="position">
                <div className="mb-3 flex h-7 items-center gap-3">
                  <button onClick={() => setCollapsed((c) => { const n = new Set(c); n.has(ep.id) ? n.delete(ep.id) : n.add(ep.id); return n; })} className="flex items-center gap-1.5">
                    <ChevronDown className={cn("size-4 text-ink-4 transition-transform", !open && "-rotate-90")} />
                    <span className="text-[14px] font-semibold">{ep.title}</span>
                  </button>
                  <span className="num text-[12px] text-ink-4">{picked}/{ep.shots.length} 已采用 · {fmtDur(ep.shots.reduce((a, s) => a + s.seconds, 0), true)}</span>
                  <div className="ml-auto flex items-center gap-1">
                    {ep.shots.some((s) => s.status === "empty" || s.status === "failed") && (
                      <Button size="xs" variant="soft" icon={<Play className="size-3" />} onClick={() => genAll(ep.shots.filter((s) => s.status === "empty" || s.status === "failed"))}>生成本集</Button>
                    )}
                    <Button size="xs" variant="ghost" icon={<Plus className="size-3.5" />} onClick={() => addShot(ep.id)}>片段</Button>
                  </div>
                </div>
                {open && (ep.shots.length ? <ShotGrid shots={ep.shots} episodeId={ep.id} onOpen={setShot} /> : <div className="rounded-[16px] border border-dashed border-edge-2 py-8 text-center text-[13px] text-ink-4">这一集还没有片段</div>)}
              </motion.section>
            );
          })}
          {(b.loose.length > 0 || !b.episodes.length) && (
            <section>
              <div className="mb-3 flex h-7 items-center gap-3">
                <span className="text-[14px] font-semibold">{b.episodes.length ? "未分集" : "片段"}</span>
                <Button size="xs" variant="ghost" icon={<Plus className="size-3.5" />} onClick={() => addShot(null)} className="ml-auto">片段</Button>
              </div>
              {b.loose.length ? <ShotGrid shots={b.loose} episodeId={null} onOpen={setShot} /> : (
                <EmptyState icon={<Clapperboard />} title="还没有片段" description="加一集、加片段，或者回到项目列表用「导入剧本文件夹」一次建好。" action={<Button variant="primary" icon={<Plus className="size-4" />} onClick={() => addShot(null)}>新建片段</Button>} className="py-10" />
              )}
            </section>
          )}
        </div>
      ) : (
        <div className="flex flex-col gap-4">
          {b.episodes.length ? b.episodes.map((ep) => <AssemblePanel key={ep.id} episodeId={ep.id} />) : <EmptyState title="还没有分集" description="成片按集拼接。先加一集，把片段放进去。" />}
        </div>
      )}
      <ShotDrawer shotId={shot} onClose={() => { setShot(null); qc.invalidateQueries({ queryKey: ["project", projectId] }); }} />
      {q.isFetching && <Loader2 className="fixed bottom-4 right-4 size-4 animate-spin text-ink-4" />}
    </Page>
  );
}
