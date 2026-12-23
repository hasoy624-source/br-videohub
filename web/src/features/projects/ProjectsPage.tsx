import { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { motion } from "motion/react";
import { Clapperboard, FolderInput, FolderKanban, Plus, Zap } from "lucide-react";
import { toast } from "sonner";
import { get, post } from "@/lib/api";
import { Page, PageHeader } from "@/components/ui/page";
import { Button } from "@/components/ui/button";
import { Badge, EmptyState, ProgressRing, Skeleton } from "@/components/ui/feedback";
import { Dialog } from "@/components/ui/overlay";
import { Input, Textarea } from "@/components/ui/controls";
import { fmtAgo, fmtClock, fmtDur } from "@/lib/format";
import { useMeta } from "@/lib/meta";
import { ImportWizard } from "./ImportWizard";

export type ProjectRow = {
  id: string;
  name: string;
  description: string;
  updated_at: number;
  shots: number;
  picked: number;
  seconds: number;
  videos: number;
  gpu_s: number;
  active: number;
  energy_wh: number;
  covers: string[];
  source_dir?: string | null;
};

function Collage({ covers }: { covers: string[] }) {
  if (!covers.length) return <div className="grid-dots flex size-full items-center justify-center text-ink-4"><FolderKanban className="size-8" /></div>;
  if (covers.length === 1) return <img src={covers[0]} alt="" className="size-full object-cover" loading="lazy" />;
  return (
    <div className="grid size-full grid-cols-2 grid-rows-2 gap-[2px]">
      {[0, 1, 2, 3].map((i) => (covers[i] ? <img key={i} src={covers[i]} alt="" className="size-full object-cover" loading="lazy" /> : <div key={i} className="bg-sunken" />))}
    </div>
  );
}

export function NewProjectDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");
  const [busy, setBusy] = useState(false);
  const nav = useNavigate();
  const qc = useQueryClient();
  useEffect(() => { if (open) { setName(""); setDesc(""); } }, [open]);
  const create = async () => {
    setBusy(true);
    try {
      const p = await post<{ id: string }>("/api/projects", { name: name.trim(), description: desc.trim() });
      qc.invalidateQueries({ queryKey: ["projects"] });
      onOpenChange(false);
      nav(`/projects/${p.id}`);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title="新建项目" footer={<><Button variant="ghost" onClick={() => onOpenChange(false)}>取消</Button><Button variant="primary" loading={busy} disabled={!name.trim()} onClick={create}>创建</Button></>}>
      <div className="flex flex-col gap-3">
        <Input autoFocus placeholder="项目名称" value={name} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === "Enter" && name.trim() && create()} />
        <Textarea rows={3} placeholder="简介（可选）" value={desc} onChange={(e) => setDesc(e.target.value)} />
      </div>
    </Dialog>
  );
}

export function ProjectsPage() {
  const nav = useNavigate();
  const [sp, setSp] = useSearchParams();
  const meta = useMeta().data;
  const q = useQuery({ queryKey: ["projects"], queryFn: () => get<{ items: ProjectRow[] }>("/api/projects") });
  const [importOpen, setImportOpen] = useState(sp.get("import") === "1");
  const [newOpen, setNewOpen] = useState(false);
  useEffect(() => {
    if (sp.get("import") === "1") {
      setImportOpen(true);
      sp.delete("import");
      setSp(sp, { replace: true });
    }
  }, [sp, setSp]);
  const items = q.data?.items ?? [];
  return (
    <Page>
      <PageHeader
        title="项目"
        note="按集和片段管理，每个片段选一个版本采用，最后拼成整集"
        actions={
          <>
            {meta?.local && <Button icon={<FolderInput className="size-4" />} onClick={() => setImportOpen(true)}>导入剧本文件夹</Button>}
            <Button variant="primary" icon={<Plus className="size-4" />} onClick={() => setNewOpen(true)}>新建项目</Button>
          </>
        }
      />
      {q.isLoading ? (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-[300px] rounded-[20px]" />)}</div>
      ) : !items.length ? (
        <div className="card">
          <EmptyState
            icon={<FolderKanban />}
            title="还没有项目"
            description="可以新建一个空项目，或者直接导入剧本文件夹，一次建好分集和片段，自动匹配参考图。"
            action={<>{meta?.local && <Button icon={<FolderInput className="size-4" />} onClick={() => setImportOpen(true)}>导入剧本文件夹</Button>}<Button variant="primary" icon={<Plus className="size-4" />} onClick={() => setNewOpen(true)}>新建项目</Button></>}
          />
        </div>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {items.map((p, i) => {
            const pct = p.shots ? p.picked / p.shots : 0;
            return (
              <motion.button
                key={p.id}
                initial={{ opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: i * 0.04 }}
                onClick={() => nav(`/projects/${p.id}`)}
                className="group overflow-hidden rounded-[20px] border border-edge bg-surface text-left transition hover:-translate-y-0.5 hover:border-edge-3 hover:shadow-[var(--shadow-pop)]"
              >
                <div className="relative aspect-[16/9] overflow-hidden bg-sunken">
                  <div className="size-full transition duration-300 group-hover:scale-[1.02]"><Collage covers={p.covers} /></div>
                  {p.active > 0 && <span className="absolute left-3 top-3"><Badge tone="lime" dot>{p.active} 个任务进行中</Badge></span>}
                </div>
                <div className="flex items-start gap-3 p-4">
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-[16px] font-semibold">{p.name}</div>
                    <div className="mt-0.5 line-clamp-1 text-[13px] text-ink-4">{p.description || (p.source_dir ? `来自 ${p.source_dir}` : "没有简介")}</div>
                    <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-ink-3">
                      <span className="flex items-center gap-1"><Clapperboard className="size-3.5" />{p.videos} 个视频</span>
                      <span className="num">{fmtDur(p.seconds, true)}</span>
                      {p.gpu_s ? <span className="num">GPU {fmtClock(p.gpu_s)}</span> : null}
                      {p.energy_wh ? <span className="num flex items-center gap-1"><Zap className="size-3" />{p.energy_wh} Wh</span> : null}
                    </div>
                  </div>
                  <ProgressRing value={pct} size={46} stroke={4}>
                    <span className="num text-[11px] text-ink-2">{p.picked}/{p.shots}</span>
                  </ProgressRing>
                </div>
                <div className="border-t border-edge px-4 py-2 text-[12px] text-ink-4">更新于 {fmtAgo(p.updated_at)}</div>
              </motion.button>
            );
          })}
        </div>
      )}
      <ImportWizard open={importOpen} onOpenChange={setImportOpen} />
      <NewProjectDialog open={newOpen} onOpenChange={setNewOpen} />
    </Page>
  );
}
