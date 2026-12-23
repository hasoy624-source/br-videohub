import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { useQueries } from "@tanstack/react-query";
import { ArrowLeft, Pause, Play, SkipBack, SkipForward } from "lucide-react";
import { get } from "@/lib/api";
import { Page } from "@/components/ui/page";
import { Button, IconButton } from "@/components/ui/button";
import { Badge, Skeleton } from "@/components/ui/feedback";
import { fmtClock, fmtTimecode } from "@/lib/format";
import { ATT_LABEL, MODE_LABEL, type Mode } from "@/lib/types";
import type { VideoDetail } from "./VideoInfo";
import { cn } from "@/lib/cn";

const FPS = 24;

const PARAMS: [string, string, (v: VideoDetail) => string][] = [
  ["模式", "mode", (v) => MODE_LABEL[v.params?.mode as Mode] ?? "—"],
  ["种子", "seed", (v) => String(v.params?.seed ?? "—")],
  ["步数", "steps", (v) => `${v.params?.steps ?? "—"}${v.params?.turbo ? " (Turbo)" : ""}`],
  ["加速", "attention", (v) => ATT_LABEL[v.params?.attention] ?? "—"],
  ["调度器", "scheduler", (v) => v.params?.scheduler ?? "—"],
  ["分辨率", "res", (v) => `${v.width}×${v.height}`],
  ["时长", "dur", (v) => `${v.duration?.toFixed(2)} 秒`],
  ["参考图数", "refs", (v) => String((v.params?.refs ?? []).length)],
  ["生成用时", "run", (v) => (v.run_seconds ? `${v.run_exact ? "" : "约"}${fmtClock(v.run_seconds)}` : "—")],
  ["提示词", "prompt", (v) => (v.prompt_text ? `${v.prompt_text.length} 字符` : "—")],
];

