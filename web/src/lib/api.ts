// Thin fetch wrapper: JSON in/out, the CSRF header on every write, Chinese errors.

import { confirm } from "@/components/ui/confirm";

export class ApiError extends Error {
  status: number;
  data: unknown;
  constructor(message: string, status: number, data?: unknown) {
    super(message);
    this.status = status;
    this.data = data;
  }
}

type Opts = {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  form?: FormData;
  signal?: AbortSignal;
  videoConfirmed?: string;
};

const authListeners = new Set<() => void>();
export function onAuthRequired(fn: () => void): () => void {
  authListeners.add(fn);
  return () => {
    authListeners.delete(fn);
  };
}

export async function api<T = unknown>(path: string, opts: Opts = {}): Promise<T> {
  const method = opts.method ?? (opts.body !== undefined || opts.form ? "POST" : "GET");
  const headers: Record<string, string> = {};
  if (method !== "GET") headers["X-H3WB"] = "1";
  if(opts.videoConfirmed) headers["X-Video-Confirm"]=opts.videoConfirmed;
  let body: BodyInit | undefined;
  if (opts.form) body = opts.form;
  else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  let res: Response;
  try {
    res = await fetch(path, { method, headers, body, signal: opts.signal, credentials: "same-origin" });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError("连不上工作台后端，确认它还在运行", 0);
  }
  if (res.status === 401) authListeners.forEach((f) => f());
  const text = await res.text();
  let data: unknown = undefined;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = text;
    }
  }
  if (!res.ok) {
    const detail = (data as { detail?: unknown })?.detail;
    let msg = typeof detail === "string" ? detail : `请求失败（${res.status}）`;
    if (Array.isArray(detail)) msg = "参数不对：" + detail.map((d: { msg?: string }) => d.msg).join("；");
    if(res.status===428&&!opts.videoConfirmed){
      const revision=res.headers.get("X-Video-Revision");
      if (revision && await confirm({
        title: "提交到视频 API？", description: msg, confirmText: "确认提交", focusCancel: true,
      })) return api<T>(path, { ...opts, videoConfirmed: revision });
      throw new ApiError("已取消提交",428);
    }
    throw new ApiError(msg, res.status, data);
  }
  return data as T;
}

export const get = <T,>(p: string, signal?: AbortSignal) => api<T>(p, { signal });
export const post = <T,>(p: string, body?: unknown) => api<T>(p, { method: "POST", body: body ?? {} });
export const put = <T,>(p: string, body: unknown) => api<T>(p, { method: "PUT", body });
export const patch = <T,>(p: string, body: unknown) => api<T>(p, { method: "PATCH", body });
export const del = <T,>(p: string) => api<T>(p, { method: "DELETE" });
