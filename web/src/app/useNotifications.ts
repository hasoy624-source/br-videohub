import { useRef } from "react";
import { createElement } from "react";
import { toast } from "sonner";
import { useNavigate } from "react-router";
import { useRt } from "@/lib/ws";
import { useSettings } from "@/lib/settings";
import { useLive } from "@/stores/live";

function beep(ok: boolean) {
  try {
    const AC = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    const ctx = new AC();
    const o = ctx.createOscillator();
    const g = ctx.createGain();
    o.type = "sine";
    const now = ctx.currentTime;
    o.frequency.setValueAtTime(ok ? 880 : 330, now);
    if (ok) o.frequency.setValueAtTime(1320, now + 0.12);
    g.gain.setValueAtTime(0.0001, now);
    g.gain.exponentialRampToValueAtTime(0.18, now + 0.02);
    g.gain.exponentialRampToValueAtTime(0.0001, now + 0.38);
    o.connect(g).connect(ctx.destination);
    o.start(now);
    o.stop(now + 0.4);
    setTimeout(() => ctx.close(), 600);
  } catch {
    /* audio blocked until the user interacts with the page */
  }
}

/** Toast + desktop notification + chime when a job finishes or fails. */
export function useJobNotifications() {
  const nav = useNavigate();
  const settings = useSettings().data;
  const seen = useRef(new Set<string>());
  useRt<{ id: string; state: string; terminal?: boolean; title?: string; video_id?: string | null; error?: { title?: string; message?: string; hint?: string } | null }>(
    "job.update",
    (d) => {
      if (!d.terminal || !["succeeded", "failed", "lost"].includes(d.state)) return;
      const key = `${d.id}:${d.state}`;
      if (seen.current.has(key)) return;
      seen.current.add(key);
      const ok = d.state === "succeeded";
      const title = d.title || "任务";
      if (ok) {
        toast.success(`生成完成：${title}`, {
          description: d.video_id ? createElement("img", { src: `/api/videos/${d.video_id}/poster.jpg`, className: "mt-2 aspect-video w-[160px] rounded-[8px] object-cover", alt: "" }) : undefined,
          action: d.video_id ? { label: "查看", onClick: () => nav(`/library/${d.video_id}`) } : undefined,
          duration: 8000,
        });
      } else {
        toast.error(`${d.state === "lost" ? "任务丢失" : "生成失败"}：${title}`, {
          description: [d.error?.title, d.error?.hint].filter(Boolean).join(" · ") || d.error?.message,
          action: { label: "查看", onClick: () => nav("/tasks") },
          duration: 10000,
        });
      }
      if (settings?.notify.sound) beep(ok);
      if (settings?.notify.desktop && typeof Notification !== "undefined" && Notification.permission === "granted" && document.visibilityState !== "visible") {
        try {
          const n = new Notification(ok ? "生成完成" : "生成失败", {
            body: title + (ok ? "" : d.error?.title ? ` · ${d.error.title}` : ""),
            icon: d.video_id ? `/api/videos/${d.video_id}/poster.jpg` : "/favicon.svg",
            tag: d.id,
          });
          n.onclick = () => {
            window.focus();
            nav(ok && d.video_id ? `/library/${d.video_id}` : "/tasks");
            n.close();
          };
        } catch {
          /* ignore */
        }
      }
    },
  );

  // a cloud machine sitting idle still costs money: say so where the user is looking
  useRt<{ code: string; title: string; body?: string }>("alert", (d) => {
    if (!d.code?.startsWith("cloud_idle:")) return;
    const id = d.code.slice("cloud_idle:".length);
    const m = useLive.getState().compute?.backends.find((b) => b.id === id);
    toast.warning(d.title, {
      description: d.body,
      duration: 30000,
      action: m?.console ? { label: "去后台关机", onClick: () => window.open(m.console!, "_blank", "noopener") } : { label: "查看", onClick: () => nav(`/monitor?m=${encodeURIComponent(id)}`) },
    });
    if (settings?.notify.desktop && typeof Notification !== "undefined" && Notification.permission === "granted" && document.visibilityState !== "visible") {
      try {
        new Notification(d.title, { body: d.body, tag: d.code, icon: "/favicon.svg" });
      } catch {
        /* ignore */
      }
    }
  });
}
