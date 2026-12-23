import { useState } from "react";
import { Copy, FolderOpen, Play, Sparkles, Trash2, Wand2 } from "lucide-react";
import { toast } from "sonner";
import { Page, PageHeader } from "@/components/ui/page";
import { Button, IconButton } from "@/components/ui/button";
import { Badge, EmptyState, Kbd, ProgressBar, ProgressRing, Skeleton, Stat, StatusDot } from "@/components/ui/feedback";
import { Checkbox, Field, Input, Segmented, Select, Slider, Switch, Textarea } from "@/components/ui/controls";
import { Dialog, Menu, Popover, Tooltip } from "@/components/ui/overlay";

export function DevUiPage() {
  const [seg, setSeg] = useState<"ref" | "t2v" | "i2v">("ref");
  const [sw, setSw] = useState(true);
  const [sl, setSl] = useState(40);
  const [sel, setSel] = useState("0.4");
  const [cb, setCb] = useState(true);
  const [dlg, setDlg] = useState(false);
  const [p, setP] = useState(0.42);
  return (
    <Page>
      <PageHeader title="组件一览" note="开发用：所有基础组件的状态" />
      <div className="grid gap-5 lg:grid-cols-2">
        <section className="card p-5">
          <div className="panel-title mb-3">按钮</div>
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="primary" icon={<Sparkles className="size-4" />}>生成</Button>
            <Button>次要</Button>
            <Button variant="outline">描边</Button>
            <Button variant="ghost">幽灵</Button>
            <Button variant="soft">柔和</Button>
            <Button variant="danger" icon={<Trash2 className="size-4" />}>删除</Button>
            <Button variant="primary" loading>提交中</Button>
            <Button variant="primary" disabled>不可用</Button>
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <Button size="xs">XS</Button>
            <Button size="sm">SM</Button>
            <Button size="md">MD</Button>
            <Button size="lg" variant="primary">LG</Button>
            <IconButton label="复制路径" shortcut="Ctrl C"><Copy className="size-4" /></IconButton>
            <IconButton label="打开文件夹" variant="secondary"><FolderOpen className="size-4" /></IconButton>
            <IconButton label="播放" variant="primary"><Play className="size-4" /></IconButton>
            <IconButton label="已选中" active><Wand2 className="size-4" /></IconButton>
          </div>
        </section>
        <section className="card p-5">
          <div className="panel-title mb-3">输入</div>
          <div className="flex flex-col gap-3">
            <Segmented value={seg} onChange={setSeg} options={[{ value: "ref", label: "参考生视频" }, { value: "t2v", label: "文生视频" }, { value: "i2v", label: "图生视频", badge: <Badge tone="warn">实验</Badge> }]} />
            <div className="flex items-center gap-4">
              <Switch checked={sw} onChange={setSw} label="开关" />
              <Checkbox checked={cb} onChange={setCb} label="复选框" />
              <Select value={sel} onChange={setSel} className="w-48" options={[{ value: "0.4", label: "0.4 MP", hint: "864×480" }, { value: "0.6", label: "0.6 MP", hint: "1056×608" }, { value: "1.0", label: "1.0 MP", hint: "≈768P" }]} />
            </div>
            <Slider value={sl} onChange={setSl} />
            <Input placeholder="输入框" />
            <Textarea rows={2} placeholder="多行输入" />
            <Field label="带说明的字段" hint="说明文字放在这里" inline>
              <Switch checked={sw} onChange={setSw} />
            </Field>
          </div>
        </section>
        <section className="card p-5">
          <div className="panel-title mb-3">反馈</div>
          <div className="flex flex-wrap items-center gap-2">
            <Badge>默认</Badge>
            <Badge tone="lime">采用</Badge>
            <Badge tone="ok" dot>成功</Badge>
            <Badge tone="warn">未评估</Badge>
            <Badge tone="bad">失败</Badge>
            <Badge tone="info">外部</Badge>
            <StatusDot tone="ok" pulse />
            <StatusDot tone="warn" />
            <StatusDot tone="bad" />
            <Kbd>Ctrl</Kbd>
            <Kbd>K</Kbd>
          </div>
          <div className="mt-4 flex items-center gap-4">
            <ProgressRing value={p} size={40} stroke={4}>
              <span className="num text-[11px] text-ink-2">{Math.round(p * 100)}</span>
            </ProgressRing>
            <ProgressRing value={0} size={28} indeterminate />
            <div className="flex-1">
              <ProgressBar value={p} running />
              <div className="mt-2 flex gap-2">
                <Button size="xs" onClick={() => setP((v) => Math.max(0, v - 0.1))}>−</Button>
                <Button size="xs" onClick={() => setP((v) => Math.min(1, v + 0.1))}>+</Button>
              </div>
            </div>
          </div>
          <div className="mt-4 grid grid-cols-3 gap-3">
            <Stat label="排队" value="3" sub="预计 31 分" />
            <Stat label="今日完成" value="12" tone="lime" />
            <Stat label="失败" value="1" tone="bad" />
          </div>
          <div className="mt-4 space-y-2">
            <Skeleton className="h-4 w-2/3" />
            <Skeleton className="h-4 w-1/2" />
          </div>
        </section>
        <section className="card p-5">
          <div className="panel-title mb-3">浮层</div>
          <div className="flex flex-wrap gap-2">
            <Tooltip content="这是提示" shortcut="T"><Button>悬停提示</Button></Tooltip>
            <Popover trigger={<Button>弹层</Button>}>
              <div className="p-2 text-[13px] text-ink-2">弹层内容</div>
            </Popover>
            <Menu
              trigger={<Button>菜单</Button>}
              items={[
                { label: "同参数再来", icon: <Sparkles /> },
                { label: "打开文件夹", icon: <FolderOpen />, shortcut: "O" },
                { type: "separator" },
                { label: "移到回收站", icon: <Trash2 />, danger: true },
              ]}
            />
            <Button onClick={() => setDlg(true)}>对话框</Button>
            <Button onClick={() => toast.success("已加入队列", { description: "预计 10 分钟后完成" })}>提示条</Button>
          </div>
          <Dialog open={dlg} onOpenChange={setDlg} title="对话框标题" description="对话框说明" footer={<><Button variant="ghost" onClick={() => setDlg(false)}>取消</Button><Button variant="primary" onClick={() => setDlg(false)}>确定</Button></>}>
            <div className="text-[13px] text-ink-2">对话框内容。</div>
          </Dialog>
        </section>
      </div>
      <div className="card mt-5">
        <EmptyState icon={<Sparkles />} title="空状态" description="还没有内容时显示的说明，以及下一步可以做什么。" action={<Button variant="primary">去创作</Button>} />
      </div>
    </Page>
  );
}
