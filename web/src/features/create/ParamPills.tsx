/**
 * The composer's bottom bar. One row, a handful of same-height chips — the way Hailuo and Jimeng do it:
 *   [mode] [ratio · quality · seconds] [count] [advanced]
 * Ratio, quality and length share ONE panel. Everything a normal run never touches
 * (speed-up, steps, seed, sampler, Turbo, where to file the result) sits behind "advanced".
 */
import { forwardRef, type ButtonHTMLAttributes, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronDown, Dice5, FolderKanban, ImagePlay, Layers3, SlidersHorizontal, Type, Users, X } from "lucide-react";
import { useComposer } from "@/stores/composer";
import { useSettings } from "@/lib/settings";
import { Menu, Popover } from "@/components/ui/overlay";
import { Input, Segmented, Select, Switch } from "@/components/ui/controls";
import { Badge } from "@/components/ui/feedback";
import { get } from "@/lib/api";
import { cn } from "@/lib/cn";
import { ASPECTS, framesFor, resolutionFor, type Attention, type Mode } from "@/lib/types";

/* ------------------------------------------------------------------------------------ shared bits */
export const Chip = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement> & { icon?: ReactNode; caret?: boolean; tone?: "warn" }>(function Chip(
  { icon, caret, tone, children, className, ...rest },
  ref,
) {
  return (
    <button
      ref={ref}
      type="button"
      className={cn(
        "inline-flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-[8px] px-2 text-[13px] transition-colors @md:px-2.5",
        "hover:bg-white/[0.06] data-[state=open]:bg-white/[0.08]",
        tone === "warn" ? "text-warn" : "text-ink-2 hover:text-ink data-[state=open]:text-ink",
        className,
      )}
      {...rest}
    >
      {icon && <span className={cn("flex size-4 items-center justify-center [&>svg]:size-4", tone === "warn" ? "text-warn" : "text-ink-3")}>{icon}</span>}
      {children}
      {caret && <ChevronDown className="size-3 text-ink-4" />}
    </button>
  );
});

export function Dot() {
  return <span className="text-ink-4">·</span>;
}

export function Group({ title, note, children }: { title: string; note?: ReactNode; children: ReactNode }) {
  return (
    <div className="mt-4 first:mt-0">
      <div className="mb-2 flex items-baseline justify-between">
        <span className="text-[12px] text-ink-3">{title}</span>
        {note != null && <span className="num text-[11px] text-ink-4">{note}</span>}
      </div>
      {children}
    </div>
  );
}

