import { useState, type ReactNode } from "react";
import { Copy, ExternalLink, FolderOpen } from "lucide-react";
import { toast } from "sonner";
import { post } from "@/lib/api";
import { Badge } from "@/components/ui/feedback";
import { IconButton } from "@/components/ui/button";
import { Segmented, Textarea } from "@/components/ui/controls";
import { StepBars } from "@/components/charts/StepBars";
import { fmtBitrate, fmtBytes, fmtClock, fmtDateTime, fmtDur, fmtGB } from "@/lib/format";
import { ATT_LABEL, MODE_LABEL, type Mode, type Resources } from "@/lib/types";
import { cn } from "@/lib/cn";
import { gpuShort, useCompute } from "@/lib/compute";
import { useSys } from "@/stores/sys";

export type VideoDetail = {
  id: string;
  name: string;
  path: string;
  folder: string;
  source: string;
  exists: boolean;
  size: number;
  mtime: number;
  ctime: number;
  container: string;
  vcodec: string;
  vprofile?: string;
  pix_fmt?: string;
  width: number;
  height: number;
  fps: number;
  frames: number;
  duration: number;
  bitrate: number;
  acodec?: string | null;
  a_rate?: number | null;
  a_channels?: number | null;
  probe?: { container_long?: string; video?: { bitrate?: number }; audio?: { bitrate?: number } } | null;
  mode?: Mode | null;
  prompt_text?: string | null;
  params?: Record<string, any> | null;
  wb?: Record<string, any> | null;
  comfy_prompt_id?: string | null;
  backend?: string | null;
  run_seconds?: number | null;
  run_exact?: number;
  started_at?: number | null;
  finished_at?: number | null;
  rating: number;
  status: "pending" | "adopted" | "rejected";
  favorite: number;
  title?: string | null;
  note: string;
  tags: string[];
  cuts?: number[] | null;
  speech?: [number, number][] | null;
  poster_url?: string | null;
  sprite_url?: string | null;
  sprite_cols?: number | null;
  sprite_rows?: number | null;
  sprite_n?: number | null;
  peaks_url?: string | null;
  file_url: string;
  analysis_state: string;
  job?: {
    id: string;
    state: string;
    title?: string;
    prompt_id?: string;
    created_at: number;
    queued_at?: number;
    submitted_at?: number;
    started_at?: number;
    first_step_at?: number;
    sampling_end_at?: number;
    finished_at?: number;
    spec?: Record<string, any>;
    derived?: Record<string, any>;
    eta?: { p50: number } | null;
    phases?: Record<string, number> | null;
    step_times?: number[] | null;
    resources?: Resources | null;
  } | null;
  project?: { id: string; name: string } | null;
  shot?: { id: string; code: string; title: string; picked_video_id?: string | null } | null;
  markers: { id: string; t: number; text: string; created_at: number }[];
  ref_thumbs: { name: string; url: string }[];
  ref_assets?: { id: string; thumb: string; name: string; kind: string }[];
};

function Row({ k, children, mono }: { k: string; children: ReactNode; mono?: boolean }) {
  return (
    <div className="grid grid-cols-[92px_minmax(0,1fr)] gap-3 py-[5px] text-[13px]">
      <span className="text-ink-4">{k}</span>
      <span className={cn("min-w-0 break-words text-ink-2", mono && "num")}>{children}</span>
    </div>
  );
}

function Group({ title, children, right }: { title: string; children: ReactNode; right?: ReactNode }) {
  return (
    <section className="border-b border-edge pb-3 pt-3 last:border-0">
      <div className="mb-1 flex items-center justify-between">
        <h4 className="text-[12px] font-semibold uppercase tracking-wider text-ink-4">{title}</h4>
        {right}
      </div>
      {children}
    </section>
  );
}

const copy = (text: string, what = "已复制") => {
  navigator.clipboard?.writeText(text).then(() => toast.success(what)).catch(() => toast.error("复制失败"));
};

