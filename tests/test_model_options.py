"""Offline route and wire verification; never calls a provider."""
import asyncio
import json
import pytest
from h3wb.providers.video import Video,FAKE,BuildError
from h3wb.providers.aishow import Aishow
from h3wb.providers.custom import catalog,check_config,JsonVideo


def video(models):
    v=Video.__new__(Video)
    v.models=models
    v.active='test'
    v.profiles={}
    v.choice={}
    v.lock=asyncio.Lock()
    return v


def wire(v,**kwargs):
    spec,_=v.prepare({'prompt':'test','video_api':kwargs})
    return Aishow.body(v.submission(spec))


def test_multiline_1080():
    m=Aishow.normalize({'code':'hd','resolutions':['720p','1080p'],'channels':[
        {'id':1,'name':'A','resolution':'720p','prices':{'5':1}},
        {'id':2,'name':'B','resolution':'1080p','prices':{'10':9},'ratios':['9:16'],'maxImages':2}]})
    v=video([m])
    assert m['routes'][1]['max_images']==2
    args=dict(model='hd',route=1,channel='2',ratio='9:16',resolution='1080p',duration=10)
    assert wire(v,**args)==dict(kind='video',model='hd',prompt='test',channel=2,params={'resolution':'1080p','duration':10,'ratio':'9:16'})
    v.choice=args
    assert v.prepare({'prompt':'test'})[0]['video_api']['amount']==9
    for bad in [dict(resolution='720p'),dict(ratio='1:1'),dict(duration=5),dict(channel='1'),dict(route=0,channel='1')]:
        with pytest.raises(BuildError): wire(v,**{**args,**bad})


def test_shared_route():
    d=dict(code='hd',resolutions=['720p','1080p'],durations=[5],per_second=2)
    for extra in [{},{'channels':[dict(name='channel',id='HD',per_second=2,resolutions=['720p','1080p'])]}]:
        m=Aishow.normalize({**d,**extra})
        assert m['resolutions']==['720p','1080p']
        assert not m['routes'][0]['resolution']
        out=wire(video([m]), model='hd',resolution='1080p',duration=5)
        assert out['params']['resolution']=='1080p'
        if extra:assert out['channel']=='HD'


def test_custom_model_options():
    cfg=check_config({'model_options':{'low':{'resolutions':['720p'],'durations':[6]},'high':{'ratios':['1:1'],'resolutions':['1080P']}}})
    ms=catalog(dict(name='Sample',config=cfg,codes=['low','high']))
    v=video(ms)
    assert ms[0]['resolutions']==['720p'] and list(ms[0]['routes'][0]['prices'])==['6']
    with pytest.raises(BuildError):wire(v,model='low',resolution='1080P')
    assert wire(v,model='high',resolution='1080P')['params']['ratio']=='1:1'
    with pytest.raises(ValueError):check_config({'model_options':{'low':{'durations':[-1]}}})
    with pytest.raises(ValueError):catalog(dict(name='X',config=cfg,codes=['low']))
    m=catalog(dict(name='X',config=check_config({'body':{'text':'$prompt'}}),codes=['base']))[0]
    assert not m['ratios'] and not m['resolutions'] and not m['routes'][0]['prices']


def test_catalog_sample():
    raw=json.loads((FAKE/'aishow_models.json').read_text('utf8'))['models']['video']
    models=[Aishow.normalize(x) for x in raw]
    v=video(models)
    for item,m in zip(raw,models):
        assert set(m['resolutions'])==set(item['resolutions'])
        for i,r in enumerate(m['routes']):
            if '1080p' not in r['resolutions'] or m['needs']:continue
            out=wire(v,model=m['code'],resolution='1080p',route=i)
            assert out['params']['resolution']=='1080p'
            assert str(out['channel'])==r['id']
            assert str(out['params']['duration']) in r['prices']
