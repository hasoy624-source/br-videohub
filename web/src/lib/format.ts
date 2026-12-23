// zh-CN formatting helpers. All timestamps are unix milliseconds.

export function fmtBytes(n?: number | null, digits = 1): string {
  if (n == null || !isFinite(n)) return "—";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  let v = n;
  while (v >= 1024 && i < u.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v.toFixed(i === 0 ? 0 : v >= 100 ? 0 : digits)} ${u[i]}`;
}

export function fmtGB(n?: number | null, digits = 1): string {
  if (n == null || !isFinite(n)) return "—";
  return (n / 1024 ** 3).toFixed(digits);
}

/** 1:05:03 / 4:07 / 0:09 */
export function fmtClock(sec?: number | null): string {
  if (sec == null || !isFinite(sec)) return "—";
  const s = Math.max(0, Math.round(sec));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const ss = s % 60;
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${String(ss).padStart(2, "0")}` : `${m}:${String(ss).padStart(2, "0")}`;
}

/** 10 分 20 秒 / 45 秒 / 1 小时 3 分 */
export function fmtDur(sec?: number | null, short = false): string {
  if (sec == null || !isFinite(sec)) return "—";
  const s = Math.max(0, Math.round(sec));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const ss = s % 60;
  if (h > 0) return short ? `${h}时${m}分` : `${h} 小时 ${m} 分`;
  if (m > 0) return short ? `${m}分${ss ? ss + "秒" : ""}` : `${m} 分${ss ? ` ${ss} 秒` : ""}`;
  return short ? `${ss}秒` : `${ss} 秒`;
}

/** 约 9–11 分钟 */
export function fmtRange(lo?: number | null, hi?: number | null): string {
  if (lo == null || hi == null) return "—";
  if (hi < 90) return `约 ${Math.round(lo)}–${Math.round(hi)} 秒`;
  const a = Math.max(1, Math.round(lo / 60));
  const b = Math.max(a, Math.round(hi / 60));
  if (b >= 120) return `约 ${(lo / 3600).toFixed(1)}–${(hi / 3600).toFixed(1)} 小时`;
  return a === b ? `约 ${a} 分钟` : `约 ${a}–${b} 分钟`;
}

const pad = (n: number) => String(n).padStart(2, "0");

/** 14:32 (today) / 11月14日 08:20 */
export function fmtTime(ms?: number | null, withSeconds = false): string {
  if (!ms) return "—";
  const d = new Date(ms);
  const now = new Date();
  const hm = `${pad(d.getHours())}:${pad(d.getMinutes())}${withSeconds ? ":" + pad(d.getSeconds()) : ""}`;
  if (d.toDateString() === now.toDateString()) return hm;
  const tomorrow = new Date(now);
  tomorrow.setDate(now.getDate() + 1);
  if (d.toDateString() === tomorrow.toDateString()) return `明天 ${hm}`;
  const yest = new Date(now);
  yest.setDate(now.getDate() - 1);
  if (d.toDateString() === yest.toDateString()) return `昨天 ${hm}`;
  if (d.getFullYear() === now.getFullYear()) return `${d.getMonth() + 1}月${d.getDate()}日 ${hm}`;
  return `${d.getFullYear()}年${d.getMonth() + 1}月${d.getDate()}日 ${hm}`;
}

export function fmtDateTime(ms?: number | null): string {
  if (!ms) return "—";
  const d = new Date(ms);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

export function fmtAgo(ms?: number | null): string {
  if (!ms) return "—";
  const diff = (Date.now() - ms) / 1000;
  if (diff < 45) return "刚刚";
  if (diff < 3600) return `${Math.round(diff / 60)} 分钟前`;
  if (diff < 86400) return `${Math.round(diff / 3600)} 小时前`;
  if (diff < 86400 * 7) return `${Math.round(diff / 86400)} 天前`;
  return fmtTime(ms);
}

export function fmtPct(v?: number | null, digits = 0): string {
  if (v == null || !isFinite(v)) return "—";
  return `${(v * 100).toFixed(digits)}%`;
}

export function fmtTimecode(sec: number, fps = 24): string {
  const total = Math.max(0, sec);
  const m = Math.floor(total / 60);
  const s = Math.floor(total % 60);
  const f = Math.floor((total - Math.floor(total)) * fps + 1e-6);
  return `${pad(m)}:${pad(s)}:${pad(f)}`;
}

export function fmtBitrate(bps?: number | null): string {
  if (!bps) return "—";
  if (bps >= 1e6) return `${(bps / 1e6).toFixed(2)} Mbps`;
  return `${Math.round(bps / 1e3)} kbps`;
}

export function greeting(): string {
  const h = new Date().getHours();
  if (h < 5) return "夜深了";
  if (h < 11) return "早上好";
  if (h < 13) return "中午好";
  if (h < 18) return "下午好";
  return "晚上好";
}
