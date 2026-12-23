import { useEffect, useRef, useState } from "react";
import { NavLink, useLocation, useNavigate, useOutlet } from "react-router";
import { AnimatePresence, motion } from "motion/react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRound, Loader2, WifiOff } from "lucide-react";
import { toast } from "sonner";
import { Sidebar, Logo } from "./Sidebar";
import { TopBar } from "./TopBar";
import { CommandPalette } from "./CommandPalette";
import { NAV, sectionOf } from "./nav";
import { useUi } from "@/stores/ui";
import { wireLive, useLive } from "@/stores/live";
import { useRtStatus, useTopic } from "@/lib/ws";
import { get, onAuthRequired, post } from "@/lib/api";
import type { AuthState } from "@/lib/meta";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/overlay";
import { Input, Textarea } from "@/components/ui/controls";
import { cn } from "@/lib/cn";
import { useTitleProgress } from "./useTitleProgress";
import { ShortcutsDialog } from "./ShortcutsDialog";
import { ConfirmHost } from "@/components/ui/confirm";
import { useJobNotifications } from "./useNotifications";

export function AppShell() {
  const qc = useQueryClient();
  const auth = useQuery({ queryKey: ["auth"], queryFn: () => get<AuthState>("/api/auth/state"), staleTime: 60_000, retry: 3 });
  useEffect(() => onAuthRequired(() => qc.invalidateQueries({ queryKey: ["auth"] })), [qc]);
  if (auth.isLoading) return <Splash />;
  if (auth.error) return <Splash error={(auth.error as Error).message} />;
  if (auth.data && !auth.data.authed) return <LoginScreen state={auth.data} />;
  return <Shell />;
}

function Splash({ error }: { error?: string }) {
  return (
    <div className="grid-dots flex h-full flex-col items-center justify-center gap-5 bg-base">
      <Logo />
      {error ? (
        <div className="flex flex-col items-center gap-3 text-[13px] text-ink-3">
          <span>{error}</span>
          <Button size="sm" onClick={() => location.reload()}>重试</Button>
        </div>
      ) : (
        <Loader2 className="size-5 animate-spin text-ink-4" />
      )}
    </div>
  );
}

function LoginScreen({ state }: { state: AuthState }) {
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const qc = useQueryClient();
  const submit = async () => {
    if (!code.trim()) return;
    setBusy(true);
    try {
      await post("/api/auth/login", { code: code.trim() });
      await qc.invalidateQueries();
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="grid-dots relative flex h-full items-center justify-center overflow-hidden bg-base px-4">
      <div className="pointer-events-none absolute -top-40 left-1/2 size-[520px] -translate-x-1/2 rounded-full bg-lime/10 blur-[120px]" />
      <motion.div
        initial={{ opacity: 0, y: 14 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.4, ease: [0.22, 1, 0.36, 1] }}
        className="card relative w-full max-w-[380px] p-7"
      >
        <Logo />
        <div className="mt-6 text-[20px] font-semibold">输入访问码</div>
        <div className="mt-1 text-[13px] text-ink-3">
          {state.code_set ? "你在局域网里访问这台电脑上的工作台，需要先输入访问码。" : "这台电脑还没有设置访问码。请先在电脑上打开工作台，在「设置 → 局域网」里设置。"}
        </div>
        <form
          className="mt-5 flex flex-col gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            submit();
          }}
        >
          <Input icon={<KeyRound />} type="password" autoFocus placeholder="访问码" value={code} onChange={(e) => setCode(e.target.value)} disabled={!state.code_set} />
          <Button variant="primary" size="lg" type="submit" loading={busy} disabled={!state.code_set || !code.trim()}>
            进入工作台
          </Button>
        </form>
      </motion.div>
    </div>
  );
}

