// Realtime client for /api/ws: one socket, ref-counted topic subscriptions, auto-reconnect,
// full snapshots on (re)subscribe, query invalidation when the backend restarted (boot_id).
import { useEffect, useRef, useSyncExternalStore } from "react";
import { queryClient } from "./query";

export type RtMsg<T = any> = { t: string; ts: number; d: T };
type Handler = (d: any, msg: RtMsg) => void;
export type RtStatus = "connecting" | "open" | "closed";

const isMobile = () => typeof window !== "undefined" && window.matchMedia("(max-width: 767px)").matches;

class Realtime {
  private ws: WebSocket | null = null;
  private topics = new Map<string, number>();
  private handlers = new Map<string, Set<Handler>>();
  private retry = 0;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private listeners = new Set<() => void>();
  private started = false;
  status: RtStatus = "connecting";
  bootId: string | null = null;
  serverOffset = 0;
  local = true;
  demo = false;
  lastMessageAt = 0;

  start() {
    if (this.started) return;
    this.started = true;
    this.connect();
    window.addEventListener("online", () => this.kick());
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible") this.kick();
    });
  }

  private kick() {
    if (this.status === "closed") {
      clearTimeout(this.timer);
      this.retry = 0;
      this.connect();
    }
  }

  private setStatus(s: RtStatus) {
    if (this.status === s) return;
    this.status = s;
    this.listeners.forEach((l) => l());
  }

  private connect() {
    this.setStatus("connecting");
    const proto = location.protocol === "https:" ? "wss" : "ws";
    let ws: WebSocket;
    try {
      ws = new WebSocket(`${proto}://${location.host}/api/ws`);
    } catch {
      this.schedule();
      return;
    }
    this.ws = ws;
    ws.onopen = () => {
      this.retry = 0;
      this.setStatus("open");
      if (this.topics.size) this.send({ op: "sub", topics: [...this.topics.keys()] });
      if (isMobile()) this.send({ op: "mobile", on: true });
    };
    ws.onmessage = (e) => {
      let msg: RtMsg;
      try {
        msg = JSON.parse(e.data);
      } catch {
        return;
      }
      this.lastMessageAt = Date.now();
      if (msg.t === "hello") {
        const changed = this.bootId && this.bootId !== msg.d.boot_id;
        this.bootId = msg.d.boot_id;
        this.serverOffset = msg.d.server_time - Date.now();
        this.local = !!msg.d.local;
        this.demo = !!msg.d.demo;
        if (changed) queryClient.invalidateQueries();
      }
      this.handlers.get(msg.t)?.forEach((h) => {
        try {
          h(msg.d, msg);
        } catch (err) {
          console.error("realtime handler failed", msg.t, err);
        }
      });
      this.handlers.get("*")?.forEach((h) => h(msg.d, msg));
    };
    ws.onclose = () => {
      if (this.ws === ws) this.ws = null;
      this.setStatus("closed");
      this.schedule();
    };
    ws.onerror = () => {
      try {
        ws.close();
      } catch {
        /* ignore */
      }
    };
  }

  private schedule() {
    clearTimeout(this.timer);
    const delay = Math.min(10_000, 400 * 2 ** this.retry++);
    this.timer = setTimeout(() => this.connect(), delay);
  }

  private send(obj: unknown) {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify(obj));
  }

  subscribe(topic: string): () => void {
    const n = this.topics.get(topic) ?? 0;
    this.topics.set(topic, n + 1);
    if (n === 0) this.send({ op: "sub", topics: [topic] });
    return () => {
      const m = (this.topics.get(topic) ?? 1) - 1;
      if (m <= 0) {
        this.topics.delete(topic);
        this.send({ op: "unsub", topics: [topic] });
      } else this.topics.set(topic, m);
    };
  }

  on(type: string, h: Handler): () => void {
    let set = this.handlers.get(type);
    if (!set) this.handlers.set(type, (set = new Set()));
    set.add(h);
    return () => set!.delete(h);
  }

  onStatus(l: () => void) {
    this.listeners.add(l);
    return () => this.listeners.delete(l);
  }

  now() {
    return Date.now() + this.serverOffset;
  }
}

export const rt = new Realtime();

export function useTopic(...topics: string[]) {
  const key = topics.join(",");
  useEffect(() => {
    const offs = topics.map((t) => rt.subscribe(t));
    return () => offs.forEach((f) => f());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
}

export function useRt<T = any>(type: string, handler: (d: T, msg: RtMsg<T>) => void) {
  const ref = useRef(handler);
  ref.current = handler;
  useEffect(() => rt.on(type, (d, m) => ref.current(d, m)), [type]);
}

export function useRtStatus(): RtStatus {
  return useSyncExternalStore(
    (l) => rt.onStatus(l),
    () => rt.status,
    () => rt.status,
  );
}
