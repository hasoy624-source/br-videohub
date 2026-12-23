"""Compute backends: this PC plus cloud machines (list, add/edit, key, test, connect, deploy, start/stop)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from pydantic import BaseModel

from ..graphs.build import BuildError
from ..core.security import local_only, is_local
from ..remote.ssh import SshError
from .deps import ctx_of

router = APIRouter(prefix="/api/compute")


def _comp(request: Request):
    c = ctx_of(request).compute
    if not c:
        raise HTTPException(503, "算力管理还没启动")
    return c


def _err(e: Exception) -> HTTPException:
    if isinstance(e, (ValueError, SshError, PermissionError, RuntimeError)):
        return HTTPException(400, str(e))
    return HTTPException(500, str(e))


@router.get("")
def list_backends(request: Request):
    return _comp(request).all_status()


class DefaultBody(BaseModel):
    backend: str


@router.put("/default")
def set_default(body: DefaultBody, request: Request):
    try:
        _comp(request).set_default(body.backend)
    except ValueError as e:
        raise _err(e)
    return {"ok": True}


@router.get("/video")
def video(request: Request):
    return _comp(request).video.info(is_local(request))

@router.post("/video", dependencies=[Depends(local_only)])
async def connect_video(request: Request, body: dict):
    return await _comp(request).video.connect(body)

@router.put("/video")
def choose_video(request: Request, body: dict):
    v=_comp(request).video
    if body.get("profile")!=v.active: raise HTTPException(409,"接口已切换，请刷新页面")
    try:
        m,i,r,res = v.selection(body)
    except BuildError as e:
        raise HTTPException(400,str(e))
    v.choice={"model":m["code"],"route":i,"channel":r["id"],"resolution":res}
    return {"ok":True}


class ComfyAction(BaseModel):
    action: str          # start | stop | restart | free


@router.post("/{bid}/comfy", dependencies=[Depends(local_only)])
async def comfy_action(bid: str, body: ComfyAction, request: Request):
    ctx = ctx_of(request)
    be = _comp(request).get(bid)
    if not be or be.kind!="local":
        raise HTTPException(404, "没有这台算力")
    svc = be.comfy
    try:
        if body.action == "start":
            return await svc.start_comfy()
        if body.action == "stop":
            if ctx.engine:
                await ctx.engine.before_comfy_stop(bid)
            return await svc.stop_comfy()
        if body.action == "restart":
            if ctx.engine:
                await ctx.engine.before_comfy_stop(bid)
            return await svc.restart_comfy()
        if body.action == "free":
            await svc.free()
            return {"ok": True}
    except Exception as e:
        raise _err(e)
    raise HTTPException(400, "不认识的操作")


@router.get("/{bid}/logs")
def logs(bid: str, request: Request, tail: int = 300):
    be = _comp(request).get(bid)
    if not be or be.kind!="local":
        raise HTTPException(404, "没有这台算力")
    return {"lines": list(be.comfy.log_lines)[-max(1, min(3000, tail)):], "live": be.comfy.live_line,
            "deploy_log": list(be.deploy_log)[-200:]}
