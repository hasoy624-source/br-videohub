"""Offline checks, including a second provider with a different wire format."""
import asyncio,json,httpx,pytest
from fastapi import HTTPException
from h3wb.providers.custom import JsonVideo,validate_base,check_config
from h3wb.providers.video import Video,BuildError
from h3wb.providers.base import ProviderError

def test_multi(make_ctx,tmp_path):
    async def run():
        from types import SimpleNamespace
        ctx=make_ctx()
        ctx.compute=SimpleNamespace(publish=lambda **kw:None)
        v=Video(ctx)
        def profile(name):
            return dict(protocol='json',name=name,base='https://'+name+'.invalid',codes=['clip'],
                        key='test_mock_key_2026_'+name,config={'poll':'/api/state?id={id}','id':'data.task',
                        'status':'data.status','result':'data.items.0.url','auth':'X-API-Key',
                        'body':{'text':'$prompt','model':'$model','args':{'length':'$duration','images':'$images'}}})
        a=await v.connect(profile('alpha'))
        spec,_=v.prepare({'prompt':'sunset','seconds':5})
        assert spec['video_api']['profile']==a['active']
        b=await v.connect(profile('beta'))
        assert b['active']!=a['active'] and len(b['profiles'])==2
        assert 'test_mock_key' not in json.dumps(v.info())+v.cache.read_text()+v.keys.path.read_text()
        assert not v.info(False)['profiles']
        assert Video(ctx).active==b['active']
        with pytest.raises(BuildError):v.prepare(spec)
        with pytest.raises(HTTPException):await v.connect({**profile('other'),'id':a['active'],'key':''})
        with pytest.raises(HTTPException):await v.connect({**profile('gamma'),'key':''})
        api=v.client(spec)
        assert isinstance(api,JsonVideo) and api.host=='alpha.invalid'
        calls=[]
        def mock(req):
            calls.append(req.url.path)
            if req.url.host=='cdn.invalid':
                assert 'X-API-Key' not in req.headers and 'Authorization' not in req.headers
                return httpx.Response(200,content=b'video',headers={'content-type':'video/mp4'})
            assert req.headers['X-API-Key'].endswith('_alpha')
            if req.method=='POST':
                assert json.loads(req.content)==dict(text='sunset',model='clip',args={'length':5})
                return httpx.Response(200,json={'data':{'task':'j1'}})
            assert req.url.params['id']=='j1'
            return httpx.Response(200,json={'data':{'status':'completed','items':[{'url':'https://cdn.invalid/video'}]}})
        head=api.http.headers
        await api.close()
        api.http=httpx.AsyncClient(base_url=api.base,headers=head,transport=httpx.MockTransport(mock))
        api.web=httpx.AsyncClient(transport=httpx.MockTransport(mock))
        sub=await api.submit(v.submission(spec))
        t=await api.task(sub.remote_id)
        assert t.status=='success'
        assert await api.download('j1',t.result_url,tmp_path/'out.mp4')==5
        assert calls==['/v1/videos','/api/state','/video']
        await api.close()
        await v.connect(dict(action='switch',id=a['active']))
        assert v.name=='alpha'
        await v.connect(dict(action='delete',id=a['active']))
        with pytest.raises(ProviderError):v.client(spec)
    asyncio.run(run())

def test_config():
    for base in ['http://example.org','https://a@b.com','https://api.example.com/?key=1']:
        with pytest.raises(ValueError):validate_base(base)
    for c in [{'poll':'//wrong.net/{id}'},{'body':{'key':'no prompt'}},{'submit':'https://example.org'}]:
        with pytest.raises(ValueError):check_config(c)
