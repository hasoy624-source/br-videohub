import { NavLink, useLocation, useNavigate } from "react-router";
import { motion } from "motion/react";
import { PanelLeftClose, PanelLeftOpen, Plus, Wifi } from "lucide-react";
import { NAV, sectionOf } from "./nav";
import { useUi } from "@/stores/ui";
import { useLive } from "@/stores/live";
import { cn } from "@/lib/cn";
import { Tooltip } from "@/components/ui/overlay";
import { useMeta } from "@/lib/meta";
import { ProgressRing } from "@/components/ui/feedback";
import { useCompute } from "@/lib/compute";

export function Logo({ collapsed }: { collapsed?: boolean }) {
  const cloud = (useCompute()?.backends.length ?? 1) > 1;
  return (
    <div className="flex items-center gap-2.5">
      <div className="relative flex size-8 shrink-0 items-center justify-center rounded-[10px] bg-lime text-on-lime shadow-[0_0_24px_-6px_rgb(204_255_0/0.7)]">
        <svg viewBox="0 0 24 24" className="size-[18px]" fill="currentColor" aria-hidden>
          <path d="M5 19V5h2.6v5.6h8.8V5H19v14h-2.6v-5.8H7.6V19z" />
        </svg>
      </div>
      {!collapsed && (
        <div className="min-w-0 leading-tight">
          <div className="text-[16px] font-semibold tracking-tight text-ink">H3 工作台</div>
          <div className="text-[11px] text-ink-4">{cloud ? "MiniMax H3 · 本机 + API" : "本机 MiniMax H3"}</div>
        </div>
      )}
    </div>
  );
}

export function Sidebar({ onNewProject }: { onNewProject: () => void }) {
  const collapsed = useUi((s) => s.sidebarCollapsed);
  const toggle = useUi((s) => s.toggleSidebar);
  const loc = useLocation();
  const section = sectionOf(loc.pathname);
  const queue = useLive((s) => s.queue);
  const progress = useLive((s) => s.progress);
  const nav = useNavigate();
  const meta = useMeta().data;
  const active = queue?.active;
  const pct = active ? progress[active.id]?.pct ?? 0 : 0;

  return (
    <motion.aside
      initial={false}
      animate={{ width: collapsed ? 72 : 232 }}
      transition={{ type: "spring", stiffness: 420, damping: 40 }}
      className="relative hidden h-full shrink-0 flex-col border-r border-edge bg-side md:flex"
    >
      <div className={cn("flex h-[60px] items-center", collapsed ? "justify-center px-0" : "justify-between pl-5 pr-3")}>
        <button onClick={() => nav("/")} className="rounded-xl outline-none" aria-label="回到创作">
          <Logo collapsed={collapsed} />
        </button>
        {!collapsed && (
          <Tooltip content="收起侧栏" shortcut="[" side="right">
            <button onClick={toggle} className="rounded-lg p-1.5 text-ink-4 transition hover:bg-white/[0.06] hover:text-ink-2" aria-label="收起侧栏">
              <PanelLeftClose className="size-4" />
            </button>
          </Tooltip>
        )}
      </div>

      <div className={cn("px-3 pb-2", collapsed && "px-3.5")}>
        <Tooltip content={collapsed ? "新建项目" : ""} side="right">
          <button
            onClick={onNewProject}
            className={cn(
              "flex h-10 w-full items-center gap-2 rounded-[12px] border border-edge-2 bg-raised text-[13px] font-medium text-ink-2 transition hover:border-edge-3 hover:bg-raised-2 hover:text-ink",
              collapsed ? "justify-center" : "px-3",
            )}
          >
            <Plus className="size-4" />
            {!collapsed && <span>新建项目</span>}
          </button>
        </Tooltip>
      </div>

      <nav className={cn("flex flex-1 flex-col gap-0.5 overflow-y-auto py-2", collapsed ? "px-3.5" : "px-3")}>
        {NAV.map((it) => {
          const isActive = section === it.key;
          const Icon = it.icon;
          const badge =
            it.key === "tasks" && queue && queue.counts.queued + queue.counts.active > 0 ? queue.counts.queued + queue.counts.active : null;
          return (
            <Tooltip key={it.key} content={collapsed ? it.label : ""} side="right">
              <NavLink
                to={it.to}
                className={cn(
                  "group relative flex h-10 items-center gap-3 rounded-[10px] text-[14px] transition-colors",
                  collapsed ? "justify-center" : "px-3",
                  isActive ? "text-ink" : "text-ink-3 hover:bg-white/[0.04] hover:text-ink-2",
                )}
              >
                {isActive && (
                  <motion.span
                    layoutId="nav-active"
                    className="absolute inset-0 rounded-[10px] border border-edge-2 bg-raised-2"
                    transition={{ type: "spring", stiffness: 520, damping: 40 }}
                  />
                )}
                <span className="relative z-10 flex items-center">
                  {it.key === "tasks" && active ? (
                    <ProgressRing value={pct} size={18} stroke={2.4} />
                  ) : (
                    <Icon className={cn("size-[18px]", isActive && "text-lime")} strokeWidth={isActive ? 2.2 : 1.8} />
                  )}
                </span>
                {!collapsed && <span className="relative z-10 flex-1 font-medium">{it.label}</span>}
                {badge != null && (
                  <span
                    className={cn(
                      "num relative z-10 flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-lime px-1 text-[11px] font-bold text-on-lime",
                      collapsed && "absolute -right-1 -top-1",
                    )}
                  >
                    {badge}
                  </span>
                )}
              </NavLink>
            </Tooltip>
          );
        })}
      </nav>

      <div className={cn("border-t border-edge py-3", collapsed ? "px-3.5" : "px-4")}>
        {collapsed ? (
          <Tooltip content="展开侧栏" shortcut="[" side="right">
            <button onClick={toggle} className="flex h-9 w-full items-center justify-center rounded-lg text-ink-4 transition hover:bg-white/[0.06] hover:text-ink-2" aria-label="展开侧栏">
              <PanelLeftOpen className="size-4" />
            </button>
          </Tooltip>
        ) : (
          <div className="flex items-center justify-between gap-2 text-[12px] text-ink-4">
            <span className="flex items-center gap-1.5">
              {meta?.lan_enabled && !meta?.demo ? <Wifi className="size-3.5" /> : null}
              {meta?.demo ? "演示模式" : meta?.lan_enabled ? "局域网已开启" : "仅本机"}
            </span>
            <span className="num">v{meta?.version ?? "…"}</span>
          </div>
        )}
      </div>
    </motion.aside>
  );
}
