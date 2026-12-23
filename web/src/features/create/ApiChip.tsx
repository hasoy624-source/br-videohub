import {useMutation,useQuery,useQueryClient} from "@tanstack/react-query";
import {useState} from "react";
import {get,put} from "@/lib/api";
import {Chip, Group, Cells, Cell, RatioIcon, Dot} from "./ParamPills";
import {Popover, Tooltip} from "@/components/ui/overlay";
import {Select} from "@/components/ui/controls";
import {toast} from "sonner";
import {useNavigate} from "react-router";
import {Cloud, Coins, CloudOff} from "lucide-react";

type Route={default?:boolean;ratios?:string[];resolutions?:string[];id:string|null;name:string;prices:Record<string,number|null>;resolution:string|null;per_second:number|null;max_images?:number;max_audios?:number;max_videos?:number};
type Model={prompt_limit?:number;ratios_inferred?:boolean;code:string;title:string;intro:string;routes:Route[];ratios:string[];resolutions:string[];max_images:number;max_audios:number;max_videos:number;needs?:Record<string,number>;bills_input_video:boolean};
type Choice={channel?:string|null;profile?:string;model?:string;route?:number;resolution?:string;ratio?:string;duration?:number};
export type Profile={id:string;name:string;base:string;protocol:"native"|"json";config?:object;codes?:string[]};
export type Catalog={active:string;profiles:Profile[];name:string;protocol:string;template:object;models:Model[];hint:string|null;balance:number|null;demo:boolean;choice:Choice};
export function useCatalog(enabled=true){
 return useQuery({queryKey:["video-api"],queryFn:()=>get<Catalog>("/api/compute/video"),enabled,retry:false});
}
// The provider's route index is part of the wire format. Never renumber filtered routes.
function sizes(m:Model, r:Route) {
  return r.resolutions ?? (r.resolution ? [r.resolution] : m.resolutions);
}
function qualities(m:Model) {
  const advertised = new Set(m.routes.flatMap(r=>sizes(m,r)));
  return [...new Set([...m.resolutions.filter(x=>advertised.has(x)), ...advertised])];
}
function qualityName(q:string) {
  return /^\d+[pk]$/i.test(q) ? q.toUpperCase() : q;
}

function resolve(m:Model, x:Choice, seconds:number, aspect:string) {
  const fits = m.routes.map((r,i)=>({r,i})).filter(({r})=>!x.resolution || sizes(m,r).includes(x.resolution));
  const candidates = fits.length ? fits : m.routes.map((r,i)=>({r,i}));
  const ranked = candidates.map(({r,i})=>{
    const time = x.duration!=null && String(x.duration) in r.prices;
    const ratio = x.ratio && (r.ratios??m.ratios).includes(x.ratio);
    const score = (time?8:0) + (ratio?4:0) + (r.default?2:0) + (r.name?.includes("推荐")?1:0);
    return {r,i,score};
  });
  const match = ranked.find(({i,r})=>i===x.route && (x.channel===undefined || r.id===x.channel))
    ?? ranked.sort((a,b)=>b.score-a.score)[0];
  if (!match) return;
  const {r,i} = match;
  const available = sizes(m,r);
  const resolution = x.resolution && available.includes(x.resolution) ? x.resolution : available[0];
  const ratios = r.ratios ?? m.ratios;
  const preferred = x.ratio || aspect.split(" ")[0];
  const ratio = ratios.includes(preferred) ? preferred : ratios[0];
  const ds = Object.keys(r.prices).map(Number).sort((a,b)=>a-b);
  const duration = ds.find(t=>t>=(x.duration??seconds)) ?? ds.at(-1);
  return {r,ratios,ds,spec:{model:m.code,route:i,channel:r.id,ratio,duration,resolution}};
}

