import { type ReactNode, useEffect, useMemo, useState } from "react";
import { useLocation } from "react-router";
import QRCode from "qrcode";
import { ChevronDown, Bell, Clapperboard, Cloud, Globe, KeyRound, Monitor, Plus, Settings2, ShieldCheck, Sparkles, X } from "lucide-react";
import { toast } from "sonner";
import { Page, PageHeader } from "@/components/ui/page";
import { Button } from "@/components/ui/button";
import { Input, Segmented, Select, Switch, Textarea } from "@/components/ui/controls";
import { Badge, Skeleton } from "@/components/ui/feedback";
import { useSaveSettings, useSettings, type Settings } from "@/lib/settings";
import { useMeta } from "@/lib/meta";
import { post } from "@/lib/api";
import { cn } from "@/lib/cn";
import { NumberField, Row, Section } from "./parts";
import { ComputeSection } from "./ComputeSection";

function Advanced({label,children}:{label:string;children:ReactNode}) {
  const [open,setOpen]=useState(false);
  return <div className="border-t border-edge py-2">
    <button type="button" aria-expanded={open} onClick={()=>setOpen(!open)} className="flex w-full items-center justify-between py-2 text-[13px] text-ink-2 hover:text-lime">
      {label}<ChevronDown className={cn("size-4 transition-transform",open&&"rotate-180")}/>
    </button>
    {open && children}
  </div>;
}

const SECTIONS = [
  { key: "gen", label: "生成默认值", icon: Sparkles },
  { key: "guard", label: "资源守护", icon: ShieldCheck },
  { key: "comfy", label: "ComfyUI", icon: Settings2 },
  { key: "compute", label: "算力", icon: Cloud },
  { key: "library", label: "视频库", icon: Clapperboard },
  { key: "notify", label: "通知", icon: Bell },
  { key: "lan", label: "局域网", icon: Globe },
  { key: "ui", label: "外观", icon: Monitor },
] as const;

function ListEditor({ items, onChange, placeholder }: { items: string[]; onChange: (v: string[]) => void; placeholder: string }) {
  const [draft, setDraft] = useState("");
  const add = () => {
    const v = draft.trim();
    if (!v || items.includes(v)) return;
    onChange([...items, v]);
    setDraft("");
  };
  return (
    <div className="flex flex-col gap-2">
      {items.map((it) => (
        <div key={it} className="flex h-9 items-center gap-2 rounded-[10px] border border-edge bg-sunken pl-3 pr-1.5 text-[13px] text-ink-2">
          <span className="min-w-0 flex-1 truncate font-mono text-[12px]">{it}</span>
          <button onClick={() => onChange(items.filter((x) => x !== it))} className="flex size-6 items-center justify-center rounded-[6px] text-ink-4 hover:bg-white/10 hover:text-ink" aria-label={`移除 ${it}`}>
            <X className="size-3.5" />
          </button>
        </div>
      ))}
      <div className="flex gap-2">
        <Input className="flex-1" placeholder={placeholder} value={draft} onChange={(e) => setDraft(e.target.value)} onKeyDown={(e) => e.key === "Enter" && add()} />
        <Button icon={<Plus className="size-4" />} onClick={add}>添加</Button>
      </div>
    </div>
  );
}

