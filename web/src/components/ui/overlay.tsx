import { type ReactNode } from "react";
import { Tooltip as T, Popover as P, Dialog as D, DropdownMenu as M, ContextMenu as C } from "radix-ui";
import { AnimatePresence, motion } from "motion/react";
import { Check, X } from "lucide-react";
import { cn } from "@/lib/cn";

/* ---------------------------------------------------------------------------- Tooltip */
export function TooltipProvider({ children }: { children: ReactNode }) {
  return (
    <T.Provider delayDuration={350} skipDelayDuration={150}>
      {children}
    </T.Provider>
  );
}

export function Tooltip({
  content,
  children,
  side = "top",
  shortcut,
  disabled,
}: {
  content: ReactNode;
  children: ReactNode;
  side?: "top" | "bottom" | "left" | "right";
  shortcut?: string;
  disabled?: boolean;
}) {
  if (disabled || content == null || content === "") return <>{children}</>;
  return (
    <T.Root>
      <T.Trigger asChild>{children}</T.Trigger>
      <T.Portal>
        <T.Content
          side={side}
          sideOffset={7}
          className="z-[80] flex max-w-xs items-center gap-2 rounded-[8px] border border-edge-2 bg-raised-2 px-2.5 py-1.5 text-xs leading-snug text-ink shadow-[var(--shadow-pop)] animate-[pop-in_.12s_var(--ease-out)]"
        >
          <span>{content}</span>
          {shortcut && <span className="kbd">{shortcut}</span>}
        </T.Content>
      </T.Portal>
    </T.Root>
  );
}

/* ---------------------------------------------------------------------------- Popover */
export function Popover({
  trigger,
  children,
  align = "start",
  side = "bottom",
  className,
  open,
  onOpenChange,
  sideOffset = 8,
}: {
  trigger: ReactNode;
  children: ReactNode;
  align?: "start" | "center" | "end";
  side?: "top" | "bottom" | "left" | "right";
  className?: string;
  open?: boolean;
  onOpenChange?: (o: boolean) => void;
  sideOffset?: number;
}) {
  return (
    <P.Root open={open} onOpenChange={onOpenChange}>
      <P.Trigger asChild>{trigger}</P.Trigger>
      <P.Portal>
        <P.Content
          align={align}
          side={side}
          sideOffset={sideOffset}
          collisionPadding={12}
          className={cn(
            "z-[70] min-w-[200px] origin-[var(--radix-popover-content-transform-origin)] rounded-[16px] border border-edge-2 bg-raised p-2 text-sm shadow-[var(--shadow-pop)] outline-none",
            "data-[state=open]:animate-[pop-in_.16s_var(--ease-out)] data-[state=closed]:animate-[pop-out_.1s_ease-in]",
            className,
          )}
        >
          {children}
        </P.Content>
      </P.Portal>
    </P.Root>
  );
}
export const PopoverClose = P.Close;

/* ---------------------------------------------------------------------------- Dialog */
export function Dialog({
  open,
  onOpenChange,
  title,
  description,
  children,
  footer,
  width = 520,
  className,
  hideClose,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  title?: ReactNode;
  description?: ReactNode;
  children?: ReactNode;
  footer?: ReactNode;
  width?: number;
  className?: string;
  hideClose?: boolean;
}) {
  return (
    <D.Root open={open} onOpenChange={onOpenChange}>
      <AnimatePresence>
        {open && (
          <D.Portal forceMount>
            <D.Overlay asChild forceMount>
              <motion.div
                className="fixed inset-0 z-[60] bg-black/60 backdrop-blur-[2px]"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                transition={{ duration: 0.18 }}
              />
            </D.Overlay>
            <D.Content asChild forceMount aria-describedby={description ? undefined : undefined}>
              <motion.div
                className={cn(
                  "fixed left-1/2 top-1/2 z-[61] max-h-[86vh] w-[calc(100vw-32px)] overflow-hidden rounded-[20px] border border-edge-2 bg-surface shadow-[var(--shadow-pop)] outline-none",
                  className,
                )}
                style={{ maxWidth: width, x: "-50%", y: "-50%" }}
                initial={{ opacity: 0, scale: 0.96, y: "-46%" }}
                animate={{ opacity: 1, scale: 1, y: "-50%" }}
                exit={{ opacity: 0, scale: 0.97, y: "-48%" }}
                transition={{ type: "spring", stiffness: 420, damping: 34 }}
              >
                <div className="flex max-h-[86vh] flex-col">
                  {(title || !hideClose) && (
                    <div className="flex items-start gap-3 px-6 pt-5">
                      <div className="min-w-0 flex-1">
                        {title && <D.Title className="text-[16px] font-semibold text-ink">{title}</D.Title>}
                        {description ? (
                          <D.Description className="mt-1 text-[13px] text-ink-3">{description}</D.Description>
                        ) : (
                          <D.Description className="sr-only">{typeof title === "string" ? title : "对话框"}</D.Description>
                        )}
                      </div>
                      {!hideClose && (
                        <D.Close className="-mr-2 -mt-1 rounded-lg p-1.5 text-ink-3 transition hover:bg-white/[0.07] hover:text-ink" aria-label="关闭">
                          <X className="size-4" />
                        </D.Close>
                      )}
                    </div>
                  )}
                  <div className="min-h-0 flex-1 overflow-y-auto px-6 py-4">{children}</div>
                  {footer && <div className="flex items-center justify-end gap-2 border-t border-edge px-6 py-3.5">{footer}</div>}
                </div>
              </motion.div>
            </D.Content>
          </D.Portal>
        )}
      </AnimatePresence>
    </D.Root>
  );
}

