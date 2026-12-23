from test_engine import demo, _wait, _spec, HDR
from h3wb.providers.video import FAKE
from h3wb.db import loads

def test_director_api(demo):
    c,ctx,asset=demo
    assert [b["id"] for b in c.get("/api/compute").json()["backends"]]==["local","video-api"]
    assert c.post("/api/compute/remotes",headers=HDR,json={}).status_code in [404,405]
    data=c.get("/api/compute/video").json()
    assert data["demo"] and len(data["models"])==60
    assert c.post("/api/compute/video",headers=HDR,json={"key":"fake"}).status_code==400
    m=data["models"][0]
    s=_spec(asset,video_api={"model":m["code"],"route":0,"duration":30,"ratio":"16:9"})
    req={"backend":"video-api","spec":s}
    assert c.post("/api/estimate",json=req,headers=HDR).json()["video_api"]["amount"]==9.99
    proj=c.post("/api/projects",headers=HDR,json={"name":"API integration"}).json()
    req["target"]={"project_id":proj["id"]}
    res=c.post("/api/jobs",headers=HDR,json=req)
    assert res.status_code==200,res.text
    jid=res.json()["jobs"][0]["id"]
    j=_wait(c,jid,{"succeeded","failed"},20)
    assert j["state"]=="succeeded",j.get("error")
    v=ctx.library.get(j["output_video_id"])
    assert v["backend"]=="video-api" and v["project_id"]==proj["id"]
    from pathlib import Path
    assert Path(v["path"]).read_bytes()==(FAKE/"demo.mp4").read_bytes()
    assert c.get("/api/queue").status_code==200
    spec=loads(ctx.engine.job(jid)["spec_json"],{})
    assert ctx.compute.video.submission(spec).images[0].startswith("data:image/")
    assert c.put("/api/compute/default",headers=HDR,json={"backend":"video-api"}).status_code==200
    for model in data["models"]:
        if model["needs"]: continue
        ctx.compute.video.prepare({"prompt":"test","video_api":{"model":model["code"],"ratio":model["ratios"][0]}})


def test_paid_path_mock(demo,monkeypatch):
    import httpx,json
    import h3wb.providers.video as v
    c,ctx,asset=demo
    calls=[]
    def handler(req):
        p=req.url.path
        calls.append(p)
        if p.endswith('credits'):return httpx.Response(200,json={'credits':100})
        if p.endswith('models'):return httpx.Response(200,json=json.loads((FAKE/'aishow_models.json').read_text('utf8')))
        if p.endswith('generate'):
            assert json.loads(req.content)['params']['images'][0].startswith('data:image/')
            return httpx.Response(200,json={'task_id':'test-1','cost':9.99,'credits':90.01})
        if p.endswith('task'):return httpx.Response(200,json={'task':{'status':'success','cost':9.99}})
        if p.endswith('content'):return httpx.Response(200,content=(FAKE/'demo.mp4').read_bytes())
        raise AssertionError(p)
    class Fake(v.Aishow):
        def __init__(self,base,key):
            self.base='https://example.invalid'
            self.has_key=bool(key)
            self.http=httpx.AsyncClient(base_url=self.base,transport=httpx.MockTransport(handler))
            self.web=self.http
    monkeypatch.setattr(v,'Aishow',Fake)
    monkeypatch.setattr(ctx,'demo',False)
    req={'backend':'video-api','spec':_spec(asset)}
    assert c.post('/api/jobs',headers=HDR,json=req).status_code==428
    assert c.post('/api/compute/video',headers=HDR,json={'protocol':'native','name':'test','base':'https://example.invalid','key':'ask_test_only_123456'}).status_code==200
    assert 'ask_test_only_123456' not in (ctx.paths.data/'video-keys.json').read_text()
    res=c.post('/api/jobs',headers={**HDR,'X-Video-Confirm':ctx.compute.video.revision},json=req)
    assert res.status_code==200,res.text
    j=_wait(c,res.json()['jobs'][0]['id'],{'failed','succeeded'},25)
    assert j['state']=='succeeded',j.get('error')
    assert c.get('/api/queue').json()['counts']['cloud_cost_today']==9.99
    assert calls.count('/api/v1/generate')==1
    assert c.post('/api/compute/video',headers=HDR,json={'action':'delete','id':ctx.compute.video.active}).status_code==200
