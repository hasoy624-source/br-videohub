import { useEffect, useMemo, useRef } from "react";
import uPlot from "uplot";
import "uplot/dist/uPlot.min.css";
import { sysHistory, useSys, type SysSample } from "@/stores/sys";

export type LiveSeries = {
  label: string;
  color: string;
  pick: (s: SysSample) => number | null | undefined;
  fill?: boolean;
  dash?: number[];
};

function hexA(hex: string, a: number) {
  const h = hex.replace("#", "");
  const n = parseInt(h.length === 3 ? h.split("").map((c) => c + c).join("") : h, 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
}

/** Real-time line/area chart over the shared system ring buffer. */
export function LiveChart({
  series,
  windowSec = 300,
  height = 140,
  yMax,
  yMin = 0,
  yFmt = (v: number) => String(Math.round(v)),
  className,
}: {
  series: LiveSeries[];
  windowSec?: number;
  height?: number;
  yMax?: number | (() => number);
  yMin?: number;
  yFmt?: (v: number) => string;
  className?: string;
}) {
  const box = useRef<HTMLDivElement>(null);
  const plot = useRef<uPlot | null>(null);
  const version = useSys((s) => s.version);
  const key = useMemo(() => series.map((s) => s.label + s.color).join("|"), [series]);

  const build = () => {
    const n = sysHistory.length;
    const start = Math.max(0, n - windowSec);
    const step = Math.max(1, Math.floor((n - start) / 600));
    const xs: number[] = [];
    const ys: number[][] = series.map(() => []);
    for (let i = start; i < n; i += step) {
      const s = sysHistory[i];
      xs.push(s.ts / 1000);
      series.forEach((se, j) => {
        const v = se.pick(s);
        ys[j].push(v == null || !isFinite(v) ? (null as unknown as number) : v);
      });
    }
    return [xs, ...ys] as uPlot.AlignedData;
  };

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const opts: uPlot.Options = {
      width: el.clientWidth || 400,
      height,
      padding: [8, 8, 0, 0],
      cursor: { points: { size: 6 }, drag: { x: false, y: false } },
      legend: { show: false },
      scales: {
        x: { time: true },
        y: {
          range: (_u, dmin, dmax) => {
            const hi = typeof yMax === "function" ? yMax() : yMax;
            return [yMin, hi ?? Math.max(dmax * 1.15, yMin + 1e-6, dmin)];
          },
        },
      },
      axes: [
        {
          stroke: "#5d646e",
          grid: { show: false },
          ticks: { show: false },
          size: 24,
          font: "11px Inter Variable, Microsoft YaHei UI",
          values: (_u, splits) =>
            splits.map((v) => {
              const d = new Date(v * 1000);
              return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}${windowSec <= 300 ? ":" + String(d.getSeconds()).padStart(2, "0") : ""}`;
            }),
        },
        {
          stroke: "#5d646e",
          grid: { stroke: "rgba(255,255,255,0.05)", width: 1 },
          ticks: { show: false },
          size: 44,
          font: "11px Inter Variable, Microsoft YaHei UI",
          values: (_u, splits) => splits.map((v) => yFmt(v)),
        },
      ],
      series: [
        {},
        ...series.map((s) => ({
          label: s.label,
          stroke: s.color,
          width: 1.6,
          dash: s.dash,
          points: { show: false },
          fill: s.fill === false ? undefined : (u: uPlot) => {
            const g = u.ctx.createLinearGradient(0, u.bbox.top, 0, u.bbox.top + u.bbox.height);
            g.addColorStop(0, hexA(s.color, 0.28));
            g.addColorStop(1, hexA(s.color, 0));
            return g;
          },
        })),
      ],
    };
    plot.current = new uPlot(opts, build(), el);
    const ro = new ResizeObserver(() => {
      if (plot.current && el.clientWidth) plot.current.setSize({ width: el.clientWidth, height });
    });
    ro.observe(el);
    return () => {
      ro.disconnect();
      plot.current?.destroy();
      plot.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, height, windowSec]);

  useEffect(() => {
    plot.current?.setData(build());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [version, windowSec]);

  return <div ref={box} className={className} style={{ height }} />;
}
