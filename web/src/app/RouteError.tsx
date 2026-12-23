import { useNavigate, useRouteError } from "react-router";
import { AlertTriangle, Compass } from "lucide-react";
import { EmptyState } from "@/components/ui/feedback";
import { Button } from "@/components/ui/button";

export function RouteError({ notFound }: { notFound?: boolean }) {
  const err = useRouteError() as Error | undefined;
  const nav = useNavigate();
  if (notFound)
    return (
      <EmptyState
        icon={<Compass />}
        title="没有这个页面"
        description="链接可能写错了，或者这个页面已经移动。"
        action={<Button variant="primary" onClick={() => nav("/")}>回到创作</Button>}
      />
    );
  return (
    <div className="flex h-full items-center justify-center bg-base">
      <EmptyState
        icon={<AlertTriangle />}
        title="页面出错了"
        description={<span className="font-mono text-xs">{err?.message ?? String(err)}</span>}
        action={
          <>
            <Button onClick={() => location.reload()}>刷新</Button>
            <Button variant="primary" onClick={() => nav("/")}>回到创作</Button>
          </>
        }
      />
    </div>
  );
}
