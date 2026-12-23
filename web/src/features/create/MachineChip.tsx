/**
 * Where the job runs: this PC or a cloud machine. Sits next to the estimate and 生成 (it changes both),
 * not among the picture settings. Only shown once there is something to choose from.
 */
import { useNavigate } from "react-router";
import { Cloud, Monitor, Settings2 } from "lucide-react";
import { Menu } from "@/components/ui/overlay";
import { StatusDot } from "@/components/ui/feedback";
import { cn } from "@/lib/cn";
import { fmtYuan, gpuShort, machineState, setDefaultMachine, useCompute } from "@/lib/compute";
import type { Machine } from "@/stores/live";
import { Chip } from "./ParamPills";

const dot: Record<string, string> = { neutral: "bg-ink-4", lime: "bg-lime", ok: "bg-ok", warn: "bg-warn", bad: "bg-bad", info: "bg-info" };

export function MachineIcon({ m, tone, className }: { m: Machine; tone?: string; className?: string }) {
  const Icon = m.kind === "local" ? Monitor : Cloud;
  return (
    <span className={cn("relative flex size-4 items-center justify-center", className)}>
      <Icon className="size-4" />
      {tone && <span className={cn("absolute -bottom-[3px] -right-[3px] size-[7px] rounded-full ring-2 ring-surface", dot[tone] ?? dot.neutral)} />}
    </span>
  );
}

function Line({ m }: { m: Machine }) {
  const s = machineState(m);
  const gpu = gpuShort(m);
  return (
    <div className="flex min-w-0 flex-col py-0.5">
      <span className="flex items-center gap-2">
        <span className="truncate">{m.name}</span>
        <StatusDot tone={s.tone} pulse={s.pulse} />
      </span>
      <span className="truncate text-[11px] text-ink-4">
        {[gpu, s.short, m.kind !== "local" && m.price ? `${fmtYuan(m.price)}/小时` : null].filter(Boolean).join(" · ")}
      </span>
    </div>
  );
}

export function MachineChip() {
  const snap = useCompute();
  const nav = useNavigate();
  if (!snap || snap.backends.length < 2) return null;
  const cur = snap.backends.find((b) => b.id === snap.default) ?? snap.backends[0];
  const st = machineState(cur);
  return (
    <Menu
      align="end"
      trigger={
        <Chip icon={<MachineIcon m={cur} tone={st.tone} />} caret aria-label={`算力：${cur.name}，${st.text}`} title={`在${cur.name}上生成 · ${st.text}`} tone={st.tone === "bad" ? "warn" : undefined}>
          <span className="hidden max-w-[112px] truncate @md:inline">{cur.name}</span>
        </Chip>
      }
      items={[
        { type: "label", label: "选择生成方式" },
        ...snap.backends.map((m) => ({
          label: <Line m={m} />,
          icon: <MachineIcon m={m} />,
          active: m.id === cur.id,
          onSelect: () => setDefaultMachine(m.id),
        })),
        { type: "separator" as const },
        { label: "管理算力…", icon: <Settings2 />, onSelect: () => nav("/settings#s-compute") },
      ]}
    />
  );
}
