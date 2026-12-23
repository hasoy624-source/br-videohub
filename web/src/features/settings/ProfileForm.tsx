import {Cloud, Plus, Settings2, Trash2, PlugZap} from "lucide-react";
import {Dialog} from "@/components/ui/overlay";
import {confirm} from "@/components/ui/confirm";
import {StatusDot} from "@/components/ui/feedback";
import {Row} from "./parts";
import {useState} from "react";
import {toast} from "sonner";
import {post} from "@/lib/api";
import {setDefaultMachine} from "@/lib/compute";
import {Button} from "@/components/ui/button";
import {Input,Select,Textarea} from "@/components/ui/controls";
import type {Catalog,Profile} from "../create/ApiChip";

export function ProfileForm({data,refresh}:{data:Catalog;refresh:()=>Promise<void>}){
 const empty:Profile={id:"",name:"",base:"",protocol:"native"};
 const initial=empty;
 const [open,setOpen]=useState(false);
 const [p,set]=useState(initial);
 const [key,secret]=useState("");
 const [codes,list]=useState(initial.codes?.join(", ")??"");
 const [cfg,edit]=useState(JSON.stringify(initial.config??data.template,null,2));
 const [busy,wait]=useState(false);
 const [error,fail]=useState("");
 const json=p.protocol==="json";

 function load(x:Profile){
   secret("");fail("");set(x);list(x.codes?.join(", ")??"");
   edit(JSON.stringify(x.config??data.template,null,2));
 }
 function show(x:Profile) {
   load(x);
   setOpen(true);
 }
 function close() {
   secret("");
   setOpen(false);
 }
 async function apply(action:string, target:Profile=p){
   if (busy) return;
   if(action==="delete" && !await confirm({
     title:"删除这个接口？", danger:true, focusCancel:true, confirmText:"删除接口",
     description:"将删除「"+target.name+"」的配置和加密密钥。历史记录保留，旧任务将无法重新取回。"
   })) return;
   wait(true);fail("");
   try{
    const payload=action==="save"?{...p,key,codes:codes.split(/[,，\n]/).map(x=>x.trim()).filter(Boolean),config:json?JSON.parse(cfg):undefined}:{id:target.id};
    const d=await post<Catalog>("/api/compute/video",{...payload,action});
    await refresh();
    close();
    if(action!=="delete")await setDefaultMachine("video-api");
    else if(target.id===data.active)await setDefaultMachine("local");
    toast.success(action==="delete"?"已删除接口":d.protocol==="json"?"配置已保存，尚未验证真实出片":"已选择 "+d.name+" · "+d.models.length+" 个模型");
   }catch(e){
     const msg=e instanceof SyntaxError?"JSON 格式错误，请核对引号和逗号":(e as Error).message;
     if(open) fail(msg); else toast.error(msg);
   }
   finally{secret("");wait(false)}
 }
 return <>
  {data.profiles.map(x=>{
    const active=x.id===data.active;
    return <div key={x.id} className="border-t border-edge py-4">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <div className="flex min-w-0 items-center gap-2.5">
          <span className="flex size-8 shrink-0 items-center justify-center rounded-[10px] bg-info-soft text-info"><Cloud className="size-4"/></span>
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <span className="truncate text-[14px] font-medium text-ink">{x.name}</span>
              <StatusDot tone={active && data.models.length ? "ok" : "neutral"}/>
              <span className="shrink-0 text-[12px] text-ink-3">{active ? (data.models.length ? "当前接口":"待配置") : "已保存"}</span>
            </div>
            <div className="num truncate text-[12px] text-ink-4">
              {x.protocol==="json"?"自定义 · 异步 JSON":"模型目录自动同步"}
              {active && " · "+data.models.length+" 个模型"}
              {active && data.balance!=null && " · 同步时余额 "+data.balance+" 积分"}
            </div>
          </div>
        </div>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          {!active && <Button size="sm" disabled={busy} icon={<PlugZap className="size-3.5"/>} onClick={()=>apply("switch",x)}>切换并使用</Button>}
          <Button size="sm" variant="outline" disabled={busy} icon={<Settings2 className="size-3.5"/>} onClick={()=>show(x)}>配置</Button>
          <Button size="sm" variant="ghost" disabled={busy} aria-label={"删除接口 "+x.name} onClick={()=>apply("delete",x)}><Trash2 className="size-3.5"/></Button>
        </div>
      </div>
    </div>;
  })}
  <Row label={data.profiles.length?"再添加一个接口":"接入第三方视频 API"} hint="支持自动同步模型目录，也可以按服务商文档配置异步 JSON 接口。">
    <Button disabled={busy} icon={<Plus className="size-4"/>} onClick={()=>show(empty)}>添加接口</Button>
  </Row>
  <Dialog open={open} onOpenChange={v=>{if(!v&&!busy)close()}} width={560}
    title={p.id?"配置视频 API":"添加视频 API"}
    description="密钥仅保存在当前 Windows 账户中。生成时会将提示词和参考素材发送给选定的服务商。"
    footer={<>
      <Button variant="ghost" disabled={busy} onClick={close}>取消</Button>
      <Button variant="primary" loading={busy} disabled={busy||!p.base.trim()||!p.name.trim()||(!key.trim()&&!p.id)||(json&&!codes.trim())} onClick={()=>apply("save")}>{json?"保存并使用":"连接、同步并使用"}</Button>
    </>}>
   <fieldset disabled={busy} className="flex min-w-0 flex-col gap-4 text-[13px] text-ink-2">
    {!p.id && <div className="flex flex-wrap items-center gap-2">
   <span className="text-ink-4">快速填入</span>
   <Button size="sm" variant="secondary" onClick={()=>load({...empty,name:"AIShow",base:"https://www.aishow.uno"})}>AIShow 模板</Button>
   <Button size="sm" variant="ghost" onClick={()=>load({...empty,protocol:"json"})}>自定义 JSON</Button>
    </div>}
  <div className="grid gap-3 sm:grid-cols-2">
   <label className="grid gap-1">服务商名称<Input value={p.name} placeholder="例如：视频服务 A" maxLength={40} onChange={e=>set({...p,name:e.target.value})}/></label>
   <div className="grid gap-1">接口协议
   {p.id?<Input disabled value={json?"自定义 · 异步 JSON":"模型目录自动同步"}/>:<Select className="w-full" value={p.protocol} onChange={v=>{secret("");set({...p,protocol:v as Profile["protocol"]})}}
   options={[{value:"native",label:"模型目录自动同步"},{value:"json",label:"自定义 · 异步 JSON"}]}/>}</div>
  </div>
  <label className="grid gap-1">服务地址 · Base URL<Input value={p.base} disabled={!!p.id} placeholder="https://api.example.com" onChange={e=>{secret("");set({...p,base:e.target.value})}}/></label>
  <label className="grid gap-1">API Key<Input type="password" autoComplete="new-password" value={key} onChange={e=>secret(e.target.value)} placeholder={p.id?"留空沿用该接口已保存的密钥":"只填写密钥，不含 Bearer 前缀"}/></label>
  {json?<><label className="grid gap-1">模型 ID · 多个用逗号分隔<Input value={codes} onChange={e=>list(e.target.value)} placeholder="video-1, video-2"/></label>
    <details><summary className="cursor-pointer text-lime">请求和响应映射 · 按服务商文档修改</summary>
      <p className="my-2 text-xs leading-5 text-ink-3">POST 提交，GET 轮询。字段路径可用 data.id、data.videos.0.url。auth 支持 Bearer 或 X-API-Key。body 支持 $prompt、$model、$duration、$resolution、$ratio、$image、$images、$videos、$audios；素材为 Base64 Data URI。不要把密钥写在模板中。</p>
      <p className="my-2 text-xs leading-5 text-ink-3">按服务商文档填写可选档位。多个模型可分别覆盖，例如：</p>
      <code className="mb-2 block break-all text-xs text-ink-2">{'"model_options": {"video-1": {"resolutions":["720p","1080p"],"durations":[5,10],"ratios":["16:9","9:16"]}}'}</code>
      <Textarea className="min-h-[285px] font-mono text-xs" spellCheck={false} value={cfg} onChange={e=>edit(e.target.value)}/>
    </details>
    <span className="text-xs text-ink-4">保存仅校验模板，不发送生成请求。需要服务商支持异步 JSON 协议。</span></>:
    <span className="text-xs text-ink-4">连接时只查询余额与模型目录。请先确认上方地址为服务商官方接口。</span>}
  {error&&<p role="alert" className="text-bad">{error}</p>}
   </fieldset>
  </Dialog>
 </>;
}
