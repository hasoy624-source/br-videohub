import { useEffect, useRef } from "react";

/** Tiny canvas sparkline. `data` is read on every animation frame via `getData`, so it can be a
 *  mutable ring buffer that never triggers React renders. */
export function Sparkline({
  getData,
  width = 64,
  height = 22,
  color = "#ccff00",
  max,
  min = 0,
  fill = true,
  className,
  version,
}: {
  getData: () => number[];
  width?: number;
  height?: number;
  color?: string;
  max?: number;
  min?: number;
  fill?: boolean;
  className?: string;
  version?: unknown;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const cv = ref.current;
    if (!cv) return;
    const dpr = window.devicePixelRatio || 1;
    cv.width = width * dpr;
    cv.height = height * dpr;
    const ctx = cv.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);
    const data = getData();
    if (!data.length) return;
    const hi = max ?? Math.max(...data, 1e-9);
    const lo = min;
    const n = data.length;
    const step = width / Math.max(1, n - 1);
    const y = (v: number) => height - 1.5 - ((Math.min(hi, Math.max(lo, v)) - lo) / (hi - lo || 1)) * (height - 3);
    ctx.beginPath();
    data.forEach((v, i) => (i === 0 ? ctx.moveTo(0, y(v)) : ctx.lineTo(i * step, y(v))));
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.4;
    ctx.lineJoin = "round";
    ctx.stroke();
    if (fill) {
      ctx.lineTo((n - 1) * step, height);
      ctx.lineTo(0, height);
      ctx.closePath();
      const g = ctx.createLinearGradient(0, 0, 0, height);
      g.addColorStop(0, color + "55");
      g.addColorStop(1, color + "00");
      ctx.fillStyle = g;
      ctx.fill();
    }
  }, [getData, width, height, color, max, min, fill, version]);
  return <canvas ref={ref} className={className} style={{ width, height }} />;
}
