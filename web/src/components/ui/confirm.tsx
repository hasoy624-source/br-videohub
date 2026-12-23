import { type ReactNode } from "react";
import { create } from "zustand";
import { AlertTriangle } from "lucide-react";
import { Dialog } from "./overlay";
import { Button } from "./button";

type Req = {
  title: ReactNode;
  description?: ReactNode;
  confirmText?: string;
  cancelText?: string;
  danger?: boolean;
  focusCancel?: boolean;
  resolve: (v: boolean) => void;
};

const useConfirmStore = create<{ req: Req | null; set: (r: Req | null) => void }>((set) => ({ req: null, set: (req) => set({ req }) }));

export function confirm(opts: Omit<Req, "resolve">): Promise<boolean> {
  return new Promise((resolve) => {
    if (useConfirmStore.getState().req) { resolve(false); return; }
    useConfirmStore.getState().set({ ...opts, resolve });
  });
}

export function ConfirmHost() {
  const req = useConfirmStore((s) => s.req);
  const set = useConfirmStore((s) => s.set);
  const close = (v: boolean) => {
    req?.resolve(v);
    set(null);
  };
  return (
    <Dialog
      open={!!req}
      onOpenChange={(o) => !o && close(false)}
      width={440}
      hideClose
      title={
        req ? (
          <span className="flex items-center gap-2.5">
            {req.danger && (
              <span className="flex size-8 items-center justify-center rounded-full bg-bad-soft text-bad">
                <AlertTriangle className="size-4" />
              </span>
            )}
            {req.title}
          </span>
        ) : null
      }
      footer={
        <>
          <Button variant="ghost" autoFocus={req?.focusCancel} onClick={() => close(false)}>
            {req?.cancelText ?? "取消"}
          </Button>
          <Button variant={req?.danger ? "danger" : "primary"} onClick={() => close(true)} autoFocus={!req?.focusCancel}>
            {req?.confirmText ?? "确定"}
          </Button>
        </>
      }
    >
      {req?.description && <div className="break-words text-[14px] leading-relaxed text-ink-2">{req.description}</div>}
    </Dialog>
  );
}
