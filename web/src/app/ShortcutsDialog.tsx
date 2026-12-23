import { Dialog } from "@/components/ui/overlay";

const GROUPS: { title: string; items: [string, string][] }[] = [
  {
    title: "全局",
    items: [
      ["Ctrl K", "搜索与命令"],
      ["G 然后 C/T/L/P/A/M", "跳到 创作/任务/视频库/项目/素材/监控"],
      ["[", "收起/展开侧栏"],
      ["?", "显示这张速查表"],
    ],
  },
  {
    title: "创作",
    items: [
      ["Ctrl Enter", "生成"],
      ["点参考图", "把它的标签插到提示词里"],
    ],
  },
  {
    title: "审片",
    items: [
      ["空格 / K", "播放 / 暂停"],
      ["J / L", "后退 / 前进 2 秒"],
      ["← / →", "逐帧"],
      ["Shift ← / →", "后退 / 前进 1 秒"],
      ["↑ / ↓", "上一条 / 下一条"],
      ["1 – 5", "打星"],
      ["A", "采用"],
      ["X", "废弃"],
      ["F", "收藏"],
      ["C", "截当前帧存为素材"],
      ["[ / ]", "设置区间循环起点 / 终点"],
      ["\\", "取消区间循环"],
      ["M", "在当前时间记一条问题"],
      ["I", "显示/隐藏信息面板"],
      ["Esc", "关闭"],
    ],
  },
];

export function ShortcutsDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title="快捷键" width={640}>
      <div className="grid gap-6 sm:grid-cols-2">
        {GROUPS.map((g) => (
          <div key={g.title} className={g.title === "审片" ? "sm:row-span-2" : ""}>
            <div className="mb-2 text-[12px] font-semibold text-ink-3">{g.title}</div>
            <div className="flex flex-col gap-1.5">
              {g.items.map(([k, v]) => (
                <div key={k} className="flex items-center justify-between gap-3 text-[13px]">
                  <span className="text-ink-2">{v}</span>
                  <span className="flex gap-1">
                    {k.split(" ").filter((x) => x !== "然后" && x !== "/").map((p, i) => (
                      <span key={i} className="kbd">{p}</span>
                    ))}
                  </span>
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
    </Dialog>
  );
}
