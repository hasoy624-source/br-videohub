"""Final-cut export: plan an episode, start a concat, list exports."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ..core.security import is_local
from .deps import ctx_of

router = APIRouter(prefix="/api")


def _x(request: Request):
    x = ctx_of(request).exports
    if not x:
        raise HTTPException(503, "导出服务还没启动")
    return x


@router.get("/episodes/{eid}/assemble")
def plan(eid: str, request: Request):
    try:
        return _x(request).plan(eid)
    except KeyError:
        raise HTTPException(404, "这一集不存在")


class StartBody(BaseModel):
    episode_id: str | None = None
    video_ids: list[str] | None = None
    mode: str = "auto"
    target_dir: str | None = None
    title: str | None = None


@router.post("/exports")
async def start(body: StartBody, request: Request):
    try:
        return await _x(request).start(body.episode_id, body.video_ids, body.mode, body.target_dir, body.title, is_local(request))
    except (ValueError, KeyError) as e:
        raise HTTPException(400, str(e))


@router.get("/exports")
def list_exports(request: Request, project_id: str | None = None):
    return {"items": _x(request).list(project_id)}


@router.get("/exports/{xid}/file")
def export_file(xid: str, request: Request):
    r = ctx_of(request).db.one("SELECT out_path FROM exports WHERE id=? AND state='done'", (xid,))
    if not r:
        raise HTTPException(404, "导出还没完成")
    return FileResponse(r["out_path"], media_type="video/mp4")