function FileTab({ v, local }: { v: VideoDetail; local: boolean }) {
  return (
    <>
      <Group
        title="文件"
        right={
          <div className="flex">
            <IconButton label="复制路径" size="xs" onClick={() => copy(v.path, "路径已复制")}><Copy className="size-3.5" /></IconButton>
            {local && <IconButton label="在资源管理器中显示" size="xs" onClick={() => post(`/api/videos/${v.id}/reveal`).catch((e) => toast.error(e.message))}><FolderOpen className="size-3.5" /></IconButton>}
            {local && <IconButton label="用系统播放器打开" size="xs" onClick={() => post(`/api/videos/${v.id}/open`).catch((e) => toast.error(e.message))}><ExternalLink className="size-3.5" /></IconButton>}
          </div>
        }
      >
        <Row k="位置"><details><summary className="cursor-pointer text-ink-3">查看文件路径</summary><span className="select-all break-all font-mono text-[12px]">{v.path}</span></details></Row>
        <Row k="大小" mono>{fmtBytes(v.size)}（{v.size?.toLocaleString()} 字节）</Row>
        <Row k="格式">{(v.name.split(".").pop() || (v.container || "").split(",")[0]).toUpperCase()}<span className="text-ink-4"> · {[v.vcodec?.toUpperCase(), v.acodec?.toUpperCase()].filter(Boolean).join(" + ")}</span></Row>
        <Row k="创建时间" mono>{fmtDateTime(v.ctime)}</Row>
        <Row k="修改时间" mono>{fmtDateTime(v.mtime)}</Row>
        {!v.exists && <div className="mt-1 rounded-[8px] bg-warn-soft px-2 py-1 text-[12px] text-warn">文件已经不在这个位置了</div>}
      </Group>
      <Group title="视频">
        <Row k="编码">{v.vcodec?.toUpperCase()}{v.vprofile ? ` · ${v.vprofile}` : ""}{v.pix_fmt ? ` · ${v.pix_fmt}` : ""}</Row>
        <Row k="分辨率" mono>{v.width} × {v.height}</Row>
        <Row k="帧率" mono>{v.fps} fps</Row>
        <Row k="帧数" mono>{v.frames}</Row>
        <Row k="时长" mono>{v.duration?.toFixed(3)} 秒</Row>
        <Row k="码率" mono>{fmtBitrate(v.bitrate)}{v.probe?.video?.bitrate ? `（视频 ${fmtBitrate(v.probe.video.bitrate)}）` : ""}</Row>
      </Group>
      <Group title="音频">
        {v.acodec ? (
          <>
            <Row k="编码">{v.acodec.toUpperCase()}</Row>
            <Row k="采样率" mono>{v.a_rate ? `${(v.a_rate / 1000).toFixed(1)} kHz` : "—"}</Row>
            <Row k="声道" mono>{v.a_channels === 2 ? "立体声" : v.a_channels === 1 ? "单声道" : v.a_channels ?? "—"}</Row>
            {v.probe?.audio?.bitrate ? <Row k="码率" mono>{fmtBitrate(v.probe.audio.bitrate)}</Row> : null}
          </>
        ) : (
          <div className="py-1 text-[13px] text-ink-4">没有音轨</div>
        )}
      </Group>
    </>
  );
}

