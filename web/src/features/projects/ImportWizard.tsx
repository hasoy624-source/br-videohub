import { useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, ChevronRight, FileText, Folder, FolderOpen, HardDrive, ImageOff, Loader2, XCircle } from "lucide-react";
import { toast } from "sonner";
import { get, post } from "@/lib/api";
import { Dialog } from "@/components/ui/overlay";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/controls";
import { Badge } from "@/components/ui/feedback";
import { fmtDur } from "@/lib/format";
import { cn } from "@/lib/cn";

type Listing = { path: string; parent: string | null; dirs: { name: string; path: string }[]; has_manifest: boolean; has_prompts?: boolean };
type Plan = {
  folder: string;
  name: string;
  manifest: string | null;
  episodes: { number: number | null; title: string; shots: { code: string; title: string; file: string; seconds: number; frames: number; words: number; refs: { name: string; found: boolean; kind: string }[]; takes: string[]; ok: boolean }[] }[];
  total_shots: number;
  total_seconds: number;
  missing_refs: string[];
  existing_takes: number;
  warnings: string[];
};

export function FolderBrowser({ value, onPick }: { value: string; onPick: (p: string) => void }) {
  const [cur, setCur] = useState(value || "");
  const [data, setData] = useState<Listing | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let alive = true;
    get<Listing>(`/api/fs/list?path=${encodeURIComponent(cur)}`)
      .then((d) => alive && (setData(d), setErr(null)))
      .catch((e) => alive && setErr(e.message));
    return () => {
      alive = false;
    };
  }, [cur]);
  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center gap-1 overflow-x-auto text-[12px] text-ink-3">
        <button onClick={() => setCur("")} className="flex items-center gap-1 rounded px-1.5 py-0.5 hover:bg-white/[0.06]"><HardDrive className="size-3.5" />此电脑</button>
        {cur.split("\\").filter(Boolean).map((seg, i, arr) => (
          <span key={i} className="flex items-center gap-1">
            <ChevronRight className="size-3 text-ink-4" />
            <button onClick={() => setCur(arr.slice(0, i + 1).join("\\") + (i === 0 ? "\\" : ""))} className="whitespace-nowrap rounded px-1.5 py-0.5 hover:bg-white/[0.06]">{seg}</button>
          </span>
        ))}
      </div>
      <div className="h-[240px] overflow-y-auto rounded-[12px] border border-edge bg-sunken p-1">
        {err && <div className="p-3 text-[12px] text-bad">{err}</div>}
        {data?.dirs.map((d) => (
          <button key={d.path} onDoubleClick={() => setCur(d.path)} onClick={() => setCur(d.path)} className="flex w-full items-center gap-2 rounded-[8px] px-2.5 py-1.5 text-left text-[13px] text-ink-2 hover:bg-white/[0.06]">
            <Folder className="size-4 text-ink-4" />
            <span className="truncate">{d.name}</span>
          </button>
        ))}
        {data && !data.dirs.length && <div className="p-3 text-[12px] text-ink-4">这个文件夹里没有子文件夹</div>}
      </div>
      <div className="flex items-center justify-between gap-2">
        <div className="min-w-0 truncate text-[12px] text-ink-4">
          {data?.has_manifest ? <span className="text-ok">✓ 有 上传清单.json</span> : data?.has_prompts ? <span className="text-warn">有 提示词 文件夹，但没有清单</span> : "选择包含 上传清单.json 的剧本文件夹"}
        </div>
        <Button size="sm" variant={data?.has_manifest ? "primary" : "secondary"} icon={<FolderOpen className="size-4" />} onClick={() => onPick(cur)} disabled={!cur}>
          用这个文件夹
        </Button>
      </div>
    </div>
  );
}

