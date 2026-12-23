"""ComfyUI status and control."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from ..comfy.client import ComfyError
from ..core.security import local_only
from .deps import ctx_of

router = APIRouter(prefix="/api/comfy")


class Confirm(BaseModel):
    confirm: bool = False


def _svc(request: Request):
    svc = ctx_of(request).comfy
    if not svc:
        raise HTTPException(503, "ComfyUI 连接还没有准备好")
    return svc


@router.get("/status")
def status(request: Request):
    return _svc(request).status()


@router.get("/logs")
def logs(request: Request, tail: int = 300):
    svc = _svc(request)
    lines = list(svc.log_lines)[-max(1, min(3000, tail)):]
    return {"lines": lines, "live": svc.live_line, "mode": svc.log_mode}


@router.get("/models")
def models(request: Request):
    oi = getattr(ctx_of(request), "objinfo", None)
    return oi.summary() if oi else {}


def _busy(ctx) -> bool:
    svc = ctx.comfy
    return bool(svc and (svc.running or svc.pending or svc.queue_remaining))


@router.post("/start", dependencies=[Depends(local_only)])
async def start(request: Request):
    try:
        return await _svc(request).start_comfy()
    except FileNotFoundError as e:
        raise HTTPException(400, str(e))


@router.post("/stop", dependencies=[Depends(local_only)])
async def stop(body: Confirm, request: Request):
    ctx = ctx_of(request)
    if _busy(ctx) and not body.confirm:
        raise HTTPException(409, "ComfyUI 正在跑任务，停止会丢掉当前进度。确认后再停止。")
    if ctx.engine:
        await ctx.engine.before_comfy_stop()
    return await _svc(request).stop_comfy()


@router.post("/restart", dependencies=[Depends(local_only)])
async def restart(body: Confirm, request: Request):
    ctx = ctx_of(request)
    if _busy(ctx) and not body.confirm:
        raise HTTPException(409, "ComfyUI 正在跑任务，重启会丢掉当前进度。确认后再重启。")
    if ctx.engine:
        await ctx.engine.before_comfy_stop()
    return await _svc(request).restart_comfy()


@router.post("/free", dependencies=[Depends(local_only)])
async def free(request: Request):
    try:
        await _svc(request).free()
    except ComfyError as e:
        raise HTTPException(502, str(e))
    return {"ok": True}
