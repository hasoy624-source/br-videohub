"""Projects, episodes, shots, series import, and folder browsing (read-only)."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from ..core.security import local_only
from ..graphs.build import BuildError
from ..jobs.engine import BlockedError, job_out
from ..projects import series_import
from .deps import ctx_of

router = APIRouter(prefix="/api")


def _p(request: Request):
    p = ctx_of(request).projects
    if not p:
        raise HTTPException(503, "项目服务还没启动")
    return p


class ProjectBody(BaseModel):
    name: str
    description: str = ""
    defaults: dict | None = None


@router.get("/projects")
def list_projects(request: Request, mini: bool = False, archived: bool = False):
    p = _p(request)
    if mini:
        return {"items": ctx_of(request).db.q("SELECT id, name FROM projects WHERE archived_at IS NULL ORDER BY updated_at DESC")}
    return {"items": p.list(archived)}


@router.post("/projects")
def create_project(body: ProjectBody, request: Request):
    return _p(request).create(body.name, body.description, body.defaults)


@router.get("/projects/{pid}")
def get_project(pid: str, request: Request):
    try:
        return _p(request).board(pid)
    except KeyError:
        raise HTTPException(404, "项目不存在")


class ProjectPatch(BaseModel):
    name: str | None = None
    description: str | None = None
    defaults: dict | None = None
    cover_video_id: str | None = None
    archived: bool | None = None


@router.patch("/projects/{pid}")
def patch_project(pid: str, body: ProjectPatch, request: Request):
    r = _p(request).update(pid, body.model_dump(exclude_unset=True))
    if not r:
        raise HTTPException(404, "项目不存在")
    return r


@router.delete("/projects/{pid}")
def delete_project(pid: str, request: Request):
    _p(request).delete(pid)
    return {"ok": True}


class EpisodeBody(BaseModel):
    title: str
    number: int | None = None


@router.post("/projects/{pid}/episodes")
def add_episode(pid: str, body: EpisodeBody, request: Request):
    return _p(request).add_episode(pid, body.title, body.number)


@router.patch("/episodes/{eid}")
def patch_episode(eid: str, body: dict, request: Request):
    _p(request).update_episode(eid, body)
    return {"ok": True}


@router.delete("/episodes/{eid}")
def delete_episode(eid: str, request: Request):
    _p(request).delete_episode(eid)
    return {"ok": True}


class ShotBody(BaseModel):
    episode_id: str | None = None
    code: str | None = None
    title: str = ""
    prompt: str = ""
    seconds: float = 10.0
    mode: str = "ref2va"
    spec: dict | None = None
    refs: list[dict] | None = None


@router.post("/projects/{pid}/shots")
def add_shot(pid: str, body: ShotBody, request: Request):
    return _p(request).add_shot(pid, body.episode_id, body.code, body.title, body.prompt, body.seconds, body.mode, body.spec, body.refs)


@router.get("/shots/{sid}")
def get_shot(sid: str, request: Request):
    s = _p(request).shot(sid)
    if not s:
        raise HTTPException(404, "片段不存在")
    return s


@router.patch("/shots/{sid}")
def patch_shot(sid: str, body: dict, request: Request):
    s = _p(request).update_shot(sid, body)
    if not s:
        raise HTTPException(404, "片段不存在")
    return s


@router.delete("/shots/{sid}")
def delete_shot(sid: str, request: Request):
    _p(request).delete_shot(sid)
    return {"ok": True}


class ReorderShots(BaseModel):
    ids: list[str]
    episode_id: str | None = None


@router.post("/shots/reorder")
def reorder_shots(body: ReorderShots, request: Request):
    _p(request).reorder_shots(body.ids, body.episode_id)
    return {"ok": True}


class PickBody(BaseModel):
    video_id: str | None = None


@router.post("/shots/{sid}/pick")
def pick(sid: str, body: PickBody, request: Request):
    return _p(request).pick(sid, body.video_id)


class GenBody(BaseModel):
    count: int = 1
    force: bool = False
    seed_policy: str | None = None
    overrides: dict | None = None
    backend: str | None = None          # default: the machine picked in the composer


@router.post("/shots/{sid}/generate")
def generate(sid: str, body: GenBody, request: Request):
    ctx = ctx_of(request)
    p = _p(request)
    s = p.shot(sid)
    if not s:
        raise HTTPException(404, "片段不存在")
    from .jobs import confirm_api
    body.backend=confirm_api(request,body.backend,body.count)
    spec = p.shot_spec(sid)
    if body.overrides:
        spec.update(body.overrides)
    try:
        made, warnings = ctx.engine.create(spec, body.count, {"project_id": s["project_id"], "episode_id": s.get("episode_id"), "shot_id": sid},
                                           title=f"{s['code']} {s['title']}".strip(), seed_policy=body.seed_policy, force=body.force,
                                           backend=body.backend)
    except BlockedError as b:
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail": str(b), "blocks": b.blocks, "warnings": b.warnings}, status_code=409)
    except BuildError as e:
        raise HTTPException(400, str(e))
    return {"jobs": [job_out(m) for m in made], "warnings": warnings}


class GenManyBody(BaseModel):
    shot_ids: list[str]
    force: bool = True
    backend: str | None = None


@router.post("/projects/{pid}/generate")
def generate_many(pid: str, body: GenManyBody, request: Request):
    ctx = ctx_of(request)
    p = _p(request)
    from .jobs import confirm_api
    body.backend=confirm_api(request,body.backend,len(body.shot_ids))
    made_all, errors = [], []
    for sid in body.shot_ids:
        s = p.shot(sid)
        if not s or s["project_id"] != pid:
            continue
        try:
            made, _ = ctx.engine.create(p.shot_spec(sid), 1, {"project_id": pid, "episode_id": s.get("episode_id"), "shot_id": sid},
                                        title=f"{s['code']} {s['title']}".strip(), force=body.force, backend=body.backend)
            made_all += made
        except (BuildError, BlockedError) as e:
            errors.append({"shot": s["code"], "error": str(e)})
    return {"queued": len(made_all), "errors": errors}


# ---- series import -------------------------------------------------------------------------------------
class ImportBody(BaseModel):
    folder: str
    name: str | None = None


@router.post("/projects/import/scan", dependencies=[Depends(local_only)])
async def import_scan(body: ImportBody, request: Request):
    try:
        return await asyncio.to_thread(series_import.scan, ctx_of(request), body.folder)
    except (FileNotFoundError, ValueError) as e:
        raise HTTPException(400, str(e))


@router.post("/projects/import/apply", dependencies=[Depends(local_only)])
async def import_apply(body: ImportBody, request: Request):
    try:
        return await asyncio.to_thread(series_import.apply, ctx_of(request), body.folder, body.name)
    except (FileNotFoundError, ValueError) as e:
        raise HTTPException(400, str(e))


@router.get("/fs/list", dependencies=[Depends(local_only)])
def fs_list(path: str = ""):
    """Read-only folder browser for picking a script folder or export target."""
    if not path:
        drives = [f"{d}:\\" for d in "CDEFGH" if os.path.exists(f"{d}:\\")]
        return {"path": "", "parent": None, "dirs": [{"name": d, "path": d} for d in drives], "has_manifest": False}
    p = Path(path)
    if not p.is_dir():
        raise HTTPException(400, "不是文件夹")
    dirs = []
    try:
        for e in sorted(os.scandir(p), key=lambda x: x.name.lower()):
            if e.is_dir() and not e.name.startswith((".", "$")):
                dirs.append({"name": e.name, "path": e.path})
    except PermissionError:
        raise HTTPException(403, "没有权限读取这个文件夹")
    return {"path": str(p), "parent": str(p.parent) if p.parent != p else "", "dirs": dirs[:500],
            "has_manifest": (p / "上传清单.json").exists(), "has_prompts": (p / "提示词").is_dir()}