function ConnBanner() {
  const status = useRtStatus();
  const [show, setShow] = useState(false);
  useEffect(() => {
    if (status === "open") {
      setShow(false);
      return;
    }
    const t = setTimeout(() => setShow(true), 1800);
    return () => clearTimeout(t);
  }, [status]);
  return (
    <AnimatePresence>
      {show && (
        <motion.div
          initial={{ height: 0, opacity: 0 }}
          animate={{ height: "auto", opacity: 1 }}
          exit={{ height: 0, opacity: 0 }}
          className="overflow-hidden border-b border-warn/20 bg-warn-soft"
        >
          <div className="flex items-center justify-center gap-2 py-1.5 text-[13px] text-warn">
            <WifiOff className="size-3.5" />
            与工作台后端的连接断开了，正在重连… 数据可能不是最新的。
          </div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

function MobileNav() {
  const loc = useLocation();
  const section = sectionOf(loc.pathname);
  const items = NAV.filter((n) => ["create", "tasks", "library", "projects", "monitor"].includes(n.key));
  const queue = useLive((s) => s.queue);
  return (
    <nav className="flex h-[62px] shrink-0 items-stretch border-t border-edge bg-side/95 pb-[env(safe-area-inset-bottom)] backdrop-blur-xl md:hidden">
      {items.map((n) => {
        const active = section === n.key;
        const badge = n.key === "tasks" && queue ? queue.counts.queued + queue.counts.active : 0;
        return (
          <NavLink key={n.key} to={n.to} className={cn("relative flex flex-1 flex-col items-center justify-center gap-0.5 text-[11px]", active ? "text-lime" : "text-ink-3")}>
            <n.icon className="size-5" strokeWidth={active ? 2.2 : 1.8} />
            {n.label}
            {badge > 0 && <span className="num absolute right-[22%] top-2 rounded-full bg-lime px-1.5 text-[11px] font-bold text-on-lime">{badge}</span>}
          </NavLink>
        );
      })}
    </nav>
  );
}

function NewProjectDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");
  const [busy, setBusy] = useState(false);
  const nav = useNavigate();
  const qc = useQueryClient();
  useEffect(() => {
    if (open) {
      setName("");
      setDesc("");
    }
  }, [open]);
  const create = async () => {
    if (!name.trim()) return;
    setBusy(true);
    try {
      const p = await post<{ id: string }>("/api/projects", { name: name.trim(), description: desc.trim() });
      qc.invalidateQueries({ queryKey: ["projects"] });
      onOpenChange(false);
      toast.success("项目已创建");
      nav(`/projects/${p.id}`);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="新建项目"
      description="一个项目对应一部短剧或一组视频，里面可以分集、分片段管理。"
      footer={
        <>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>取消</Button>
          <Button variant="primary" onClick={create} loading={busy} disabled={!name.trim()}>创建</Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        <Input autoFocus placeholder="输入项目名称" value={name} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === "Enter" && create()} />
        <Textarea rows={3} placeholder="简介（可选）" value={desc} onChange={(e) => setDesc(e.target.value)} />
      </div>
    </Dialog>
  );
}

function isTyping(e: KeyboardEvent) {
  const t = e.target as HTMLElement | null;
  if (!t) return false;
  return t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName) || !!t.closest(".cm-editor");
}

function Shell() {
  useEffect(() => wireLive(), []);
  useTopic("sys", "comfy", "queue", "jobs", "library", "alerts", "compute");
  useTitleProgress();
  useJobNotifications();
  const outlet = useOutlet();
  const loc = useLocation();
  const nav = useNavigate();
  const section = sectionOf(loc.pathname);
  const toggleSidebar = useUi((s) => s.toggleSidebar);
  const [palette, setPalette] = useState(false);
  const [newProject, setNewProject] = useState(false);
  const [shortcuts, setShortcuts] = useState(false);
  const gPending = useRef<number | null>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPalette((p) => !p);
        return;
      }
      if (isTyping(e) || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === "[") {
        toggleSidebar();
        return;
      }
      if (e.key === "?") {
        setShortcuts(true);
        return;
      }
      if (gPending.current) {
        const map: Record<string, string> = { c: "/", t: "/tasks", l: "/library", p: "/projects", a: "/assets", m: "/monitor", s: "/settings" };
        const to = map[e.key.toLowerCase()];
        window.clearTimeout(gPending.current);
        gPending.current = null;
        if (to) {
          e.preventDefault();
          nav(to);
        }
        return;
      }
      if (e.key.toLowerCase() === "g") {
        gPending.current = window.setTimeout(() => (gPending.current = null), 900);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [nav, toggleSidebar]);

  return (
    <div className="flex h-full bg-base">
      <Sidebar onNewProject={() => setNewProject(true)} />
      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar onSearch={() => setPalette(true)} />
        <ConnBanner />
        <main className="relative min-h-0 flex-1 overflow-hidden">
          <AnimatePresence mode="wait" initial={false}>
            <motion.div
              key={section}
              className="absolute inset-0 overflow-y-auto overflow-x-hidden"
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0, transition: { duration: 0.22, ease: [0.22, 1, 0.36, 1] } }}
              exit={{ opacity: 0, y: -4, transition: { duration: 0.1 } }}
            >
              {outlet}
            </motion.div>
          </AnimatePresence>
        </main>
        <MobileNav />
      </div>
      <CommandPalette open={palette} onOpenChange={setPalette} onNewProject={() => setNewProject(true)} />
      <NewProjectDialog open={newProject} onOpenChange={setNewProject} />
      <ShortcutsDialog open={shortcuts} onOpenChange={setShortcuts} />
      <ConfirmHost />
    </div>
  );
}
