import { Activity, Clapperboard, FolderKanban, Images, Layers, Settings, Sparkles, type LucideIcon } from "lucide-react";

export type NavItem = { to: string; label: string; icon: LucideIcon; key: string; shortcut?: string };

export const NAV: NavItem[] = [
  { to: "/", label: "创作", icon: Sparkles, key: "create", shortcut: "G C" },
  { to: "/tasks", label: "任务", icon: Layers, key: "tasks", shortcut: "G T" },
  { to: "/library", label: "视频库", icon: Clapperboard, key: "library", shortcut: "G L" },
  { to: "/projects", label: "项目", icon: FolderKanban, key: "projects", shortcut: "G P" },
  { to: "/assets", label: "素材", icon: Images, key: "assets", shortcut: "G A" },
  { to: "/monitor", label: "监控", icon: Activity, key: "monitor", shortcut: "G M" },
  { to: "/settings", label: "设置", icon: Settings, key: "settings" },
];

export function sectionOf(pathname: string): string {
  const seg = pathname.split("/")[1] ?? "";
  return seg === "" ? "create" : seg;
}

export const TITLES: Record<string, string> = {
  create: "创作",
  tasks: "任务",
  library: "视频库",
  compare: "对比",
  projects: "项目",
  assets: "素材",
  monitor: "监控",
  settings: "设置",
  dev: "组件",
};