export function ImportWizard({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const [folder, setFolder] = useState("");
  const [browse, setBrowse] = useState(false);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const nav = useNavigate();
  const qc = useQueryClient();
  useEffect(() => {
    if (!open) {
      setFolder("");
      setPlan(null);
      setBrowse(false);
    }
  }, [open]);
  const scan = async (f = folder) => {
    setBusy(true);
    try {
      const p = await post<Plan>("/api/projects/import/scan", { folder: f });
      setPlan(p);
      setName(p.name);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const apply = async () => {
    setBusy(true);
    try {
      const p = await post<{ id: string }>("/api/projects/import/apply", { folder, name });
      qc.invalidateQueries({ queryKey: ["projects"] });
      toast.success(`已创建项目「${name}」`);
      onOpenChange(false);
      nav(`/projects/${p.id}`);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      width={760}
      title="导入剧本文件夹"
      description="读取 上传清单.json 和 提示词\\*.txt，建成 项目 → 分集 → 片段，参考图自动对上。原文件夹只读，不会被改动。"
      footer={
        plan ? (
          <>
            <Button variant="ghost" onClick={() => setPlan(null)}>上一步</Button>
            <Button variant="primary" loading={busy} onClick={apply} disabled={!name.trim() || !plan.total_shots}>
              创建项目（{plan.total_shots} 个片段）
            </Button>
          </>
        ) : (
          <>
            <Button variant="ghost" onClick={() => onOpenChange(false)}>取消</Button>
            <Button variant="primary" loading={busy} onClick={() => scan()} disabled={!folder.trim()}>预演</Button>
          </>
        )
      }
    >
      {!plan ? (
        <div className="flex flex-col gap-3">
          <div className="flex gap-2">
            <Input value={folder} onChange={(e) => setFolder(e.target.value)} placeholder="剧本文件夹路径" className="flex-1" icon={<Folder />} />
            <Button onClick={() => setBrowse((b) => !b)}>{browse ? "收起" : "浏览…"}</Button>
          </div>
          {browse && <FolderBrowser value={folder} onPick={(p) => { setFolder(p); setBrowse(false); scan(p); }} />}
          <div className="rounded-[12px] border border-edge bg-sunken/60 p-3 text-[13px] leading-relaxed text-ink-3">
            支持的结构：<code className="text-ink-2">上传清单.json</code>（每条有 file / episode / clip / seconds / refs）+ <code className="text-ink-2">提示词\EPxx_片段y.txt</code>。没有清单时按 txt 文件名逐个建片段。
            已经生成过的视频（内嵌提示词相同，或输出前缀对得上）会自动挂到对应片段下面。
          </div>
        </div>
      ) : (
        <div className="flex flex-col gap-4">
          <div className="flex flex-wrap gap-2">
            <Badge tone="lime">{plan.episodes.length} 集</Badge>
            <Badge>{plan.total_shots} 个片段</Badge>
            <Badge>总时长 {fmtDur(plan.total_seconds, true)}</Badge>
            {plan.missing_refs.length ? <Badge tone="bad">缺 {plan.missing_refs.length} 张参考图</Badge> : <Badge tone="ok">参考图全部找到</Badge>}
            {plan.existing_takes ? <Badge tone="info">已有 {plan.existing_takes} 条成片会挂上</Badge> : null}
          </div>
          <div>
            <div className="mb-1.5 text-[13px] text-ink-3">项目名称</div>
            <Input value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          {plan.warnings.map((w, i) => <div key={i} className="rounded-[10px] bg-warn-soft px-3 py-2 text-[13px] text-warn">{w}</div>)}
          {plan.missing_refs.length > 0 && (
            <div className="rounded-[10px] bg-bad-soft px-3 py-2 text-[13px] text-bad">
              找不到这些参考图（在剧本文件夹和 ComfyUI 的 input 文件夹里都没有）：{plan.missing_refs.join("、")}。导入后可以在片段里补上。
            </div>
          )}
          <div className="max-h-[340px] overflow-y-auto rounded-[12px] border border-edge">
            {plan.episodes.map((ep) => (
              <div key={String(ep.number)} className="border-b border-edge last:border-0">
                <div className="sticky top-0 bg-raised px-3 py-1.5 text-[13px] font-semibold text-ink-2">{ep.title} <span className="font-normal text-ink-4">· {ep.shots.length} 段</span></div>
                {ep.shots.map((s) => (
                  <div key={s.code} className="flex items-center gap-3 px-3 py-1.5 text-[13px]">
                    {s.ok ? <FileText className="size-3.5 text-ink-4" /> : <XCircle className="size-3.5 text-bad" />}
                    <span className="num w-16 text-ink-2">{s.code}</span>
                    <span className="num w-[104px] shrink-0 whitespace-nowrap text-ink-4">{s.seconds} 秒 · {s.frames} 帧</span>
                    <span className="num w-14 text-ink-4">{s.words} 词</span>
                    <span className="flex min-w-0 flex-1 flex-wrap gap-1">
                      {s.refs.map((r) => (
                        <span key={r.name} className={cn("inline-flex items-center gap-1 rounded-[6px] px-1.5 py-px text-[11px]", r.found ? "bg-white/[0.05] text-ink-3" : "bg-bad-soft text-bad")} title={r.name}>
                          {r.found ? <CheckCircle2 className="size-3" /> : <ImageOff className="size-3" />}
                          {r.name.replace(/\.(png|jpe?g|webp)$/i, "").slice(0, 10)}
                        </span>
                      ))}
                    </span>
                    {s.takes.length ? <Badge tone="info">{s.takes.length} 条成片</Badge> : null}
                  </div>
                ))}
              </div>
            ))}
          </div>
          {busy && <div className="flex items-center gap-2 text-[13px] text-ink-3"><Loader2 className="size-4 animate-spin" />正在导入参考图并创建片段…</div>}
        </div>
      )}
    </Dialog>
  );
}