/** A grid of equal cells; exactly one is on. */
export function Cells({ cols, children }: { cols: number; children: ReactNode }) {
  return (
    <div className="grid gap-1 rounded-[10px] bg-sunken p-1" style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))` }}>
      {children}
    </div>
  );
}

export function Cell({ on, onClick, children, className }: { on: boolean; onClick: () => void; children: ReactNode; className?: string }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={onClick}
      className={cn(
        "flex h-8 items-center justify-center gap-1 rounded-[6px] text-[12px] transition-colors",
        on ? "bg-lime-soft text-lime" : "text-ink-3 hover:bg-white/[0.05] hover:text-ink-2",
        className,
      )}
    >
      {children}
    </button>
  );
}

function Hint({ children }: { children: ReactNode }) {
  return <div className="mt-2 text-[11px] leading-relaxed text-warn">{children}</div>;
}

export function RatioIcon({ w, h, size }: { w: number; h: number; size: number }) {
  const k = size / Math.max(w, h);
  return <span className="inline-block shrink-0 rounded-[2px] border-[1.5px] border-current" style={{ width: Math.max(5, w * k), height: Math.max(5, h * k) }} />;
}

/* ------------------------------------------------------------------------------------ quality tiers */
export const QUALITY: { mp: number; label: string; note: string }[] = [
  { mp: 0.4, label: "480P", note: "标准" },
  { mp: 0.6, label: "600P", note: "较清晰" },
  { mp: 1.0, label: "768P", note: "高清 · 慢" },
];

export function qualityLabel(mp: number): string {
  return QUALITY.find((q) => Math.abs(q.mp - mp) < 0.01)?.label ?? `${mp} MP`;
}

function secLabel(s: number): string {
  return Number.isInteger(s) ? String(s) : s.toFixed(1);
}

/* ------------------------------------------------------------------------------------ mode */
const MODES: { value: Mode; label: string; hint: string; icon: ReactNode }[] = [
  { value: "ref2va", label: "参考生视频", hint: "参考图 / 参考音频", icon: <Users /> },
  { value: "t2v", label: "文生视频", hint: "只用文字", icon: <Type /> },
  { value: "i2v", label: "图生视频", hint: "从首帧图开始 · 实验", icon: <ImagePlay /> },
];

export function ModeChip() {
  const mode = useComposer((s) => s.mode);
  const set = useComposer((s) => s.set);
  const d = useSettings().data?.defaults;
  const cur = MODES.find((m) => m.value === mode) ?? MODES[0];
  return (
    <Menu
      align="start"
      trigger={
        <Chip icon={cur.icon} caret aria-label={`模式：${cur.label}`} title={cur.label}>
          <span className="hidden @md:inline">{cur.label}</span>
        </Chip>
      }
      items={MODES.map((m) => ({
        label: m.label,
        icon: m.icon,
        hint: m.hint,
        active: m.value === mode,
        onSelect: () => set({ mode: m.value, attention: (m.value === "ref2va" ? d?.attention : d?.attention_t2v) ?? (m.value === "ref2va" ? "int8" : "dense"), turbo: false }),
      }))}
    />
  );
}

/* ------------------------------------------------------------------------------------ ratio · quality · length */
export function SettingsChip() {
  const c = useComposer();
  const aspect = ASPECTS.find((a) => a.value === c.aspect) ?? ASPECTS[0];
  const frames = framesFor(c.seconds);
  const [w, h] = resolutionFor(c.aspect, c.megapixels);
  const slow = c.megapixels >= 0.9;
  const long = c.seconds > 10.2;
  return (
    <Popover
      align="start"
      className="w-[376px] max-w-[calc(100vw-24px)] max-h-[var(--radix-popover-content-available-height)] overflow-auto p-4"
      trigger={
        <Chip icon={<RatioIcon w={aspect.w} h={aspect.h} size={14} />} tone={slow || long ? "warn" : undefined} aria-label="画幅、清晰度和时长">
          <span className="num">{aspect.short}</span>
          <Dot />
          <span className="num">{qualityLabel(c.megapixels)}</span>
          <Dot />
          <span className="num">{secLabel(c.seconds)} 秒</span>
        </Chip>
      }
    >
      <Group title="画幅">
        <Cells cols={8}>
          {ASPECTS.map((a) => (
            <Cell key={a.value} on={c.aspect === a.value} onClick={() => c.set({ aspect: a.value })} className="h-[52px] flex-col gap-1.5">
              <span className="flex h-[18px] items-center">
                <RatioIcon w={a.w} h={a.h} size={18} />
              </span>
              <span className="num text-[11px] leading-none">{a.short}</span>
            </Cell>
          ))}
        </Cells>
      </Group>

      <Group title="清晰度" note={`${w} × ${h}`}>
        <Cells cols={3}>
          {QUALITY.map((q) => (
            <Cell key={q.mp} on={Math.abs(c.megapixels - q.mp) < 0.01} onClick={() => c.set({ megapixels: q.mp })}>
              <span className="num font-medium">{q.label}</span>
              <span className="opacity-60">{q.note}</span>
            </Cell>
          ))}
        </Cells>
        {slow && <Hint>较高分辨率将增加显存占用和处理时间。</Hint>}
      </Group>

      <Group title="时长" note={`${frames} 帧 · 24 fps`}>
        <Cells cols={6}>
          {[4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15].map((s) => (
            <Cell key={s} on={c.seconds === s} onClick={() => c.set({ seconds: s })}>
              <span className="num">{s} 秒</span>
            </Cell>
          ))}
        </Cells>
        <div className="mt-2 flex items-center justify-between">
          <span className="text-[12px] text-ink-4">其他时长</span>
          <Input
            type="number"
            aria-label="自定义时长（秒）"
            className="h-8 w-[104px]"
            value={c.seconds}
            min={1}
            max={20}
            step={0.1}
            onChange={(e) => {
              const v = Number(e.target.value);
              if (v >= 0.5 && v <= 20) c.set({ seconds: Math.round(v * 10) / 10 });
            }}
            suffix={<span className="text-[12px] text-ink-4">秒</span>}
          />
        </div>
        {long && <Hint>请确认生成时长与分镜时间线一致。</Hint>}
      </Group>
    </Popover>
  );
}

/* ------------------------------------------------------------------------------------ count */
export function CountChip({ api = false }: {api?: boolean}) {
  const count = useComposer((s) => s.count);
  const set = useComposer((s) => s.set);
  return (
    <Menu
      align="start"
      trigger={
        <Chip icon={<Layers3 />} aria-label="一次生成几条">
          <span className="num">{count} 条</span>
        </Chip>
      }
      items={[
        { type: "label", label: api ? "一次生成几条" : "一次生成几条（种子各不相同）" },
        ...[1, 2, 3, 4].map((n) => ({ label: `${n} 条`, active: n === count, onSelect: () => set({ count: n }) })),
      ]}
    />
  );
}

/* ------------------------------------------------------------------------------------ advanced */
function Row({ label, hint, children }: { label: ReactNode; hint?: ReactNode; children: ReactNode }) {
  return (
    <div className="flex min-h-9 items-center justify-between gap-4">
      <div className="min-w-0">
        <div className="flex items-center gap-1.5 text-[13px] text-ink-2">{label}</div>
        {hint && <div className="mt-0.5 text-[11px] leading-snug text-ink-4">{hint}</div>}
      </div>
      <div className="shrink-0">{children}</div>
    </div>
  );
}

export function AdvancedChip({ api }: { api?: ReactNode }) {
  const c = useComposer();
  const d = useSettings().data?.defaults;
  const projects = useQuery({ queryKey: ["projects", "mini"], queryFn: () => get<{ items: { id: string; name: string }[] }>("/api/projects?mini=1").catch(() => ({ items: [] })), staleTime: 30_000 });
  const fl2va = c.mode !== "ref2va";
  const defAtt: Attention = (fl2va ? d?.attention_t2v : d?.attention) ?? (fl2va ? "dense" : "int8");
  const changed = d ? [c.attention !== defAtt, c.steps !== d.steps, c.seedPolicy !== d.seed_policy, c.turbo, c.sampler !== d.sampler, c.scheduler !== d.scheduler].filter(Boolean).length : 0;
  const reset = () => d && c.set({ attention: defAtt, steps: d.steps, seedPolicy: d.seed_policy, seed: d.seed, turbo: false, sampler: d.sampler, scheduler: d.scheduler });
  return (
    <Popover
      align="start"
      className="w-[348px] max-w-[calc(100vw-24px)] max-h-[var(--radix-popover-content-available-height)] overflow-auto p-4"
      trigger={
        <Chip icon={<SlidersHorizontal />} tone={!api && c.turbo ? "warn" : undefined} aria-label="高级设置" title="高级设置">
          <span className="hidden @md:inline">高级</span>
          {!api && changed > 0 && <span className="num flex h-4 min-w-4 items-center justify-center rounded-full bg-lime px-1 text-[11px] font-semibold leading-none text-on-lime">{changed}</span>}
        </Chip>
      }
    >
      <div className="flex flex-col gap-2.5">
        {api ?? <>
        <Row label="加速" hint={fl2va ? "请先验证当前模型的兼容性" : "加速模式可能影响画面细节"}>
          <Segmented
            size="sm"
            value={c.attention}
            onChange={(v) => c.set({ attention: v })}
            options={[
              { value: "int8", label: "INT8" },
              { value: "int8_sparse", label: "+稀疏" },
              { value: "dense", label: "关" },
            ]}
          />
        </Row>
        <Row label="步数">
          <Input type="number" aria-label="步数" className="h-8 w-[88px]" value={c.turbo ? (c.mode === "ref2va" ? 4 : 8) : c.steps} min={2} max={60} disabled={c.turbo} onChange={(e) => c.set({ steps: Math.max(2, Math.min(60, Number(e.target.value) || 20)) })} />
        </Row>
        <Row label="种子" hint="固定种子、只改一处，两次结果才能比">
          <Segmented size="sm" value={c.seedPolicy} onChange={(v) => c.set({ seedPolicy: v })} options={[{ value: "random", label: "随机" }, { value: "fixed", label: "固定" }]} />
        </Row>
        {c.seedPolicy === "fixed" && (
          <div className="flex gap-2">
            <Input type="number" aria-label="种子" className="h-8 flex-1" value={c.seed} onChange={(e) => c.set({ seed: Math.max(0, Number(e.target.value) || 0) })} />
            <button type="button" onClick={() => c.set({ seed: Math.floor(Math.random() * 2 ** 40) })} className="flex size-8 items-center justify-center rounded-[8px] border border-edge-2 text-ink-3 hover:text-ink" aria-label="换一个随机种子">
              <Dice5 className="size-4" />
            </button>
          </div>
        )}
        <Row
          label={
            <>
              Turbo <Badge tone="warn" className="h-[18px] px-1 text-[11px]">未评估</Badge>
            </>
          }
          hint={c.mode === "ref2va" ? "4 步 LoRA，减少采样时间，可能影响画面细节" : "8 步 LoRA，减少采样时间，可能影响画面细节"}
        >
          <Switch checked={c.turbo} onChange={(v) => c.set({ turbo: v })} size="sm" label="Turbo" />
        </Row>
        <Row label="采样器">
          <Select size="sm" className="w-[148px]" value={c.sampler} onChange={(v) => c.set({ sampler: v })} options={[{ value: "res_multistep", label: "res_multistep" }, { value: "euler", label: "euler" }]} />
        </Row>
        <Row label="调度器">
          <Select size="sm" className="w-[148px]" value={c.scheduler} onChange={(v) => c.set({ scheduler: v })} options={[{ value: "simple", label: "simple" }, { value: "beta", label: "beta" }, { value: "normal", label: "normal" }]} />
        </Row>
        </>}
        <div className="my-0.5 h-px bg-edge" />
        <Row label="存入项目">
          <Select
            size="sm"
            className="w-[148px]"
            value={c.target.project_id || "__none"}
            onChange={(v) => {
              const p = projects.data?.items.find((x) => x.id === v);
              c.set({ target: p ? { project_id: p.id, label: p.name } : {} });
            }}
            options={[{ value: "__none", label: "不归档" }, ...(projects.data?.items ?? []).map((p) => ({ value: p.id, label: p.name }))]}
          />
        </Row>
      </div>
      {!api && <div className="mt-3 flex items-center justify-between border-t border-edge pt-3 text-[11px] text-ink-4">
        <span>帧率固定 24 fps</span>
        <button type="button" onClick={reset} disabled={!changed} className="text-[12px] text-ink-3 hover:text-ink disabled:opacity-40">
          恢复默认
        </button>
      </div>}
    </Popover>
  );
}

/* ------------------------------------------------------------------------------------ target tag */
export function TargetTag() {
  const target = useComposer((s) => s.target);
  const set = useComposer((s) => s.set);
  if (!target.project_id) return null;
  return (
    <span className="inline-flex h-8 max-w-[220px] shrink-0 items-center gap-1.5 rounded-[8px] bg-lime-soft pl-2.5 pr-1 text-[13px] text-lime" title={`生成的视频会存入：${target.label ?? "项目"}`}>
      <FolderKanban className="size-4 shrink-0" />
      <span className="truncate">{target.label || "项目"}</span>
      <button type="button" onClick={() => set({ target: {} })} className="flex size-6 shrink-0 items-center justify-center rounded-[6px] hover:bg-lime/15" aria-label="不存入项目">
        <X className="size-3.5" />
      </button>
    </span>
  );
}