export function useVideo(on:boolean,seconds:number,aspect:string,count:number) {
  const {data} = useCatalog(on);
  const [choice,set] = useState<Choice|null>(null);
  const qc = useQueryClient();
  const sync = useMutation({
    scope:{id:"director-video-selection"},
    mutationFn:(x:Choice)=>put("/api/compute/video",x),
    onSuccess:(_,x)=>qc.setQueryData<Catalog>(["video-api"],old=>old?.active===x.profile&&old ? {...old,choice:x}:old),
    onError:(e)=>toast.error("项目默认线路未更新："+e.message)
  });
  const options = (choice?.profile===data?.active?choice:null) ?? data?.choice ?? {};
  const m = data?.models.find(x=>x.code===options.model) ?? data?.models[0];
  const pick = m && resolve(m,options,seconds,aspect);
  const r = pick?.r;
  const spec:Choice = {...pick?.spec,profile:data?.active};
  const amount = spec.duration ? r?.prices[String(spec.duration)] : undefined;
  const label = data?.protocol==="json" ? "按平台计费"
    : amount!=null ? Number((amount*count).toFixed(3))+" 积分"+(m?.bills_input_video?" + 素材":"")
    : r?.per_second!=null ? r.per_second+" 积分/素材秒" : "按平台计费";
  function change(x:Choice) {
    const model=data?.models.find(a=>a.code===x.model);
    if (!model || !data) return;
    const next=resolve(model,x,seconds,aspect);
    if (!next) return;
    const selected={...next.spec,profile:data.active};
    set(selected);
    sync.mutate(selected);
  }
  return {data,spec,m,r,ds:pick?.ds??[],ratios:pick?.ratios??[],label,change};
}
type VideoOptions = ReturnType<typeof useVideo>;

function Ratio({value, size}: {value?: string; size: number}) {
  const [w,h] = (value ?? "").split(":").map(Number);
  return w > 0 && h > 0 ? <RatioIcon w={w} h={h} size={size} /> : <Cloud className="size-4" />;
}

export function ApiChip({v}: {v: VideoOptions}) {
  const nav = useNavigate();
  const {m,r,data,spec,ds,ratios,change} = v;
  if (!m || !r || !data) return <Chip icon={<Cloud />} onClick={() => nav("/settings#s-compute")}>连接视频 API</Chip>;
  const resolutions = qualities(m);
  const routes = m.routes.map((line,i)=>({line,i})).filter(({line})=>
    spec.resolution ? sizes(m,line).includes(spec.resolution) : !sizes(m,line).length);
  const compact = (label:string) => <span className="block max-w-[min(248px,49vw)] truncate text-left [[role=option]_&]:whitespace-normal [[role=option]_&]:break-words" title={label}>{label}</span>;
  return (
    <Popover align="start" className="w-[376px] max-w-[calc(100vw-24px)] max-h-[var(--radix-popover-content-available-height)] overflow-y-auto p-4"
      trigger={
        <Chip icon={<Ratio value={spec.ratio} size={14}/>} aria-label="接口模型和参数" title={m.title+" · 点击切换模型、线路和参数"}>
          <span className="hidden max-w-[88px] truncate @3xl:inline">{m.title}</span>
          <span className="num">{spec.ratio??"默认画幅"}</span>
          {spec.resolution && <><Dot /><span className="num">{qualityName(spec.resolution)}</span></>}
          <Dot /><span className="num">{spec.duration ? spec.duration+" 秒" : data.protocol==="json"?"默认时长":"随素材"}</span>
        </Chip>
      }
    >
      <Group title="模型" note={data.name+" · "+data.models.length+" 个模型"}>
        <Select className="w-full" value={m.code} onChange={model=>change({model, resolution:spec.resolution, ratio:spec.ratio, duration:spec.duration})}
          options={data.models.map(x=>{
            const qs=qualities(x);
            return {value:x.code,label:compact(x.title),hint:qs.some(q=>q.toLowerCase()==="1080p")?"1080P":qs.length?qualityName(qs[qs.length-1]):undefined};
          })}/>
      </Group>
      {resolutions.length>0 && <Group title="清晰度" note={m.routes.length>1?"按清晰度匹配线路":data.protocol==="json"?"按接口配置":"按模型目录"}>
        <Cells cols={Math.min(4,resolutions.length)}>
          {resolutions.map(q=><Cell key={q} on={spec.resolution===q} onClick={()=>change({...spec,resolution:q})}>
            <span className="num font-medium">{qualityName(q)}</span>
          </Cell>)}
        </Cells>
      </Group>}
      <Group title="线路" note={(r.id?"#"+r.id+" · ":"")+routes.length+" 条可用"}>
        <Select className="w-full" value={String(spec.route)} onChange={i=>change({model:m.code,route:Number(i),resolution:spec.resolution,ratio:spec.ratio,duration:spec.duration})}
          options={routes.map(({line:x,i})=>({value:String(i),label:compact(x.name||x.resolution||"默认线路"),hint:"#"+(x.id??i+1)}))}/>
      </Group>
      {!!ratios.length && <Group title="画幅" note={m.ratios_inferred&&!r.ratios?"目录未声明，按说明或常用画幅显示":undefined}>
        <Cells cols={Math.min(8,ratios.length)}>
          {ratios.map(a=><Cell key={a} on={spec.ratio===a} onClick={()=>change({...spec,ratio:a})} className="h-[52px] flex-col gap-1.5">
            <span className="flex h-[18px] items-center"><Ratio value={a} size={18}/></span>
            <span className="num text-[11px] leading-none">{a}</span>
          </Cell>)}
        </Cells>
      </Group>}
      <Group title="时长" note={data.demo?"演示 · 固定 3 秒测试片":v.label}>
        {ds.length ? <Cells cols={Math.min(6,ds.length)}>
          {ds.map(d=><Cell key={d} on={spec.duration===d} onClick={()=>change({...spec,duration:d})}><span className="num">{d} 秒</span></Cell>)}
        </Cells> : <span className="text-xs text-ink-3">{data.protocol==="json"?"使用接口默认时长":"随参考素材时长"}</span>}
      </Group>
      <div className="mt-3 flex flex-wrap gap-x-3 gap-y-1 border-t border-edge pt-2 text-[11px] text-ink-3">
        <span>图片 ≤ {r.max_images??m.max_images}</span><span>视频 ≤ {r.max_videos??m.max_videos}</span>
        <span>音频 ≤ {r.max_audios??m.max_audios}</span>
        {m.prompt_limit && <span>提示词 ≤ {m.prompt_limit} 字</span>}
      </div>
    </Popover>
  );
}

