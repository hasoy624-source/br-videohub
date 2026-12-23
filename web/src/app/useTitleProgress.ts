import { useEffect, useRef } from "react";
import { jobLabel } from "@/lib/types";
import { useLive } from "@/stores/live";

const BASE_TITLE = "H3 工作台";

/** Shows the running job's progress in the tab title and favicon. */
export function useTitleProgress() {
  const active = useLive((s) => s.queue?.active);
  const p = useLive((s) => (s.queue?.active ? s.progress[s.queue.active.id] : undefined));
  const original = useRef<string | null>(null);

  useEffect(() => {
    const link = document.querySelector<HTMLLinkElement>("link[rel='icon']");
    if (link && original.current == null) original.current = link.href;
    if (!active || !p) {
      document.title = active?.backend === "video-api" ? jobLabel(active) + " · " + BASE_TITLE : BASE_TITLE;
      if (link && original.current) link.href = original.current;
      return;
    }
    const pct = Math.round((p.pct ?? 0) * 100);
    document.title = `(${pct}%) ${p.phase_text} · ${BASE_TITLE}`;
    if (link) {
      const size = 64;
      const cv = document.createElement("canvas");
      cv.width = cv.height = size;
      const ctx = cv.getContext("2d");
      if (!ctx) return;
      ctx.fillStyle = "#11151b";
      ctx.beginPath();
      ctx.roundRect(0, 0, size, size, 16);
      ctx.fill();
      ctx.lineWidth = 8;
      ctx.strokeStyle = "rgba(255,255,255,0.15)";
      ctx.beginPath();
      ctx.arc(32, 32, 22, 0, Math.PI * 2);
      ctx.stroke();
      ctx.strokeStyle = "#ccff00";
      ctx.lineCap = "round";
      ctx.beginPath();
      ctx.arc(32, 32, 22, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * (pct / 100));
      ctx.stroke();
      link.href = cv.toDataURL("image/png");
    }
  }, [active, p]);
}
