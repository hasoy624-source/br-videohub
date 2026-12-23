"""Video API lane: preserve the director's own SQLite jobs, assets and video registration."""
import uuid
from .custom import JsonVideo, DEFAULT, validate_base, check_config, catalog
import asyncio, base64, json, mimetypes, shutil
from pathlib import Path
from fastapi import HTTPException
from ..db import dumps, loads, now_ms
from ..graphs.canvas import ASPECTS
from ..graphs.build import BuildError, normalize
from .aishow import Aishow
from .base import Submission, ProviderError
from .catalog import price, route_sizes
from .secrets import Secrets

FAKE=Path(__file__).parent/'fake'

class Video:
    def __init__(self,ctx):
        self.ctx=ctx
        self.keys=Secrets(ctx.paths.data/'video-keys.json')
        self.cache=ctx.paths.data/'video-profiles.json'
        self.lock=asyncio.Lock()
        self.profiles={}
        self.active=''
        self.models=[]
        self.balance=None
        self.choice={}
        self.revision=uuid.uuid4().hex
        if ctx.demo:
            entries=json.loads((FAKE/'aishow_models.json').read_text('utf8'))['models']['video']
            self.models=[Aishow.normalize(x,i) for i,x in enumerate(entries)]
        elif self.cache.exists():
            saved=json.loads(self.cache.read_text('utf8'))
            self.profiles=saved['profiles']
            self.activate(saved.get('active',''))
        ctx.db.x('CREATE TABLE IF NOT EXISTS api_cost (jid TEXT PRIMARY KEY, amount REAL, refunded INTEGER, stamp INTEGER)')

    @property
    def profile(self):return self.profiles.get(self.active,{})

    @property
    def name(self):return self.profile.get('name','视频 API')

    def activate(self,pid):
        self.active=pid if pid in self.profiles else ''
        self.choice={}
        self.revision=uuid.uuid4().hex
        self.models=self.profile.get('models',[]) if self.active and self.keys.get(self.active) else []
        if self.models and self.profile.get('protocol')=='json':
            self.models=catalog(self.profile)
        self.balance=self.profile.get('balance')

    def info(self,local=True):
        profiles=[{k:v for k,v in p.items() if k not in ('models','balance')} for p in self.profiles.values()] if local else []
        return dict(demo=self.ctx.demo,models=self.models,balance=self.balance if local else None,
                    hint=self.keys.hint(self.active) if local else None,choice=self.choice,profiles=profiles,
                    active=self.active,name=self.name,protocol=self.profile.get('protocol'),template=DEFAULT)

    async def connect(self,d):
        if self.ctx.demo: raise HTTPException(400,'请使用正式版配置接口')
        async with self.lock:
            if self.ctx.db.val("SELECT count(*) FROM jobs WHERE backend='video-api' AND state NOT IN ('succeeded','failed','lost','cancelled')"):
                raise HTTPException(409,'请等接口队列结束后再更换或刷新')
            pid=str(d.get('id') or '')
            old=self.profiles.get(pid)
            profiles=self.profiles.copy()
            action=d.get('action','save')
            if pid and not old: raise HTTPException(400,'接口配置已删除，请刷新')
            remove=None
            if action=='delete':
                if not old:raise HTTPException(400,'请选择接口')
                profiles.pop(pid)
                remove=pid
                pid='' if pid==self.active else self.active
            elif action=='switch':
                if not old or not self.keys.get(pid):raise HTTPException(400,'密钥不可用，请重新填写')
            elif action=='save':
                try:
                    name=str(d.get('name') or '').strip()
                    protocol=d.get('protocol')
                    if not 1<=len(name)<=40 or protocol not in ('native','json'):raise ValueError('请选择协议并填写服务商名称')
                    base=validate_base(str(d.get('base') or ''))
                    if any(x['name']==name and x['id']!=pid for x in profiles.values()):raise ValueError('名称已存在，请使用其他名称')
                    if old and (base!=old['base'] or protocol!=old['protocol']):raise ValueError('更换地址或协议请新建接口并单独填写密钥')
                    key=str(d.get('key') or (self.keys.get(pid) if pid else '') or '').strip()
                    if not key or not key.isascii() or not key.isprintable() or ' ' in key:raise ValueError('请填写 API Key，不要加 Bearer 前缀')
                    pid=pid or uuid.uuid4().hex
                    p=dict(name=name,protocol=protocol,base=base,id=pid,balance=None)
                    if protocol=='native':
                        a=Aishow(base,key)
                        try:
                            p['balance']=(await a.account()).balance
                            p['models']=await a.models()
                        finally:await a.close()
                        if not p['models']: raise ValueError('未同步到可用模型')
                    else:
                        p['config']=check_config(d.get('config',{}))
                        codes=d.get('codes')
                        if not isinstance(codes,list) or not 1<=len(codes)<=200 or not all(isinstance(x,str) and 0<len(x.strip())<=150 for x in codes):
                            raise ValueError('请填写模型 ID')
                        p['codes']=list(dict.fromkeys(x.strip() for x in codes))
                        p['models']=catalog(p)
                    if len(key)>=6 and key in dumps(p):raise ValueError('密钥不能出现在地址、名称或模板中')
                    if d.get('key'):self.keys.set(pid,key)
                    profiles[pid]=p
                except ProviderError as ex:raise HTTPException(400,ex.title)
                except ValueError as ex:raise HTTPException(400,str(ex))
                except (KeyError,TypeError,AttributeError):raise HTTPException(400,'响应与所选协议不匹配')
            else:raise HTTPException(400,'未知操作')
            tmp=self.cache.with_suffix('.tmp')
            tmp.write_text(dumps(dict(profiles=profiles,active=pid)),'utf8')
            tmp.replace(self.cache)
            if remove:self.keys.clear(remove)
            self.profiles=profiles
            self.activate(pid)
            self.ctx.compute.publish(force=True)
            return self.info()

    def client(self,s):
        pid=s['video_api'].get('profile')
        p=self.profiles.get(pid)
        key=self.keys.get(pid) if p else None
        if not key:raise ProviderError('no_key','原接口密钥不可用，未改用其他接口')
        return JsonVideo(p,key) if p['protocol']=='json' else Aishow(p['base'],key)


    def selection(self,opt):
        m=next((x for x in self.models if x['code']==opt.get('model')),None) if opt else next(iter(self.models),None)
        if not m: raise BuildError('模型已下架，请重新选择')
        i=opt.get('route',0)
        if type(i)!=int or not 0<=i<len(m['routes']): raise BuildError('线路不存在')
        r=m['routes'][i]
        if 'channel' in opt and opt['channel']!=r['id']: raise BuildError('模型线路已变化，请重新选择')
        sizes=route_sizes(m,r)
        res=opt.get('resolution') or next(iter(sizes),None)
        if res is not None and res not in sizes:
            raise BuildError('当前线路不支持该分辨率，请重新选择清晰度')
        return m,i,r,res

    def prepare(self,spec):
        if self.lock.locked(): raise BuildError('正在同步接口，请稍后再试')
        if not self.models: raise BuildError('先在设置 → 算力中连接视频 API')
        opt=spec.get('video_api') or self.choice
        if opt.get('profile',self.active)!=self.active:raise BuildError('原任务来自其他接口，请先切回原服务商')
        m,i,r,res = self.selection(opt)
        s=normalize({**spec,'seconds':10,'aspect':'16:9 (Widescreen)'})
        if not 0<len(s['prompt'])<=m['prompt_limit']: raise BuildError('请检查提示词长度')
        durations=sorted(map(int,r['prices']))
        wanted=float(spec.get('seconds') or 10)
        sec=opt.get('duration') if spec.get('video_api') else None
        if not sec and durations: sec=next((v for v in durations if v>=wanted),durations[-1])
        if durations and sec not in durations: raise BuildError('当前线路不支持该时长')
        if not durations: sec=None
        ratio=opt.get('ratio') if spec.get('video_api') else str(spec.get('aspect') or '16:9').split()[0]
        ratios = r.get('ratios', m['ratios'])
        if not ratios:
            ratio=None
        elif ratio not in ratios:
            if spec.get('video_api') and ratio: raise BuildError('当前线路不支持该画幅')
            ratio=ratios[0]
        counts={'images':0,'videos':0,'audios':0}
        refs=[]
        total=vs=au=0
        for ref in spec.get('refs',[]):
            a=self.ctx.assets.row(ref.get('asset_id',''))
            if not a: raise BuildError('参考素材已删除')
            k=a['kind']+'s'
            counts[k]+=1
            total+=self.ctx.assets.path_of(a).stat().st_size
            if k=='videos': vs+=a.get('duration') or 0
            if k=='audios': au+=a.get('duration') or 0
            refs.append(dict(asset_id=a['id'],kind=a['kind']))
        if total>64*1024**2: raise BuildError('单条任务参考素材总计不能超过 64 MB')
        for k,label in zip(counts,['图片','视频','音频']):
            cap=r.get('max_'+k,m['max_'+k])
            if not m['needs'].get(k,0)<=counts[k]<=cap: raise BuildError(f'{label}需要 {m["needs"].get(k,0)} 至 {cap} 个')
        quote=price(m,r,sec,vs,au)
        s.update(seconds=sec or vs or au or wanted,aspect=next((a for a in ASPECTS if a.split()[0]==ratio),ratio or s['aspect']),refs=refs,
                 video_api=dict(profile=self.active,provider=self.name,model=m['code'],title=m['title'],route=i,channel=r['id'],resolution=res,ratio=ratio,
                                duration=sec,amount=quote['amount'],how=quote['how']))
        return s,[]

    def submission(self,s):
        o=s['video_api']
        req=Submission(o['model'],s['prompt'],o['channel'],o['duration'],o['ratio'],o['resolution'])
        for ref in s['refs']:
            a=self.ctx.assets.row(ref['asset_id'])
            p=self.ctx.assets.path_of(a)
            mime=mimetypes.guess_type(str(p))[0] or a.get('mime')
            if not mime or not mime.startswith(a['kind']+'/'): raise BuildError('参考素材格式不支持')
            getattr(req,a['kind']+'s').append('data:'+mime+';base64,'+base64.b64encode(p.read_bytes()).decode())
        return req

    def start(self,r):
        e=self.ctx.engine
        if r['state']=='queued':
            r=e._update(r['id'],state='submitting',started_at=now_ms())
            fresh=True
        else: fresh=False
        self.ctx.spawn(self.run(r,fresh),'api-'+r['id'])

    async def run(self,r,fresh):
        jid=r['id']
        e=self.ctx.engine
        dest=self.ctx.paths.data/'cloud'/'video-api'/(jid+'.mp4')
        rid=r.get('prompt_id')
        api=None
        s=loads(r['spec_json'],{})
        def charge(amount,refunded=False):
            if amount is not None:
                self.ctx.db.x('INSERT OR REPLACE INTO api_cost VALUES(?,?,?,?)',(jid,amount,int(refunded),now_ms()))
            elif refunded:
                self.ctx.db.x('UPDATE api_cost SET refunded=1 WHERE jid=?',(jid,))
        try:
            dest.parent.mkdir(parents=True,exist_ok=True)
            if self.ctx.demo:
                e._update(jid,state='running',submitted_at=now_ms(),prompt_id='demo-'+jid)
                await asyncio.sleep(3)
                shutil.copyfile(FAKE/'demo.mp4',dest)
                charge(0)
            else:
                api=self.client(s)
                if fresh:
                    req=await asyncio.to_thread(self.submission,s)
                    out=await api.submit(req)
                    del req
                    rid=out.remote_id
                    e._update(jid,state='submitted',prompt_id=rid,submitted_at=now_ms())
                    self.balance=out.balance
                    charge(out.cost)
                if not rid: raise ProviderError('unknown','提交中断，请先到平台核对账单，未自动重发',charged=None)
                tries=0
                while True:
                    await asyncio.sleep(6)
                    try:
                        t=await api.task(rid)
                        charge(t.cost,t.refunded)
                        if t.status=='failed':
                            e._terminal(jid,'failed',dict(kind='provider',title='生成失败'+(' · 已退款' if t.refunded else ''),message=t.error or '请查看平台记录'))
                            return
                        if t.status=='success':
                            e._update(jid,state='finalizing')
                            await api.download(rid,t.result_url,dest)
                            break
                        if t.status=='running' and e.job(jid)['state']!='running': e._update(jid,state='running')
                        tries=0
                    except ProviderError as ex:
                        tries+=1
                        if tries>=5 or ex.kind in ('gone','auth','invalid'): raise
                        await asyncio.sleep(ex.retry_after or tries*5)
            e._update(jid,state='finalizing')
            await e.finalize(jid,path=dest)
        except Exception as ex:
            title=ex.title if isinstance(ex,ProviderError) else '接口任务中断'
            unclear=not isinstance(ex,ProviderError) or ex.charged is None
            e._terminal(jid,'failed',dict(kind='api_fetch' if rid else 'api_unknown' if unclear else 'api_error',title=title,
                    message=f'任务号 {rid}，重新排队只取回本任务，不重复付费' if rid else '请核对平台记录，勿重复提交'))
        finally:
            if api: await api.close()
