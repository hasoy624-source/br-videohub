import { useEffect, useState } from "react";
import { Command } from "cmdk";
import { Dialog as D } from "radix-ui";
import { useNavigate } from "react-router";
import { AnimatePresence, motion } from "motion/react";
import { CornerDownLeft, FolderPlus, Pause, Play, Power, Search, Sparkles, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { NAV } from "./nav";
import { post } from "@/lib/api";
import { useLive } from "@/stores/live";
import { useQuery } from "@tanstack/react-query";
import { get } from "@/lib/api";

type Hit = { id: string; name: string; prompt_text?: string | null; project_name?: string | null };

export function CommandPalette({ open, onOpenChange, onNewProject }: { open: boolean; onOpenChange: (o: boolean) => void; onNewProject: () => void }) {
  const nav = useNavigate();
  const [q, setQ] = useState("");
  const queue = useLive((s) => s.queue);
  const comfy = useLive((s) => s.comfy);
  useEffect(() => {
    if (!open) setQ("");
  }, [open]);
  const hits = useQuery({
    queryKey: ["cmdk-videos", q],
    queryFn: () => get<{ items: Hit[] }>(`/api/videos?limit=6&q=${encodeURIComponent(q)}`),
    enabled: open && q.trim().length >= 2,
    staleTime: 5_000,
  });
  const run = (fn: () => void) => {
    onOpenChange(false);
    setTimeout(fn, 10);
  };
  const act = async (path: string, ok: string) => {
    try {
      await post(path);
      toast.success(ok);
    } catch (e) {
      toast.error((e as Error).message);
    }
  };
  const item =
    "flex cursor-pointer items-center gap-3 rounded-[10px] px-3 py-2.5 text-[14px] text-ink-2 data-[selected=true]:bg-white/[0.07] data-[selected=true]:text-ink";
  return (
    <D.Root open={open} onOpenChange={onOpenChange}>
      <AnimatePresence>
        {open && (
          <D.Portal forceMount>
            <D.Overlay asChild forceMount>
              <motion.div className="fixed inset-0 z-[90] bg-black/55 backdrop-blur-[2px]" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.15 }} />
            </D.Overlay>
            <D.Content asChild forceMount>
              <motion.div
                className="fixed left-1/2 top-[14vh] z-[91] w-[calc(100vw-32px)] max-w-[620px] overflow-hidden rounded-[20px] border border-edge-2 bg-raised shadow-[var(--shadow-pop)]"
                style={{ x: "-50%" }}
                initial={{ opacity: 0, y: -10, scale: 0.98 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                exit={{ opacity: 0, y: -6, scale: 0.98 }}
                transition={{ type: "spring", stiffness: 480, damping: 36 }}
              >
                <D.Title className="sr-only">搜索与命令</D.Title>
                <D.Description className="sr-only">跳转页面、搜索视频或执行操作</D.Description>
                <Command label="搜索与命令" shouldFilter loop>
                  <div className="flex items-center gap-3 border-b border-edge px-4">
                    <Search className="size-4 text-ink-4" />
                    <Command.Input
                      value={q}
                      onValueChange={setQ}
                      placeholder="跳转页面、搜索视频提示词、执行操作…"
                      className="h-14 flex-1 bg-transparent text-[16px] text-ink outline-none placeholder:text-ink-4"
                    />
                    <span className="kbd">Esc</span>
                  </div>
                  <Command.List className="max-h-[56vh] overflow-y-auto p-2">
                    <Command.Empty className="px-3 py-8 text-center text-[13px] text-ink-4">没有匹配的结果</Command.Empty>
                    <Command.Group heading="跳转" className="[&_[cmdk-group-heading]]:px-3 [&_[cmdk-group-heading]]:pb-1 [&_[cmdk-group-heading]]:pt-2 [&_[cmdk-group-heading]]:text-[11px] [&_[cmdk-group-heading]]:text-ink-4">
                      {NAV.map((n) => (
                        <Command.Item key={n.key} value={`跳转 ${n.label} ${n.key}`} onSelect={() => run(() => nav(n.to))} className={item}>
                          <n.icon className="size-4 text-ink-3" />
                          {n.label}
                          {n.shortcut && <span className="ml-auto text-[11px] text-ink-4">{n.shortcut}</span>}
                        </Command.Item>
                      ))}
                    </Command.Group>
                    <Command.Group heading="操作" className="[&_[cmdk-group-heading]]:px-3 [&_[cmdk-group-heading]]:pb-1 [&_[cmdk-group-heading]]:pt-2 [&_[cmdk-group-heading]]:text-[11px] [&_[cmdk-group-heading]]:text-ink-4">
                      <Command.Item value="新建 生成 创作" onSelect={() => run(() => nav("/"))} className={item}>
                        <Sparkles className="size-4 text-ink-3" /> 新建生成
                      </Command.Item>
                      <Command.Item value="新建项目" onSelect={() => run(onNewProject)} className={item}>
                        <FolderPlus className="size-4 text-ink-3" /> 新建项目
                      </Command.Item>
                      {queue?.paused ? (
                        <Command.Item value="继续队列 恢复" onSelect={() => run(() => act("/api/queue/resume", "队列已继续"))} className={item}>
                          <Play className="size-4 text-ink-3" /> 继续队列
                        </Command.Item>
                      ) : (
                        <Command.Item value="暂停队列" onSelect={() => run(() => act("/api/queue/pause", "队列已暂停，当前任务会跑完"))} className={item}>
                          <Pause className="size-4 text-ink-3" /> 暂停队列
                        </Command.Item>
                      )}
                      {comfy?.state === "offline" && comfy?.can_control && (
                        <Command.Item value="启动 ComfyUI" onSelect={() => run(() => act("/api/comfy/start", "正在启动 ComfyUI…"))} className={item}>
                          <Power className="size-4 text-ink-3" /> 启动 ComfyUI
                        </Command.Item>
                      )}
                      {comfy && comfy.state !== "offline" && comfy.can_control && (
                        <Command.Item value="释放显存 free" onSelect={() => run(() => act("/api/comfy/free", "已请求 ComfyUI 释放显存"))} className={item}>
                          <Trash2 className="size-4 text-ink-3" /> 释放显存
                        </Command.Item>
                      )}
                    </Command.Group>
                    {hits.data?.items?.length ? (
                      <Command.Group heading="视频" className="[&_[cmdk-group-heading]]:px-3 [&_[cmdk-group-heading]]:pb-1 [&_[cmdk-group-heading]]:pt-2 [&_[cmdk-group-heading]]:text-[11px] [&_[cmdk-group-heading]]:text-ink-4">
                        {hits.data.items.map((v) => (
                          <Command.Item key={v.id} value={`视频 ${v.name} ${v.prompt_text ?? ""} ${q}`} onSelect={() => run(() => nav(`/library/${v.id}`))} className={item}>
                            <img src={`/api/videos/${v.id}/poster.jpg`} className="h-8 w-14 rounded-md object-cover" alt="" />
                            <div className="min-w-0 flex-1">
                              <div className="truncate text-ink">{v.name}</div>
                              <div className="truncate text-[12px] text-ink-4">{(v.prompt_text ?? "").slice(0, 80)}</div>
                            </div>
                            <CornerDownLeft className="size-3.5 text-ink-4" />
                          </Command.Item>
                        ))}
                      </Command.Group>
                    ) : null}
                  </Command.List>
                </Command>
              </motion.div>
            </D.Content>
          </D.Portal>
        )}
      </AnimatePresence>
    </D.Root>
  );
}