function LanSection({ s, save }: { s: Settings; save: (p: Partial<Settings>) => void }) {
  const meta = useMeta().data;
  const [code, setCode] = useState("");
  const [qr, setQr] = useState<string | null>(null);
  const url = meta?.lan_urls?.[0];
  useEffect(() => {
    if (!url) return;
    QRCode.toDataURL(url, { margin: 1, width: 220, color: { dark: "#0e1117", light: "#ffffff" } }).then(setQr).catch(() => setQr(null));
  }, [url]);
  const setAccess = async () => {
    try {
      await post("/api/auth/code", { code });
      toast.success("访问码已设置，手机上输入它就能进入");
      setCode("");
    } catch (e) {
      toast.error((e as Error).message);
    }
  };
  return (
    <Section id="lan" title="局域网" desc="在可信局域网内共享审片与任务进度。文件和引擎管理仅限主机操作。">
      <Row label="允许局域网访问" hint="重启工作台后生效。仅建议在可信网络中启用。">
        <Switch checked={s.lan.enabled} onChange={(v) => save({ lan: { ...s.lan, enabled: v } })} disabled={!meta?.local} />
      </Row>
      <Row label="访问码" hint={s.lan.code_set ? "修改后，已连接设备需重新登录。" : "首次访问前需设置访问码。"}>
        <Input type="password" icon={<KeyRound />} className="w-[200px]" placeholder={s.lan.code_set ? "输入新访问码" : "至少 4 位"} value={code} onChange={(e) => setCode(e.target.value)} disabled={!meta?.local} />
        <Button variant="primary" onClick={setAccess} disabled={code.trim().length < 4 || !meta?.local}>
          {s.lan.code_set ? "更换" : "设置"}
        </Button>
      </Row>
      {meta?.local && <Advanced label="查看访问地址与二维码">
            <Row label="扫码访问" hint="使用 HTTP 连接，任务通知仅在页面内显示。" stack>
        {meta?.demo ? (
          <div className="text-[13px] text-ink-4">演示模式只监听本机，不开放局域网。</div>
        ) : (
          <div className="flex flex-wrap items-center gap-5 rounded-[12px] border border-edge bg-sunken p-4">
            {qr ? <img src={qr} alt="局域网地址二维码" className="size-[120px] rounded-[8px]" /> : <Skeleton className="size-[120px]" />}
            <div className="flex min-w-0 flex-col gap-1">
              {(meta?.lan_urls ?? []).map((u) => (
                <code key={u} className="num select-all text-[13px] text-lime">{u}</code>
              ))}
              {!meta?.lan_urls?.length && <span className="text-[13px] text-ink-4">没有找到局域网地址</span>}
            </div>
          </div>
        )}
      </Row>
            </Advanced>}
    </Section>
  );
}