/* ---------------------------------------------------------------------------- Menus */
type MenuItem =
  | { type?: "item"; label: ReactNode; icon?: ReactNode; onSelect?: () => void; danger?: boolean; disabled?: boolean; shortcut?: string; hint?: string; active?: boolean }
  | { type: "separator" }
  | { type: "label"; label: ReactNode };

const itemCls =
  "relative flex cursor-pointer select-none items-center gap-2.5 rounded-[8px] px-2.5 py-[7px] text-[13px] text-ink-2 outline-none transition-colors data-[disabled]:pointer-events-none data-[disabled]:opacity-40 data-[highlighted]:bg-white/[0.07] data-[highlighted]:text-ink";
const contentCls =
  "z-[75] min-w-[190px] rounded-[12px] border border-edge-2 bg-raised p-1.5 shadow-[var(--shadow-pop)] data-[state=open]:animate-[pop-in_.14s_var(--ease-out)]";

export function Menu({ trigger, items, align = "end" }: { trigger: ReactNode; items: MenuItem[]; align?: "start" | "end" | "center" }) {
  return (
    <M.Root>
      <M.Trigger asChild>{trigger}</M.Trigger>
      <M.Portal>
        <M.Content align={align} sideOffset={6} collisionPadding={10} className={contentCls}>
          {items.map((it, i) =>
            it.type === "separator" ? (
              <M.Separator key={i} className="my-1 h-px bg-edge" />
            ) : it.type === "label" ? (
              <M.Label key={i} className="px-2.5 pb-1 pt-1.5 text-[11px] font-medium uppercase tracking-wider text-ink-4">
                {it.label}
              </M.Label>
            ) : (
              <M.Item key={i} disabled={it.disabled} onSelect={it.onSelect} className={cn(itemCls, it.danger && "text-bad data-[highlighted]:bg-bad-soft data-[highlighted]:text-bad", it.active && "text-ink")}>
                {it.icon && <span className={cn("flex size-4 items-center justify-center [&>svg]:size-4", it.active && "text-lime")}>{it.icon}</span>}
                <span className="flex-1">{it.label}</span>
                {it.hint && <span className="text-[11px] text-ink-4">{it.hint}</span>}
                {it.shortcut && <span className="kbd">{it.shortcut}</span>}
                {it.active && <Check className="size-3.5 text-lime" />}
              </M.Item>
            ),
          )}
        </M.Content>
      </M.Portal>
    </M.Root>
  );
}

export function ContextMenu({ children, items }: { children: ReactNode; items: MenuItem[] }) {
  return (
    <C.Root>
      <C.Trigger asChild>{children}</C.Trigger>
      <C.Portal>
        <C.Content className={contentCls} collisionPadding={10}>
          {items.map((it, i) =>
            it.type === "separator" ? (
              <C.Separator key={i} className="my-1 h-px bg-edge" />
            ) : it.type === "label" ? (
              <C.Label key={i} className="px-2.5 pb-1 pt-1.5 text-[11px] font-medium text-ink-4">
                {it.label}
              </C.Label>
            ) : (
              <C.Item key={i} disabled={it.disabled} onSelect={it.onSelect} className={cn(itemCls, it.danger && "text-bad data-[highlighted]:bg-bad-soft data-[highlighted]:text-bad")}>
                {it.icon && <span className="flex size-4 items-center justify-center [&>svg]:size-4">{it.icon}</span>}
                <span className="flex-1">{it.label}</span>
                {it.shortcut && <span className="kbd">{it.shortcut}</span>}
              </C.Item>
            ),
          )}
        </C.Content>
      </C.Portal>
    </C.Root>
  );
}

export type { MenuItem };
