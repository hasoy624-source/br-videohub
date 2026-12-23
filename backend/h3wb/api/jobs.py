"""Jobs, queue and estimates."""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from ..comfy.client import ComfyError
from ..core.security import local_only
from ..db import loads
from ..graphs.build import BuildError
from ..jobs.engine import ACTIVE, TERMINAL, BlockedError, job_out
from ..lint.h3lint import lint as lint_prompt
from .deps import ctx_of

router = APIRouter(prefix="/api")


def _engine(request: Request):
    e = ctx_of(request).engine
    if not e:
        raise HTTPException(503, "任务引擎还没启动")
    return e


class Target(BaseModel):
    project_id: str | None = None
    episode_id: str | None = None
    shot_id: str | None = None


def confirm_api(request,bid=None,count=1):
    ctx=ctx_of(request)
    bid=bid or (ctx.compute.default_id() if ctx.compute else "local")
    if bid=="video-api" and not ctx.demo:
        v=ctx.compute.video
        if request.headers.get("X-Video-Confirm")!=v.revision:
            raise HTTPException(428,f"将向 {v.name}（{v.profile.get('base','未配置')}）发送提示词和参考素材，最多生成 {count} 条，按平台实际计费，提交后无法取消。确认继续？",headers={"X-Video-Revision":v.revision})
    return bid

class CreateBody(BaseModel):
    spec: dict
    count: int = 1
    target: Target | None = None
    title: str | None = None
    seed_policy: str | None = None
    front: bool = False
    force: bool = False
    backend: str | None = None          # "local" or a cloud machine id; default: the composer's default


@router.post("/jobs")
def create_jobs(body: CreateBody, request: Request):
    e = _engine(request)
    try:
        body.backend=confirm_api(request,body.backend,body.count)
        made, warnings = e.create(body.spec, body.count, (body.target.model_dump() if body.target else None), body.title,
                                  body.seed_policy, body.front, body.force, backend=body.backend)
    except BlockedError as b:
        return JSONResponse({"detail": str(b), "blocks": b.blocks, "warnings": b.warnings}, status_code=409)
    except BuildError as err:
        raise HTTPException(400, str(err))
    return {"jobs": [job_out(r) for r in made], "warnings": warnings}


@router.get("/jobs")
def list_jobs(request: Request, state: str = "all", project_id: str | None = None, shot_id: str | None = None,
              limit: int = 100, before: int | None = None):
    ctx = ctx_of(request)
    where, args = [], []
    if state == "active":
        where.append("state IN (%s)" % ",".join("?" * len(ACTIVE)))
        args += ACTIVE
    elif state == "queued":
        where.append("state='queued'")
    elif state == "history":
        where.append("state IN (%s)" % ",".join("?" * len(TERMINAL)))
        args += TERMINAL
    elif state in TERMINAL:
        where.append("state=?")
        args.append(state)
    if project_id:
        where.append("project_id=?")
        args.append(project_id)
    if shot_id:
        where.append("shot_id=?")
        args.append(shot_id)
    if before:
        where.append("COALESCE(finished_at, created_at) < ?")
        args.append(before)
    sql = "SELECT * FROM jobs" + (" WHERE " + " AND ".join(where) if where else "")
    sql += " ORDER BY COALESCE(finished_at, created_at) DESC LIMIT ?"
    args.append(max(1, min(500, limit)))
    rows = ctx.db.q(sql, args)
    items = []
    for r in rows:
        o = job_out(r)
        o.pop("graph", None)
        if r.get("output_video_id"):
            o["poster"] = f"/api/videos/{r['output_video_id']}/poster.jpg"
        items.append(o)
    return {"items": items}


@router.get("/jobs/{jid}")
def get_job(jid: str, request: Request):
    ctx = ctx_of(request)
    r = ctx.db.one("SELECT * FROM jobs WHERE id=?", (jid,))
    if not r:
        raise HTTPException(404, "任务不存在")
    o = job_out(r, full=True)
    o.pop("graph", None)
    o["has_graph"] = bool(r.get("graph_json"))
    if ctx.engine and jid in ctx.engine.trackers:
        o["progress"] = ctx.engine.trackers[jid].snapshot(state=r["state"])
    if r.get("output_video_id"):
        o["video"] = ctx.db.one("SELECT id, name, path, duration, width, height, size FROM videos WHERE id=?", (r["output_video_id"],))
    return o


@router.get("/jobs/{jid}/graph")
def job_graph(jid: str, request: Request):
    r = ctx_of(request).db.one("SELECT graph_json FROM jobs WHERE id=?", (jid,))
    if not r or not r["graph_json"]:
        raise HTTPException(404, "这个任务还没有生成工作流")
    return Response(r["graph_json"], media_type="application/json")