export function ApiAdvanced({v}: {v: VideoOptions}) {
  const {data, m, r} = v;
  const nav = useNavigate();
  if(!m || !r || !data) return <Chip icon={<Cloud/>} onClick={()=>nav("/settings#s-compute")}>连接视频 API</Chip>;
  return <>
    <div className="flex items-center justify-between gap-2 text-[13px]">
      <span className="shrink-0 text-ink-3">当前模型</span>
      <span className="truncate" title={m.title}>{m.title}</span>
    </div>
    {m.intro && <div className="max-h-28 overflow-y-auto whitespace-pre-wrap break-words text-xs leading-5 text-ink-3">{m.intro}</div>}
    <div className="grid grid-cols-3 gap-1 rounded-[10px] bg-sunken p-2 text-center text-xs text-ink-2">
      {([["图片","images",r.max_images??m.max_images],["视频","videos",r.max_videos??m.max_videos],["音频","audios",r.max_audios??m.max_audios]] as const).map(([name,k,n])=>
        <div key={k}>{name} <span className="num">{n ? (m.needs?.[k]??0)+"–"+n : "不支持"}</span></div>)}
    </div>
    <div className="text-[11px] leading-relaxed text-ink-4">素材合计不超过 64 MB。模型和线路在画幅面板切换。</div>
  </>;
}

export function ApiCost({v}: {v: VideoOptions}) {
  const {data,m,r} = v;
  if (!m || !data || !r) return <span className="flex items-center gap-1 px-1 text-[13px] text-warn"><CloudOff className="size-4"/>未连接</span>;
  return <Tooltip content={<div className="flex max-w-[300px] flex-col gap-1 py-0.5">
    <div className="font-medium text-ink">{data.name} · {m.title}</div>
    <div className="text-ink-3">{r.name || "默认线路"} · {v.label}</div>
    <div className="text-[11px] text-ink-4">{data.demo?"演示不扣费，返回固定 3 秒测试片":"仅为估算，实际按平台结算"}</div>
  </div>}>
    <div className="flex h-8 shrink-0 cursor-default items-center gap-1.5 whitespace-nowrap px-1 text-[13px] text-ink-3">
      <Coins className="size-4 text-ink-4"/><span className="num">{data.demo?"演示":v.label}</span>
    </div>
  </Tooltip>;
}
