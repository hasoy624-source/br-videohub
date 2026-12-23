"""Reference assets: upload (content-addressed), list, thumbnails."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ..core.security import local_only
from .deps import ctx_of

router = APIRouter(prefix="/api/assets")


def _assets(request: Request):
    a = ctx_of(request).assets
    if not a:
        raise HTTPException(503, "素材库还没准备好")
    return a


@router.get("")
def list_assets(request: Request, project_id: str | None = None, kind: str | None = None, q: str | None = None, limit: int = 300):
    return {"items": _assets(request).list(project_id, kind, q, max(1, min(1000, limit)))}


@router.post("")
async def upload(request: Request, files: list[UploadFile] = File(...), project_id: str | None = Form(None),
                 role: str | None = Form(None)):
    a = _assets(request)
    out, errors = [], []
    for f in files[:20]:
        data = await f.read()
        try:
            out.append(await asyncio.to_thread(a.import_bytes, data, f.filename or "file", f.content_type, None, project_id, role))
        except (ValueError, OSError) as e:
            errors.append({"name": f.filename, "error": str(e)})
    return {"items": out, "errors": errors}


class ImportPath(BaseModel):
    paths: list[str]
    project_id: str | None = None
    role: str | None = None


@router.post("/import-path", dependencies=[Depends(local_only)])
async def import_path(body: ImportPath, request: Request):
    a = _assets(request)
    out, errors = [], []
    for p in body.paths[:200]:
        try:
            out.append(await asyncio.to_thread(a.import_path, p, body.project_id, body.role))
        except (OSError, ValueError) as e:
            errors.append({"path": p, "error": str(e)})
    return {"items": out, "errors": errors}


@router.get("/{asset_id}")
def get_asset(asset_id: str, request: Request):
    r = _assets(request).row(asset_id)
    if not r:
        raise HTTPException(404, "素材不存在")
    return r


@router.get("/{asset_id}/file")
def asset_file(asset_id: str, request: Request):
    a = _assets(request)
    r = a.row(asset_id)
    if not r:
        raise HTTPException(404, "素材不存在")
    return FileResponse(a.path_of(r), headers={"Cache-Control": "public, max-age=86400"}, filename=r["name"],
                        content_disposition_type="inline")


@router.get("/{asset_id}/thumb.jpg")
async def asset_thumb(asset_id: str, request: Request):
    a = _assets(request)
    r = a.row(asset_id)
    if not r:
        raise HTTPException(404, "素材不存在")
    t = await asyncio.to_thread(a.thumb_path, r)
    if not t:
        raise HTTPException(404, "没有缩略图")
    return FileResponse(t, headers={"Cache-Control": "public, max-age=86400"})


class PatchAsset(BaseModel):
    name: str | None = None
    tags: list[str] | None = None
    project_id: str | None = None
    role: str | None = None
    display_name: str | None = None


@router.patch("/{asset_id}")
def patch_asset(asset_id: str, body: PatchAsset, request: Request):
    a = _assets(request)
    if body.project_id:
        a.link(asset_id, body.project_id, body.role, body.display_name)
    r = a.update(asset_id, body.model_dump(exclude_none=True))
    if not r:
        raise HTTPException(404, "素材不存在")
    return r


@router.delete("/{asset_id}")
def delete_asset(asset_id: str, request: Request):
    _assets(request).soft_delete(asset_id)
    return {"ok": True}