@router.get("/jobs/{jid}/preview.jpg")
def job_preview(jid: str, request: Request):
    e = _engine(request)
    img = e.previews.get(jid)
    if not img:
        raise HTTPException(404, "还没有预览")
    return Response(img, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


class PatchBody(BaseModel):
    hold: bool | None = None
    top: bool | None = None
    spec: dict | None = None
    title: str | None = None
    backend: str | None = None


@router.patch("/jobs/{jid}")
def patch_job(jid: str, body: PatchBody, request: Request):
    e = _engine(request)
    try:
        if body.hold is not None:
            e.set_hold(jid, body.hold)
        if body.top:
            e.to_top(jid)
        if body.backend is not None:
            confirm_api(request,body.backend)
            e.set_backend(jid, body.backend)
        if body.spec is not None:
            e.update_spec(jid, body.spec)
        if body.title is not None:
            e._update(jid, title=body.title[:120])
    except (ValueError, BuildError) as err:
        raise HTTPException(400, str(err))
    r = e.job(jid)
    if not r:
        raise HTTPException(404, "任务不存在")
    return job_out(r)


class CancelBody(BaseModel):
    reason: str | None = None


@router.post("/jobs/{jid}/cancel")
async def cancel_job(jid: str, request: Request, body: CancelBody | None = None):
    e = _engine(request)
    try:
        r = await e.cancel(jid, (body.reason if body else None))
    except ValueError as err:
        raise HTTPException(400,str(err))
    except ComfyError as err:
        raise HTTPException(502, f"取消失败：{err}")
    if not r:
        raise HTTPException(404, "任务不存在")
    return job_out(r)


class RetryBody(BaseModel):
    seed: str = "same"


@router.post("/jobs/{jid}/retry")
def retry_job(jid: str, body: RetryBody, request: Request):
    try:
        row=_engine(request).job(jid) or {}
        if row.get("error_kind")!="api_fetch": confirm_api(request,row.get("backend","local"))
        return job_out(_engine(request).retry(jid, body.seed))
    except (ValueError, BuildError) as err:
        raise HTTPException(400, str(err))


@router.delete("/jobs/{jid}")
def delete_job(jid: str, request: Request):
    try:
        _engine(request).delete(jid)
    except ValueError as err:
        raise HTTPException(400, str(err))
    return {"ok": True}


@router.post("/jobs/clear-history")
def clear_history(request: Request):
    return {"deleted": _engine(request).clear_history()}


# ---- queue -----------------------------------------------------------------------------------------------
@router.get("/queue")
def queue(request: Request):
    return _engine(request).queue_snapshot()


class ReorderBody(BaseModel):
    ids: list[str]


@router.post("/queue/reorder")
def reorder(body: ReorderBody, request: Request):
    _engine(request).reorder(body.ids)
    return {"ok": True}


@router.post("/queue/pause")
def pause(request: Request):
    _engine(request).pause()
    return {"ok": True}


@router.post("/queue/resume")
def resume(request: Request):
    _engine(request).resume()
    return {"ok": True}


class StartAt(BaseModel):
    at: int | None = None


@router.put("/queue/start_at")
def start_at(body: StartAt, request: Request):
    _engine(request).set_start_at(body.at)
    return {"ok": True}


@router.post("/queue/handoff", dependencies=[Depends(local_only)])
async def handoff(request: Request):
    n = await _engine(request).handoff()
    return {"submitted": n}


# ---- estimate + lint --------------------------------------------------------------------------------------
class EstimateBody(BaseModel):
    spec: dict
    count: int = 1
    target: Target | None = None
    backend: str | None = None


@router.post("/estimate")
def estimate(body: EstimateBody, request: Request):
    ctx = ctx_of(request)
    e = _engine(request)
    try:
        bid = e.resolve_backend(body.backend)
        s, warnings = e.validate_spec(body.spec, bid)
    except BuildError as err:
        return {"ok": False, "error": str(err), "warnings": []}
    if bid=="video-api": return {"ok":True,"backend":bid,"video_api":s["video_api"],"warnings":[],"blocked_reasons":[]}
    free_at, prev_unet, ahead = e.lane_finish_at(bid)
    start = int(free_at * 1000)
    est = e.estimate_for(s, ahead_unet=prev_unet, bid=bid)
    n = max(1, min(8, body.count))
    each = est["p50"]
    finish = start + int((each * n + 2 * (n - 1)) * 1000)
    be = ctx.compute.get(bid) if ctx.compute else None
    if be is not None:
        ahead += len(be.comfy.external_jobs())
    reasons: list[str] = []
    if e.paused:
        reasons.append("队列已暂停")
    if bid == "local":
        reasons = list(e.guard_state.get("reasons", []) if e.guard_state.get("blocked") else []) + reasons
    offline = be is not None and be.remote and not be.comfy.online
    if offline:
        reasons.append("云端还没连上：任务会先排队，连上后开始")
    return {"ok": True, "estimate": est, "ahead": ahead, "start_at": start, "finish_at": finish,
            "total_s": round(each * n), "warnings": warnings, "blocked": bool(reasons), "offline": offline,
            "backend": bid, "price": be.price if be is not None and be.remote else 0.0,
            "cost": round((each * n) / 3600 * be.price, 2) if be is not None and be.remote and be.price else 0.0,
            "blocked_reasons": reasons}


class LintBody(BaseModel):
    prompt: str
    seconds: float | None = None
    n_images: int | None = None
    n_audio: int | None = None


@router.post("/lint")
def lint(body: LintBody):
    return lint_prompt(body.prompt, body.seconds, body.n_images, body.n_audio)
