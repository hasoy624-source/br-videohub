import { useEffect, useRef, useState } from "react";

type Props = {
  duration: number;
  time: number;
  onSeek: (t: number) => void;
  sprite?: { url: string; cols: number; rows: number; n: number } | null;
  peaks?: number[] | null;
  cuts?: number[] | null;
  writtenCuts?: number[] | null;
  speech?: [number, number][] | null;
  markers?: { id: string; t: number; text: string }[];
  loop?: [number, number] | null;
};

/** Review timeline: thumbnails, waveform, detected vs. written cuts, speech intervals, markers. */
export function Timeline({ duration, time, onSeek, sprite, peaks, cuts, writtenCuts, speech, markers, loop }: Props) {
  const wrap = useRef<HTMLDivElement>(null);
  const wave = useRef<HTMLCanvasElement>(null);
  const [w, setW] = useState(800);
  const [hover, setHover] = useState<number | null>(null);
  const drag = useRef(false);

  useEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setW(el.clientWidth));
    ro.observe(el);
    setW(el.clientWidth);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    const cv = wave.current;
    if (!cv || !peaks?.length) return;
    const dpr = window.devicePixelRatio || 1;
    const H = 34;
    cv.width = w * dpr;
    cv.height = H * dpr;
    const ctx = cv.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, H);
    const n = peaks.length;
    const bw = w / n;
    for (let i = 0; i < n; i++) {
      const v = Math.min(1, peaks[i] * 1.6);
      const h = Math.max(1, v * (H - 2));
      const x = i * bw;
      const inSpeech = speech?.some(([a, b]) => (i / n) * duration >= a && (i / n) * duration <= b);
      ctx.fillStyle = inSpeech ? "rgba(61,220,151,0.85)" : "rgba(255,255,255,0.32)";
      ctx.fillRect(x, (H - h) / 2, Math.max(1, bw - 0.4), h);
    }
  }, [peaks, w, speech, duration]);

  const tAt = (clientX: number) => {
    const r = wrap.current!.getBoundingClientRect();
    return Math.max(0, Math.min(duration, ((clientX - r.left) / r.width) * duration));
  };
  const x = (t: number) => (duration ? (t / duration) * 100 : 0);
  const thumbs = sprite ? Math.max(4, Math.min(sprite.n, Math.floor(w / 96))) : 0;
  const nearest = (t: number, arr: number[]) => arr.reduce((best, c) => (Math.abs(c - t) < Math.abs(best - t) ? c : best), arr[0]);

  return (
    <div
      ref={wrap}
      className="relative select-none"
      onMouseDown={(e) => {
        drag.current = true;
        onSeek(tAt(e.clientX));
      }}
      onMouseMove={(e) => {
        setHover(tAt(e.clientX));
        if (drag.current) onSeek(tAt(e.clientX));
      }}
      onMouseUp={() => (drag.current = false)}
      onMouseLeave={() => {
        drag.current = false;
        setHover(null);
      }}
    >
      {sprite && (
        <div className="flex h-12 overflow-hidden rounded-[8px] border border-edge">
          {Array.from({ length: thumbs }).map((_, i) => {
            const frame = Math.floor((i / thumbs) * sprite.n);
            const c = frame % sprite.cols;
            const r = Math.floor(frame / sprite.cols);
            return (
              <div
                key={i}
                className="h-full flex-1 border-r border-black/40 last:border-0"
                style={{
                  backgroundImage: `url(${sprite.url})`,
                  backgroundSize: `${sprite.cols * 100}% ${sprite.rows * 100}%`,
                  backgroundPosition: `${sprite.cols > 1 ? (c / (sprite.cols - 1)) * 100 : 0}% ${sprite.rows > 1 ? (r / (sprite.rows - 1)) * 100 : 0}%`,
                }}
              />
            );
          })}
        </div>
      )}
      {peaks?.length ? <canvas ref={wave} className="mt-1.5 block h-[34px] w-full" /> : <div className="mt-1.5 h-[34px] rounded-[6px] bg-white/[0.03]" />}
      <div className="pointer-events-none absolute inset-0">
        {loop && <div className="absolute inset-y-0 bg-lime/10 outline outline-1 outline-lime/40" style={{ left: `${x(loop[0])}%`, width: `${x(loop[1]) - x(loop[0])}%` }} />}
        {(cuts ?? []).map((c, i) => (
          <div key={"c" + i} className="absolute inset-y-0 w-[2px] bg-lime" style={{ left: `${x(c)}%` }} title={`检测到的切点 ${c.toFixed(2)}s`} />
        ))}
        {(writtenCuts ?? []).map((c, i) => {
          const near = cuts?.length ? nearest(c, cuts) : null;
          const d = near != null ? near - c : null;
          return (
            <div key={"w" + i} className="absolute -top-5 bottom-0" style={{ left: `${x(c)}%` }}>
              <div className="absolute inset-y-0 top-5 border-l-2 border-dashed border-warn/90" />
              {d != null && <span className="num absolute -translate-x-1/2 whitespace-nowrap rounded bg-warn/90 px-1 text-[11px] font-semibold text-black">{d >= 0 ? "+" : ""}{d.toFixed(2)}s</span>}
            </div>
          );
        })}
        {(markers ?? []).map((m) => (
          <div key={m.id} className="absolute -bottom-1.5 size-2.5 -translate-x-1/2 rotate-45 bg-info" style={{ left: `${x(m.t)}%` }} title={m.text} />
        ))}
        <div className="absolute inset-y-[-4px] w-[2px] -translate-x-1/2 rounded bg-white shadow-[0_0_8px_rgba(255,255,255,0.7)]" style={{ left: `${x(time)}%` }} />
        {hover != null && (
          <div className="absolute -top-6 -translate-x-1/2 rounded bg-black/80 px-1.5 py-0.5 text-[11px] text-white num" style={{ left: `${x(hover)}%` }}>
            {hover.toFixed(2)}s
          </div>
        )}
      </div>
    </div>
  );
}
