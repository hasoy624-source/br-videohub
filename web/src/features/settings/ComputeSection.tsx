import {gpuShort,machineState,setDefaultMachine,useCompute} from "@/lib/compute";
import {useMeta} from "@/lib/meta";

import {Select} from "@/components/ui/controls";
import {Badge,Skeleton,StatusDot} from "@/components/ui/feedback";
import {Row,Section} from "./parts";
import {ProfileForm} from "./ProfileForm";
import {useCatalog} from "../create/ApiChip";
export function ComputeSection(){
  const q=useCatalog();
  const snap = useCompute();
  const meta = useMeta().data;
  const local = meta?.local ?? false;
  if (!snap)
    return (
      <Section id="compute" title="算力">
        <Skeleton className="h-24" />
      </Section>
    );
  const here = snap.backends.find((b) => b.kind === "local");
  return (
    <Section
      id="compute"
      title="算力"
      badge={q.data?.profiles.length ? <Badge tone="info">{q.data.profiles.length} 个接口</Badge> : undefined}
      desc="本机 ComfyUI 与第三方视频 API 可以同时排队。模型和线路在创作栏选择，项目批量生成沿用所选线路，时长匹配可用档位。"
    >
      <Row label="创作栏默认用" hint="项目里批量生成、审片「同参数再来」也用它；在创作栏也能随时切换">
        <Select
          value={snap.default}
          onChange={(v) => setDefaultMachine(v)}
          className="w-[200px]"
          options={snap.backends.map((b) => ({ value: b.id, label: b.name, hint: machineState(b).short }))}
        />
      </Row>
      {here && (
        <Row label="本机" hint={[gpuShort(here), "ComfyUI "+machineState(here).text+"。启动参数在上面的「ComfyUI」一节"].filter(Boolean).join(" · ")}>
          <StatusDot tone={machineState(here).tone} />
        </Row>
      )}
      {q.data?.demo || !local ? (
        <Row label="第三方视频 API" hint={q.data?.demo ? "演示模式 · 不调用真实接口" : "请在本机管理接口"}>
          <StatusDot tone={q.data?.models.length ? "ok" : "neutral"} />
        </Row>
      ) : q.data ? (
        <ProfileForm data={q.data} refresh={async()=>{await q.refetch()}} />
      ) : q.isError ? (
        <Row label="接口配置加载失败"><button className="text-sm text-lime" onClick={()=>q.refetch()}>重试</button></Row>
      ) : <Skeleton className="h-24" />}
    </Section>
  );
}