export function ComparePage() {
  const [sp] = useSearchParams();
  const nav = useNavigate();
  const ids = (sp.get("ids") ?? "").split(",").filter(Boolean).slice(0, 4);
  const qs = useQueries({ queries: ids.map((id) => ({ queryKey: ["video", id], queryFn: () => get<VideoDetail>(`/api/videos/${id}`) })) });
  const vids = qs.map((q) => q.data).filter(Boolean) as VideoDetail[];
  const refs = useRef<(HTMLVideoElement | null)[]>([]);
  const [playing, setPlaying] = useState(false);
  const [t, setT] = useState(0);
  const dur = Math.max(0, ...vids.map((v) => v.duration ?? 0));

  // master clock = first video; others follow when they drift more than one frame
  useEffect(() => {
    let raf = 0;
    const tick = () => {
      const master = refs.current[0];
      if (master) {
        setT(master.currentTime);
        refs.current.slice(1).forEach((el) => {
          if (!el) return;
          const target = Math.min(master.currentTime, (el.duration || 0) - 0.01);
          if (Math.abs(el.currentTime - target) > 1 / FPS) el.currentTime = target;
          if (master.paused !== el.paused) {
            if (master.paused) el.pause();
            else el.play().catch(() => {});
          }
          el.playbackRate = master.playbackRate;
        });
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [vids.length]);

  const all = (fn: (el: HTMLVideoElement) => void) => refs.current.forEach((el) => el && fn(el));
  const toggle = () => {
    const m = refs.current[0];
    if (!m) return;
    if (m.paused) {
      all((el) => el.play().catch(() => {}));
      setPlaying(true);
    } else {
      all((el) => el.pause());
      setPlaying(false);
    }
  };
  const step = (n: number) => {
    all((el) => el.pause());
    setPlaying(false);
    const m = refs.current[0];
    if (!m) return;
    const nt = Math.max(0, (Math.round(m.currentTime * FPS) + n) / FPS + 0.001);
    all((el) => (el.currentTime = Math.min(nt, (el.duration || nt) - 0.01)));
  };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).tagName === "INPUT") return;
      if (e.key === " ") {
        e.preventDefault();
        toggle();
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        step(-1);
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        step(1);
      } else if (e.key === "Escape") nav(-1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const diffs = useMemo(() => PARAMS.map(([label, key, fn]) => {
    const vals = vids.map(fn);
    return { label, key, vals, differs: new Set(vals).size > 1 };
  }), [vids]);

  return (
    <Page wide>
      <div className="mb-5 flex items-center gap-3">
        <Button variant="ghost" size="sm" icon={<ArrowLeft className="size-4" />} onClick={() => nav(-1)}>返回</Button>
        <h2 className="text-[20px] font-semibold">并排对比</h2>
        <span className="text-[13px] text-ink-4">同步播放 · 空格播放/暂停 · ← → 一起逐帧</span>
      </div>
      {qs.some((q) => q.isLoading) ? (
        <div className="grid gap-4 md:grid-cols-2">{ids.map((i) => <Skeleton key={i} className="aspect-video rounded-[16px]" />)}</div>
      ) : (
        <>
          <div className={cn("grid gap-4", vids.length > 2 ? "md:grid-cols-2" : "md:grid-cols-2")}>
            {vids.map((v, i) => (
              <div key={v.id} className="overflow-hidden rounded-[16px] border border-edge bg-surface">
                <div className="relative aspect-video bg-black">
                  <video ref={(el) => { refs.current[i] = el; }} src={v.file_url} poster={v.poster_url ?? undefined} className="absolute inset-0 size-full object-contain" muted={i > 0} playsInline preload="auto" />
                  <span className="absolute left-2 top-2 rounded-[6px] bg-black/70 px-2 py-0.5 text-[12px] font-semibold text-white">{String.fromCharCode(65 + i)}</span>
                </div>
                <div className="flex items-center justify-between gap-2 px-3 py-2">
                  <button onClick={() => nav(`/library/${v.id}`)} className="truncate text-[13px] text-ink-2 hover:text-ink">{v.title || v.name}</button>
                  {i > 0 && <Badge>已静音</Badge>}
                </div>
              </div>
            ))}
          </div>
          <div className="card mt-4 flex items-center gap-3 px-4 py-3">
            <IconButton label="上一帧" onClick={() => step(-1)}><SkipBack className="size-4" /></IconButton>
            <Button variant="primary" size="sm" icon={playing ? <Pause className="size-4" /> : <Play className="size-4" />} onClick={toggle}>{playing ? "暂停" : "播放"}</Button>
            <IconButton label="下一帧" onClick={() => step(1)}><SkipForward className="size-4" /></IconButton>
            <span className="num text-[13px] text-ink-3">{fmtTimecode(t)} / {fmtTimecode(dur)}</span>
            <input type="range" min={0} max={dur || 1} step={1 / FPS} value={t} onChange={(e) => all((el) => (el.currentTime = Math.min(Number(e.target.value), (el.duration || 0) - 0.01)))} className="flex-1 accent-[#ccff00]" />
          </div>
          <div className="card mt-4 overflow-x-auto p-4">
            <table className="w-full text-[13px]">
              <thead>
                <tr className="text-left text-ink-4">
                  <th className="w-28 py-1.5 font-normal">参数</th>
                  {vids.map((v, i) => <th key={v.id} className="py-1.5 font-semibold text-ink-2">{String.fromCharCode(65 + i)}</th>)}
                </tr>
              </thead>
              <tbody>
                {diffs.map((d) => (
                  <tr key={d.key} className="border-t border-edge">
                    <td className="py-1.5 text-ink-4">{d.label}</td>
                    {d.vals.map((val, i) => (
                      <td key={i} className={cn("num py-1.5", d.differs ? "font-medium text-warn" : "text-ink-2")}>{val}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="mt-2 text-[12px] text-ink-4">橙色是不同的参数。公平对比时，最好只有一项不同。</div>
          </div>
        </>
      )}
    </Page>
  );
}
