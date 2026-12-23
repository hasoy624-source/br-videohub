import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from "react";
import { Maximize, Pause, Play, Repeat, Volume2, VolumeX } from "lucide-react";
import { fmtTimecode } from "@/lib/format";
import { cn } from "@/lib/cn";

export type PlayerHandle = {
  video: HTMLVideoElement | null;
  toggle: () => void;
  play: () => void;
  pause: () => void;
  seek: (t: number) => void;
  step: (frames: number) => void;
  nudge: (sec: number) => void;
  time: () => number;
};

const FPS = 24;

export const Player = forwardRef<
  PlayerHandle,
  { src: string; poster?: string | null; onTime?: (t: number) => void; onDuration?: (d: number) => void; loop?: [number, number] | null; className?: string; autoPlay?: boolean; muted?: boolean; rate?: number; onRate?: (r: number) => void; compact?: boolean }
>(function Player({ src, poster, onTime, onDuration, loop, className, autoPlay = true, muted: mutedProp, rate = 1, onRate, compact }, ref) {
  const v = useRef<HTMLVideoElement>(null);
  const [playing, setPlaying] = useState(false);
  const [t, setT] = useState(0);
  const [dur, setDur] = useState(0);
  const [muted, setMuted] = useState(!!mutedProp);
  const [error, setError] = useState<string | null>(null);
  const loopRef = useRef(loop);
  loopRef.current = loop;
  const onTimeRef = useRef(onTime);
  onTimeRef.current = onTime;

  useEffect(() => {
    const el = v.current;
    if (!el) return;
    el.playbackRate = rate;
  }, [rate]);

  useEffect(() => {
    const el = v.current;
    if (!el) return;
    let handle = 0;
    let stop = false;
    const tick = () => {
      if (stop) return;
      const now = el.currentTime;
      const lp = loopRef.current;
      if (lp && lp[1] > lp[0] && now >= lp[1]) el.currentTime = lp[0];
      setT(now);
      onTimeRef.current?.(now);
      const rvfc = (el as HTMLVideoElement & { requestVideoFrameCallback?: (cb: () => void) => number }).requestVideoFrameCallback;
      handle = rvfc ? rvfc.call(el, tick) : requestAnimationFrame(tick);
    };
    tick();
    const onSeeked = () => {
      setT(el.currentTime);
      onTimeRef.current?.(el.currentTime);
    };
    el.addEventListener("seeked", onSeeked);
    return () => {
      stop = true;
      el.removeEventListener("seeked", onSeeked);
      cancelAnimationFrame(handle);
    };
  }, [src]);

  useImperativeHandle(ref, () => ({
    video: v.current,
    toggle: () => {
      const el = v.current;
      if (!el) return;
      if (el.paused) el.play().catch(() => {});
      else el.pause();
    },
    play: () => v.current?.play().catch(() => {}),
    pause: () => v.current?.pause(),
    seek: (x: number) => {
      if (v.current) v.current.currentTime = Math.max(0, Math.min(dur || v.current.duration || 0, x));
    },
    step: (n: number) => {
      const el = v.current;
      if (!el) return;
      el.pause();
      const frame = Math.round(el.currentTime * FPS) + n;
      el.currentTime = Math.max(0, Math.min(el.duration - 1 / FPS, frame / FPS + 0.001));
    },
    nudge: (sec: number) => {
      const el = v.current;
      if (el) el.currentTime = Math.max(0, Math.min(el.duration, el.currentTime + sec));
    },
    time: () => v.current?.currentTime ?? 0,
  }));

  const pct = dur ? (t / dur) * 100 : 0;
  return (
    <div className={cn("group/player relative flex flex-col overflow-hidden rounded-[16px] bg-black", className)}>
      <div className="relative min-h-0 flex-1">
        <video
          ref={v}
          key={src}
          src={src}
          poster={poster ?? undefined}
          className="absolute inset-0 size-full object-contain"
          autoPlay={autoPlay}
          muted={muted}
          playsInline
          preload="auto"
          onPlay={() => setPlaying(true)}
          onPause={() => setPlaying(false)}
          onLoadedMetadata={(e) => {
            setDur(e.currentTarget.duration);
            onDuration?.(e.currentTarget.duration);
            setError(null);
          }}
          onError={() => setError("浏览器播放不了这个视频（编码不支持或文件不见了）")}
          onClick={() => {
            const el = v.current;
            if (!el) return;
            if (el.paused) el.play().catch(() => {});
            else el.pause();
          }}
        />
        {error && <div className="absolute inset-0 flex items-center justify-center p-6 text-center text-[13px] text-ink-3">{error}</div>}
        {!playing && !error && (
          <button
            onClick={() => v.current?.play().catch(() => {})}
            className="absolute left-1/2 top-1/2 flex size-16 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full bg-black/50 text-white backdrop-blur transition hover:scale-105 hover:bg-black/60"
            aria-label="播放"
          >
            <Play className="ml-1 size-7 fill-white" />
          </button>
        )}
      </div>
      {!compact && (
        <div className="flex items-center gap-3 bg-gradient-to-t from-black/90 to-black/50 px-3 py-2">
          <button onClick={() => (v.current?.paused ? v.current.play() : v.current?.pause())} className="text-white/90 hover:text-white" aria-label={playing ? "暂停" : "播放"}>
            {playing ? <Pause className="size-5 fill-current" /> : <Play className="size-5 fill-current" />}
          </button>
          <span className="num w-[150px] text-[12px] text-white/80">
            {fmtTimecode(t)} <span className="text-white/40">/ {fmtTimecode(dur)}</span>
          </span>
          <div
            className="relative h-1.5 flex-1 cursor-pointer rounded-full bg-white/15"
            onClick={(e) => {
              const r = e.currentTarget.getBoundingClientRect();
              if (v.current && dur) v.current.currentTime = ((e.clientX - r.left) / r.width) * dur;
            }}
          >
            {loop && dur ? <div className="absolute inset-y-0 rounded-full bg-lime/25" style={{ left: `${(loop[0] / dur) * 100}%`, width: `${((loop[1] - loop[0]) / dur) * 100}%` }} /> : null}
            <div className="absolute inset-y-0 left-0 rounded-full bg-lime" style={{ width: `${pct}%` }} />
          </div>
          {loop && <Repeat className="size-4 text-lime" />}
          {onRate && (
            <select value={rate} onChange={(e) => onRate(Number(e.target.value))} className="rounded-md bg-white/10 px-1.5 py-0.5 text-[12px] text-white outline-none" aria-label="倍速">
              {[0.25, 0.5, 1, 1.5, 2].map((r) => (
                <option key={r} value={r} className="bg-raised">
                  {r}x
                </option>
              ))}
            </select>
          )}
          <button onClick={() => setMuted((m) => !m)} className="text-white/80 hover:text-white" aria-label={muted ? "取消静音" : "静音"}>
            {muted ? <VolumeX className="size-4" /> : <Volume2 className="size-4" />}
          </button>
          <button onClick={() => v.current?.requestFullscreen?.()} className="text-white/80 hover:text-white" aria-label="全屏">
            <Maximize className="size-4" />
          </button>
        </div>
      )}
    </div>
  );
});
