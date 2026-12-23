"""Configurable asynchronous video protocol. Only JSON data, no executable templates."""
import re
from urllib.parse import urlsplit, quote
import httpx
from .aishow import Aishow, _STATUS
from .base import ProviderError, Submitted, TaskState

DEFAULT = {
    'submit':'/v1/videos','poll':'/v1/videos/{id}','content':'/v1/videos/{id}/content',
    'auth':'Bearer','id':'id','status':'status','result':'url','error':'error.message',
    'model_options':{},
    'durations':[5,10],'ratios':['16:9','9:16'],'resolutions':['720p','1080p'],
    'body':{'model':'$model','prompt':'$prompt','duration':'$duration','aspect_ratio':'$ratio','resolution':'$resolution'}
}

def validate_base(base):
    base=base.strip().rstrip('/')
    p=urlsplit(base)
    if (p.scheme!='https' or not p.hostname or p.username is not None or p.password is not None
        or p.query or p.fragment or '\\' in base or any(c.isspace() for c in base) or p.port==0
        or not re.fullmatch(r'https://[A-Za-z0-9.-]+(:\d+)?(/[A-Za-z0-9_./~-]*)?',base)
        or '..' in base):
        raise ValueError('请填完整 HTTPS 服务地址，不能包含登录信息、参数或密钥')
    return base

def check_config(cfg):
    if not isinstance(cfg,dict) or set(cfg)-set(DEFAULT):raise ValueError('请核对 JSON 模板字段')
    c={**DEFAULT,**cfg}
    for k in ('submit','poll','content'):
        path=c[k]
        if k=='content' and not path:continue
        if not isinstance(path,str) or not re.fullmatch(r'/[A-Za-z0-9_.~-][A-Za-z0-9_./~?=&{}-]*',path) or '..' in path:
            raise ValueError('接口路径应以单个 / 开头，不要在路径中放密钥')
        if k!='submit' and '{id}' not in path:raise ValueError('查询和下载路径需要 {id}')
    if c['auth'] not in ('Bearer','X-API-Key'):raise ValueError('仅支持 Bearer 或 X-API-Key')
    for k in ('id','status','result','error'):
        if not isinstance(c[k],str) or not re.fullmatch(r'[\w.-]+',c[k]):raise ValueError('返回字段使用点分路径')
    _validate_options(c)
    if not isinstance(c['model_options'],dict):
        raise ValueError('model_options 需要按模型 ID 填写')
    for code,opts in c['model_options'].items():
        if not code or not isinstance(opts,dict) or set(opts)-{'resolutions','ratios','durations'}:
            raise ValueError('每个模型只允许设置 resolutions、ratios 和 durations')
        _validate_options({**c,**opts})
    if not isinstance(c['body'],dict) or '$prompt' not in str(c['body']):raise ValueError('请求体需要 $prompt')
    if re.search(r"(?i)'(?:authorization|api[_-]?key|token|secret|password)' *:",str(c['body'])):raise ValueError('密钥只填在密码框')
    return c

def _validate_options(c):
    for k,pat in (('ratios',r'\d+:\d+'),('resolutions',r'[\w.-]+')):
        if not isinstance(c[k],list) or (not c[k] and k=='ratios') or not all(isinstance(x,str) and re.fullmatch(pat,x) for x in c[k]):
            raise ValueError('检查画幅与分辨率列表')
    if not isinstance(c['durations'],list) or not c['durations'] or not all(type(x)==int and 1<=x<=3600 for x in c['durations']):
        raise ValueError('时长列表需要正整数秒数')

def field(d,path):
    for key in path.split('.'):
        if isinstance(d,dict):d=d.get(key)
        elif isinstance(d,list) and key.isdecimal() and int(key)<len(d):d=d[int(key)]
        else:return None
    return d

def expand(obj,values):
    if isinstance(obj,dict):
        return {k:v for k,x in obj.items() if (v:=expand(x,values)) is not None and v!=[]}
    if isinstance(obj,list):return [expand(x,values) for x in obj]
    return values.get(obj,obj) if isinstance(obj,str) else obj

def catalog(p):
    base=p['config']
    overrides=base.get('model_options',{})
    if set(overrides)-set(p['codes']):
        raise ValueError('model_options 中有未填写的模型 ID')
    out=[]
    def uses(obj, token):
        if isinstance(obj, dict):return any(uses(x,token) for x in obj.values())
        if isinstance(obj,list):return any(uses(x,token) for x in obj)
        return obj==token
    for code in p['codes']:
        c={**base,**overrides.get(code,{})}
        limits={f'max_{k}':(n if "'$"+k+"'" in str(c['body']) else 0) for k,n in [('images',50),('videos',10),('audios',10)]}
        if "'$image'" in str(c['body']):limits['max_images']=1
        times=c['durations'] if uses(c['body'],'$duration') else []
        ratios=list(dict.fromkeys(c['ratios'])) if uses(c['body'],'$ratio') else []
        sizes=list(dict.fromkeys(c['resolutions'])) if uses(c['body'],'$resolution') else []
        r=dict(id=None,name=p['name'],resolution=None,prices={str(x):None for x in times},per_second=None)
        out.append(dict(code=code,title=code,ratios=ratios,resolutions=sizes,routes=[r],
                        intro='手动配置的接口，费用以服务商为准。',prompt_limit=20000,needs={},billing='clip',**limits))
    return out

class JsonVideo(Aishow):
    def __init__(self,p,key):
        super().__init__(p['base'],key)
        self.c=p['config']
        if self.c['auth']=='X-API-Key':
            self.http.headers.pop('Authorization',None)
            self.http.headers['X-API-Key']=key

    def url(self,k,rid):
        return self.base+self.c[k].replace('{id}',quote(rid,safe=''))

    async def submit(self,s):
        values={'$model':s.model,'$prompt':s.prompt,'$duration':s.seconds,'$ratio':s.ratio,
                '$resolution':s.resolution,'$images':s.images,'$image':next(iter(s.images),None),
                '$audios':s.audios,'$videos':s.videos}
        d=await self._call('POST',self.c['submit'],json=expand(self.c['body'],values),spends=True,timeout=httpx.Timeout(300))
        rid=field(d,self.c['id'])
        if type(rid) not in (int,str) or not str(rid).strip() or str(rid) in ('.','..'):
            raise ProviderError('unknown','未识别任务号，请检查字段并核账',charged=None)
        return Submitted(str(rid),'queued',None,None)

    async def task(self,remote_id):
        d=await self._call('GET',self.url('poll',remote_id))
        status=str(field(d,self.c['status'])).lower()
        st=_STATUS.get(status) or {'finished':'success','ready':'success','created':'queued','submitted':'queued','generating':'running'}.get(status)
        if not st:raise ProviderError('invalid','未识别任务状态，检查 status 字段')
        return TaskState(st,result_url=field(d,self.c['result']),error='服务商报告失败' if field(d,self.c['error']) else None)

    async def download(self,remote_id,url,dest):
        if isinstance(url,str) and url.startswith('https://'):
            # Presigned links never receive credentials, even on the same domain.
            return await self._fetch(url,dest,auth=False)
        if not self.c['content']:raise ProviderError('invalid','未找到成片链接，请核对 result 字段')
        return await self._fetch(self.url('content',remote_id),dest,auth=True)