function GenTab({ v }: { v: VideoDetail }) {
  const p = v.params ?? {};
  const [full, setFull] = useState(false);
  const spec = v.job?.spec ?? v.wb?.spec;
  const video = spec?.video_api;
  const prompt: string = v.prompt_text || spec?.prompt || "";
  if (!video && !p.mode && !prompt) return <div className="py-8 text-center text-[13px] text-ink-4">这个视频没有内嵌生成参数（不是 ComfyUI 的 SaveVideo 输出）</div>;
  return (
    <>
      <Group title="设置">
        {video ? <>
          <Row k="模式">{MODE_LABEL[spec.mode as Mode] ?? spec.mode ?? "—"}</Row>
          <Row k="生成于">{video.provider || "视频 API"}</Row>
          <Row k="模型">{video.title || video.model}</Row>
          <Row k="线路" mono>{video.channel ?? (video.route != null ? "#"+(video.route+1) : "默认线路")}</Row>
          <Row k="画幅 / 清晰度" mono>{video.ratio ?? "—"} · {video.resolution || "随模型"}</Row>
          <Row k="时长" mono>{video.duration ? video.duration+" 秒" : "随素材"}</Row>
          {video.amount != null && video.amount > 0 && <Row k="预计用量" mono>{video.amount} 积分</Row>}
        </> : <>
        <Row k="模式">{MODE_LABEL[p.mode as Mode] ?? p.mode ?? "—"}</Row>
        <Row k="模型"><span className="font-mono text-[12px]">{p.unet ?? "—"}</span></Row>
        <Row k="种子" mono>
          <button className="hover:text-lime" onClick={() => copy(String(p.seed), "种子已复制")}>{p.seed ?? "—"}</button>
        </Row>
        <Row k="步数" mono>{p.steps ?? "—"}{p.turbo ? <Badge tone="warn" className="ml-2">Turbo</Badge> : null}</Row>
        <Row k="采样 / 调度" mono>{p.sampler ?? "—"} / {p.scheduler ?? "—"}</Row>
        <Row k="加速">{ATT_LABEL[p.attention] ?? p.attention ?? "—"}</Row>
        <Row k="画幅 / 清晰度" mono>{(p.aspect ?? "").split(" ")[0] || "—"} · {p.megapixels ?? "—"} MP</Row>
        <Row k="时长 / 帧" mono>{p.seconds ?? "—"} 秒 · {p.frames ?? "—"} 帧</Row>
        {p.ref_image_size && <Row k="参考尺寸" mono>{p.ref_image_size}</Row>}
        {v.comfy_prompt_id && <Row k="prompt_id"><span className="font-mono text-[11px]">{v.comfy_prompt_id}</span></Row>}
        </>}
      </Group>
      {(v.ref_assets?.length || v.ref_thumbs?.length) ? (
        <Group title="参考">
          <div className="grid grid-cols-4 gap-1.5 pt-1">
            {(v.ref_assets?.length ? v.ref_assets.map((a) => ({ key: a.id, url: a.thumb, name: a.name })) : v.ref_thumbs.map((r) => ({ key: r.name, url: r.url, name: r.name }))).map((r, i) => (
              <div key={r.key} className="group relative aspect-square overflow-hidden rounded-[8px] border border-edge bg-sunken" title={r.name}>
                <img src={r.url} alt="" className="size-full object-cover" loading="lazy" onError={(e) => ((e.target as HTMLImageElement).style.opacity = "0.15")} />
                <span className="absolute left-1 top-1 rounded bg-lime px-1 text-[11px] font-bold text-on-lime">图{i + 1}</span>
              </div>
            ))}
          </div>
        </Group>
      ) : null}
      <Group title="提示词" right={<IconButton label="复制提示词" size="xs" onClick={() => copy(prompt, "提示词已复制")}><Copy className="size-3.5" /></IconButton>}>
        <pre className={cn("whitespace-pre-wrap break-words rounded-[10px] bg-sunken p-2.5 font-sans text-[12px] leading-relaxed text-ink-2", !full && "max-h-[220px] overflow-hidden scroll-fade-b")}>{prompt}</pre>
        {prompt.length > 500 && <button onClick={() => setFull((f) => !f)} className="mt-1 text-[12px] text-lime">{full ? "收起" : "展开全部"}</button>}
      </Group>
    </>
  );
}