export function SettingsPage() {
  const q = useSettings();
  const m = useSaveSettings();
  const meta = useMeta().data;
  const [active, setActive] = useState<string>("gen");
  const s = q.data;
  const save = (patch: Partial<Settings>) =>
    m.mutate(patch as never, {
      onSuccess: () => toast.success("已保存", { duration: 1200 }),
    });
  const flagsText = useMemo(() => (s ? s.comfy.flags.join(" ") : ""), [s]);
  const [flags, setFlags] = useState("");
  useEffect(() => setFlags(flagsText), [flagsText]);
  const [games, setGames] = useState<string>("");
  useEffect(() => setGames(s ? s.guard.game_processes.join("\n") : ""), [s]);
  // links like /settings#s-compute: the sections only exist once the settings have loaded
  const loc = useLocation();
  const loaded = !!s;
  useEffect(() => {
    if (!loaded || !loc.hash.startsWith("#s-")) return;
    setActive(loc.hash.slice(3));
    const t = setTimeout(() => document.getElementById(loc.hash.slice(1))?.scrollIntoView({ behavior: "smooth", block: "start" }), 60);
    return () => clearTimeout(t);
  }, [loaded, loc.hash]);
  if (!s) return <Page><Skeleton className="h-96 rounded-[20px]" /></Page>;
  const local = meta?.local ?? true;
  const d = s.defaults;
  const g = s.guard;
  return (
    <Page>
      <PageHeader title="设置" note={local ? "改动会立即保存，启动参数和接口需单独保存" : "远程访问仅支持调整外观和通知"} />
      <div className="grid gap-8 lg:grid-cols-[184px_minmax(0,760px)]">
        <nav className="sticky top-6 hidden h-fit flex-col gap-0.5 lg:flex">
          {SECTIONS.map((sec) => (
            <a
              key={sec.key}
              href={`#s-${sec.key}`}
              onClick={() => setActive(sec.key)}
              className={cn("flex h-9 items-center gap-2.5 rounded-[10px] px-3 text-[13px] transition-colors", active === sec.key ? "bg-raised-2 text-ink" : "text-ink-3 hover:bg-white/[0.04] hover:text-ink-2")}
            >
              <sec.icon className={cn("size-4", active === sec.key && "text-lime")} />
              {sec.label}
            </a>
          ))}
        </nav>
        <div className="flex min-w-0 flex-col gap-4">
          <Section id="gen" title="生成默认值" desc="用于视频创作与新建项目，可在提交前调整。">
            <Row label="默认模式">
              <Segmented value={d.mode} onChange={(v) => save({ defaults: { ...d, mode: v } })} options={[{ value: "ref2va", label: "参考生视频" }, { value: "t2v", label: "文生视频" }, { value: "i2v", label: "图生视频" }]} />
            </Row>
            <Row label="时长" hint="请与提示词中的时间线保持一致">
              <NumberField value={d.seconds} onChange={(v) => save({ defaults: { ...d, seconds: v } })} step={0.1} min={1} max={20} suffix="秒" />
            </Row>
            <Row label="画幅">
              <Select value={d.aspect} onChange={(v) => save({ defaults: { ...d, aspect: v } })} className="w-[168px]" options={["16:9 (Widescreen)", "9:16 (Portrait Widescreen)", "1:1 (Square)", "4:3 (Standard)", "3:4 (Portrait Standard)", "3:2 (Photo)", "2:3 (Portrait Photo)", "21:9 (Ultrawide)"].map((a) => ({ value: a, label: a.split(" ")[0] }))} />
            </Row>
            <Row label="清晰度" hint="较高分辨率需要更多计算资源">
              <Select value={String(d.megapixels)} onChange={(v) => save({ defaults: { ...d, megapixels: Number(v) } })} className="w-[168px]" options={[{ value: "0.4", label: "480P", hint: "864×480" }, { value: "0.6", label: "600P", hint: "1056×608" }, { value: "1", label: "768P", hint: "1376×768" }]} />
            </Row>
            <Row label="步数">
              <NumberField value={d.steps} onChange={(v) => save({ defaults: { ...d, steps: v } })} min={2} max={60} suffix="步" />
            </Row>
            <Row label="调度器">
              <Select value={d.scheduler} onChange={(v) => save({ defaults: { ...d, scheduler: v } })} className="w-[168px]" options={[{ value: "simple", label: "simple" }, { value: "beta", label: "beta" }, { value: "normal", label: "normal" }]} />
            </Row>
            <Row label="参考生视频的加速" hint="INT8 量化可能影响画面细节和种子复现">
              <Segmented value={d.attention} onChange={(v) => save({ defaults: { ...d, attention: v } })} options={[{ value: "int8", label: "INT8" }, { value: "int8_sparse", label: "INT8+稀疏" }, { value: "dense", label: "关闭" }]} />
            </Row>
            <Row label="文生 / 图生视频的加速" hint="启用前请确认模型支持 INT8 量化">
              <Segmented value={d.attention_t2v} onChange={(v) => save({ defaults: { ...d, attention_t2v: v } })} options={[{ value: "int8", label: "INT8", badge: <Badge tone="warn" className="h-[18px] px-1 text-[11px]">未实测</Badge> }, { value: "dense", label: "关闭" }]} />
            </Row>
            <Row label="种子">
              {d.seed_policy === "fixed" && <NumberField value={d.seed} onChange={(v) => save({ defaults: { ...d, seed: v } })} min={0} className="w-[136px]" />}
              <Segmented value={d.seed_policy} onChange={(v) => save({ defaults: { ...d, seed_policy: v } })} options={[{ value: "random", label: "每次随机" }, { value: "fixed", label: "固定" }]} />
            </Row>
          </Section>

          <Section id="guard" title="资源守护" desc="本地资源不足或指定应用运行时暂停派发任务，恢复后自动继续。" badge={g.enabled ? <Badge tone="ok" dot>已开启</Badge> : <Badge>已关闭</Badge>}>
            <Row label="开启资源守护">
              <Switch checked={g.enabled} onChange={(v) => save({ guard: { ...g, enabled: v } })} disabled={!local} />
            </Row>
            {meta?.local && <Advanced label="进程规则">
            <Row label="应用名单" hint="每行填写一个进程名，匹配后暂停派发任务" stack>
              <Textarea rows={5} value={games} onChange={(e) => setGames(e.target.value)} onBlur={() => save({ guard: { ...g, game_processes: games.split(/\r?\n/).map((x) => x.trim()).filter(Boolean) } })} disabled={!local} className="font-mono text-[12px]" />
            </Row>
            </Advanced>}
            <Row label="检测全屏应用" hint="识别全屏 Direct3D 应用">
              <Switch checked={g.detect_fullscreen} onChange={(v) => save({ guard: { ...g, detect_fullscreen: v } })} disabled={!local} />
            </Row>
            <Row label="检测 GPU 高负载" hint={`3D 占用超过 ${g.gpu_3d_threshold}% 并持续 20 秒`}>
              <Switch checked={g.detect_gpu_3d} onChange={(v) => save({ guard: { ...g, detect_gpu_3d: v } })} disabled={!local} />
            </Row>
            <Row label="触发时取消当前任务" hint="关闭后仅暂停派发新任务">
              <Switch checked={g.cancel_on_game} onChange={(v) => save({ guard: { ...g, cancel_on_game: v } })} disabled={!local} />
            </Row>
            <Row label="恢复等待时间">
              <NumberField value={g.cooldown_s} onChange={(v) => save({ guard: { ...g, cooldown_s: v } })} step={10} min={0} max={1800} suffix="秒" disabled={!local} />
            </Row>
            <Row label="可用提交内存下限" hint="依次设置加载模型与模型常驻时的最低可用内存">
              <NumberField value={g.min_commit_gb} onChange={(v) => save({ guard: { ...g, min_commit_gb: v } })} step={0.5} min={0} max={30} suffix="GB" disabled={!local} />
              <NumberField value={g.min_commit_warm_gb} onChange={(v) => save({ guard: { ...g, min_commit_warm_gb: v } })} step={0.5} min={0} max={30} suffix="GB" disabled={!local} />
            </Row>
            <Row label="留给 ComfyUI 的显存下限" hint="可用显存低于此值时暂停派发任务">
              <NumberField value={g.min_vram_gb} onChange={(v) => save({ guard: { ...g, min_vram_gb: v } })} step={0.5} min={0} max={10} suffix="GB" disabled={!local} />
            </Row>
            <Row label="紧急保护" hint={`可用提交内存低于这个值并持续 ${g.emergency_seconds} 秒，自动取消当前任务，降低系统失去响应的风险`}>
              <NumberField value={g.emergency_commit_gb} onChange={(v) => save({ guard: { ...g, emergency_commit_gb: v } })} step={0.25} min={0.25} max={4} suffix="GB" disabled={!local} />
              <Switch checked={g.emergency_enabled} onChange={(v) => save({ guard: { ...g, emergency_enabled: v } })} disabled={!local} />
            </Row>
            <Row label="只在这段时间跑" hint="支持跨日时间段">
              <Input type="time" className="w-[112px]" value={g.schedule.start} onChange={(e) => save({ guard: { ...g, schedule: { ...g.schedule, start: e.target.value } } })} disabled={!g.schedule.enabled || !local} />
              <span className="text-ink-4">–</span>
              <Input type="time" className="w-[112px]" value={g.schedule.end} onChange={(e) => save({ guard: { ...g, schedule: { ...g.schedule, end: e.target.value } } })} disabled={!g.schedule.enabled || !local} />
              <Switch checked={g.schedule.enabled} onChange={(v) => save({ guard: { ...g, schedule: { ...g.schedule, enabled: v } } })} disabled={!local} />
            </Row>
            <Row label="空闲多久自动释放显存" hint="设为 0 禁用自动释放">
              <NumberField value={g.free_vram_idle_min} onChange={(v) => save({ guard: { ...g, free_vram_idle_min: v } })} min={0} max={240} suffix="分钟" disabled={!local} />
            </Row>
          </Section>

          <Section id="comfy" title="ComfyUI" desc="管理本地生成引擎的连接与采样预览。">
            {meta?.local && <Advanced label="查看地址与整合包目录">
            <Row label="地址">
              <Input value={s.comfy.url} onChange={() => {}} disabled className="w-[320px] max-w-full" />
            </Row>
            <Row label="整合包目录">
              <Input value={s.comfy.root} onChange={() => {}} disabled className="w-[320px] max-w-full" />
            </Row>
            </Advanced>}
            {meta?.local && <Row label="启动参数" hint="重启引擎后生效" stack>
              <div className="flex gap-2">
                <Input value={flags} onChange={(e) => setFlags(e.target.value)} className="flex-1 font-mono" disabled={!local} />
                <Button onClick={() => save({ comfy: { ...s.comfy, flags: flags.split(/\s+/).filter(Boolean) } })} disabled={!local || flags === flagsText}>保存</Button>
              </div>
            </Row>}
            <Row label="采样时显示预览" hint="显示低分辨率首帧预览">
              <Switch checked={s.comfy.preview} onChange={(v) => save({ comfy: { ...s.comfy, preview: v } })} disabled={!local} />
            </Row>
          </Section>

          <ComputeSection />

          <Section id="library" title="视频库" desc="只读索引指定目录中的 MP4 文件。仅支持将本地引擎输出目录中的文件移至回收站。">
            {meta?.local && <Advanced label="管理索引目录">
            <Row label="扫描的文件夹" stack>
              <ListEditor items={s.library.roots} onChange={(roots) => save({ library: { ...s.library, roots } })} placeholder="输入文件夹路径" />
            </Row>
            </Advanced>}
          </Section>

          <Section id="notify" title="通知">
            <Row label="桌面通知" hint="任务完成或失败时弹系统通知，需要浏览器允许">
              {typeof Notification !== "undefined" && Notification.permission !== "granted" && (
                <Button size="sm" variant="outline" onClick={() => Notification.requestPermission().then((p) => toast(p === "granted" ? "已允许通知" : "浏览器没有允许通知"))}>
                  允许通知
                </Button>
              )}
              <Switch checked={s.notify.desktop} onChange={(v) => save({ notify: { ...s.notify, desktop: v } })} />
            </Row>
            <Row label="提示音">
              <Switch checked={s.notify.sound} onChange={(v) => save({ notify: { ...s.notify, sound: v } })} />
            </Row>
            <Row label="标题栏显示进度" hint="浏览器标签页的标题和图标显示当前任务的百分比">
              <Switch checked={s.notify.title_progress} onChange={(v) => save({ notify: { ...s.notify, title_progress: v } })} />
            </Row>
          </Section>

          <LanSection s={s} save={save} />

          <Section id="ui" title="外观">
            <Row label="动效">
              <Segmented value={s.ui.motion as "full" | "reduced"} onChange={(v) => save({ ui: { ...s.ui, motion: v } })} options={[{ value: "full", label: "完整" }, { value: "reduced", label: "减少" }]} />
            </Row>
            <Row label="密度">
              <Segmented value={s.ui.density as "comfortable" | "compact"} onChange={(v) => save({ ui: { ...s.ui, density: v } })} options={[{ value: "comfortable", label: "舒适" }, { value: "compact", label: "紧凑" }]} />
            </Row>
          </Section>

          {meta?.local && meta.paths?.data && (
            <div className="flex items-start justify-between gap-4 px-1 text-[12px] text-ink-4">
              <details className="min-w-0"><summary className="cursor-pointer">数据目录</summary>
                <code className="select-all break-all text-ink-3">{meta.paths.data}</code>
              </details>
              <span className="num shrink-0">v{meta.version}</span>
            </div>
          )}
        </div>
      </div>
    </Page>
  );
}