/** Where it ran: "本机 · RTX 3080" or "BitaHub · RTX 4090". */
function useWhere(v: VideoDetail): string {
  const snap = useCompute();
  const localGpu = useSys((s) => s.latest?.gpu?.name);
  const video = v.job?.spec?.video_api ?? v.wb?.spec?.video_api;
  if (video) return video.provider || "视频 API";
  const bid = v.backend || "local";
  if (bid === "local") return `本机${localGpu ? ` · ${localGpu.replace("NVIDIA ", "").replace("GeForce ", "")}` : ""}`;
  const m = snap?.backends.find((b) => b.id === bid);
  const gpu = gpuShort(m);
  return `${m?.name ?? v.wb?.machine ?? bid}${gpu ? ` · ${gpu}` : ""}`;
}

function RunTab({ v }: { v: VideoDetail }) {
  const j = v.job;
  const r = j?.resources;
  const where = useWhere(v);
  if (!j) {
    return (
      <Group title="运行">
        {v.run_seconds ? (
          <>
            <Row k="总耗时" mono>约 {fmtClock(v.run_seconds)}（{fmtDur(v.run_seconds)}）</Row>
            <Row k="开始" mono>约 {fmtDateTime(v.started_at)}</Row>
            <Row k="完成" mono>{fmtDateTime(v.finished_at)}</Row>
            <div className="mt-1 text-[12px] leading-relaxed text-ink-4">这个视频不是工作台跑的。时间是按 ComfyUI 日志里的 "Prompt executed in" 和文件时间对上的，标「约」。</div>
          </>
        ) : (
          <div className="py-2 text-[13px] text-ink-4">没有运行记录（不是工作台跑的，也没在 ComfyUI 日志里对上）。</div>
        )}
      </Group>
    );
  }
  const ph = j.phases ?? {};
  const wait = j.started_at && j.queued_at ? (j.started_at - j.queued_at) / 1000 : null;
  const total = j.started_at && j.finished_at ? (j.finished_at - j.started_at) / 1000 : null;
  const steps = j.step_times ?? [];
  const body = steps.slice(1);
  const avg = body.length ? body.reduce((a, b) => a + b, 0) / body.length : steps[0];
  return (
    <>
      <Group title="时间">
        <Row k="生成于">{where}</Row>
        <Row k="入队" mono>{fmtDateTime(j.queued_at ?? j.created_at)}</Row>
        <Row k="开始" mono>{fmtDateTime(j.started_at)}</Row>
        {j.first_step_at && <Row k="第 1 步完成" mono>{fmtDateTime(j.first_step_at)}</Row>}
        {j.sampling_end_at && <Row k="采样结束" mono>{fmtDateTime(j.sampling_end_at)}</Row>}
        <Row k="完成" mono>{fmtDateTime(j.finished_at)}</Row>
        <Row k="排队等待" mono>{wait != null ? fmtDur(wait) : "—"}</Row>
        <Row k="总耗时" mono><span className="text-lime">{total != null ? `${fmtClock(total)}（${fmtDur(total)}）` : "—"}</span>{j.eta?.p50 && total ? <span className="text-ink-4">，预估 {fmtClock(j.eta.p50)}</span> : null}</Row>
      </Group>
      {j.spec?.video_api ? <Group title="各阶段">
        <Row k="提交" mono>{fmtDateTime(j.submitted_at)}</Row>
        <Row k="生成与取回" mono>{j.submitted_at && j.finished_at ? fmtClock((j.finished_at - j.submitted_at)/1000) : "—"}</Row>
      </Group> : <Group title="各阶段">
        {[["prep", "准备"], ["load", "加载 + 第 1 步"], ["sample", "采样"], ["decode", "解码"], ["save", "保存"]].map(([k, label]) =>
          ph[k] != null ? <Row key={k} k={label} mono>{fmtClock(ph[k])}</Row> : null,
        )}
        {avg ? <Row k="平均每步" mono>{avg.toFixed(2)} 秒（{steps.length} 步）</Row> : null}
        {steps.length > 0 && <StepBars times={steps} total={steps.length} height={40} className="mt-2" />}
      </Group>}
      {r && (
        <Group title={r.machine ? `资源（${r.machine}，本次运行期间）` : "资源（本次运行期间）"}>
          {r.peak_vram != null && <Row k="峰值显存" mono>{fmtGB(r.peak_vram)} GB{r.peak_comfy_vram ? `（ComfyUI ${fmtGB(r.peak_comfy_vram)} GB）` : ""}</Row>}
          {r.peak_comfy_shared ? <Row k="共享显存峰值" mono><span className={r.peak_comfy_shared > 1024 ** 3 ? "text-warn" : ""}>{fmtGB(r.peak_comfy_shared)} GB</span></Row> : null}
          {r.min_commit_avail != null && <Row k="最低可用提交" mono><span className={r.min_commit_avail < 2 * 1024 ** 3 ? "text-warn" : ""}>{fmtGB(r.min_commit_avail)} GB</span></Row>}
          {r.min_ram_avail != null && <Row k="最低可用内存" mono>{fmtGB(r.min_ram_avail)} GB</Row>}
          <Row k="GPU 占用" mono>平均 {r.gpu_util_avg ?? "—"}% · 最高 {r.gpu_util_max ?? "—"}%</Row>
          {r.max_temp != null && <Row k="最高温度" mono>{r.max_temp} °C</Row>}
          {r.energy_wh != null && <Row k="耗电" mono>{r.energy_wh.toFixed(1)} Wh</Row>}
        </Group>
      )}
    </>
  );
}

function NotesTab({ v, onSave, onSeek }: { v: VideoDetail; onSave: (p: Record<string, unknown>) => void; onSeek: (t: number) => void }) {
  const [note, setNote] = useState(v.note ?? "");
  const [title, setTitle] = useState(v.title ?? "");
  return (
    <>
      <Group title="标题">
        <input value={title} onChange={(e) => setTitle(e.target.value)} onBlur={() => title !== (v.title ?? "") && onSave({ title })} placeholder="给这条起个名字" className="field h-9 w-full px-3 text-[13px] outline-none" />
      </Group>
      <Group title="备注">
        <Textarea rows={5} value={note} onChange={(e) => setNote(e.target.value)} onBlur={() => note !== v.note && onSave({ note })} placeholder="哪里好、哪里不好、下次怎么改…" />
      </Group>
      <Group title={`时间标记（按 M 添加）`}>
        {v.markers.length ? (
          v.markers.map((m) => (
            <button key={m.id} onClick={() => onSeek(m.t)} className="flex w-full items-start gap-2 rounded-[8px] px-1.5 py-1 text-left text-[13px] hover:bg-white/[0.04]">
              <span className="num shrink-0 text-info">{m.t.toFixed(2)}s</span>
              <span className="text-ink-2">{m.text}</span>
            </button>
          ))
        ) : (
          <div className="py-1 text-[12px] text-ink-4">在问题出现的地方按 M，记下这一帧的问题</div>
        )}
      </Group>
    </>
  );
}

export function VideoInfo({ v, local, onSave, onSeek }: { v: VideoDetail; local: boolean; onSave: (p: Record<string, unknown>) => void; onSeek: (t: number) => void }) {
  const [tab, setTab] = useState<"file" | "gen" | "run" | "notes">("file");
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="px-4 pt-3">
        <Segmented full size="sm" value={tab} onChange={setTab} layoutId="review-tabs" options={[{ value: "file", label: "属性" }, { value: "gen", label: "生成" }, { value: "run", label: "运行" }, { value: "notes", label: "笔记" }]} />
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-6">
        {tab === "file" && <FileTab v={v} local={local} />}
        {tab === "gen" && <GenTab v={v} />}
        {tab === "run" && <RunTab v={v} />}
        {tab === "notes" && <NotesTab key={v.id} v={v} onSave={onSave} onSeek={onSeek} />}
      </div>
    </div>
  );
}
