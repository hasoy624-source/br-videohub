"""Video library: list/filter, details with every property, review actions, media files."""
from __future__ import annotations

import asyncio
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ..core import win
from ..core.security import is_local, local_only
from ..db import dumps, loads, new_id, now_ms
from ..graphs.inspect import spec_from_params
from ..library import media
from ..library.serve import CACHE, media_response
from .deps import ctx_of

router = APIRouter(prefix="/api")

SORTS = {
    "newest": "COALESCE(v.finished_at, v.mtime) DESC",
    "oldest": "COALESCE(v.finished_at, v.mtime) ASC",
    "rating": "v.rating DESC, v.mtime DESC",
    "duration": "v.duration DESC",
    "size": "v.size DESC",
    "run": "v.run_seconds DESC",
    "name": "v.name ASC",
}

LIST_COLS = ("v.id, v.name, v.path, v.folder, v.source, v.job_id, v.project_id, v.episode_id, v.shot_id, v.size, v.mtime, "
             "v.duration, v.width, v.height, v.fps, v.frames, v.mode, v.prompt_text, v.params_json, v.run_seconds, v.run_exact, "
             "v.finished_at, v.rating, v.status, v.favorite, v.title, v.note, v.tags_json, v.missing, v.poster, v.sprite, "
             "v.sprite_cols, v.sprite_rows, v.sprite_n, v.analysis_state, v.cuts_json")


def _item(r: dict) -> dict:
    o = dict(r)
    o["params"] = loads(o.pop("params_json", None), {}) or {}
    o["tags"] = loads(o.pop("tags_json", "[]"), [])
    o["cuts"] = loads(o.pop("cuts_json", None), None)
    o["poster_url"] = f"/api/videos/{o['id']}/poster.jpg" if o.get("poster") else None
    o["sprite_url"] = f"/api/videos/{o['id']}/sprite.jpg" if o.get("sprite") else None
    o["file_url"] = f"/api/videos/{o['id']}/file"
    if o.get("prompt_text") and len(o["prompt_text"]) > 400:
        o["prompt_excerpt"] = o["prompt_text"][:400]
        o.pop("prompt_text")
    return o


@router.get("/videos")
def list_videos(request: Request, q: str | None = None, project_id: str | None = None, shot_id: str | None = None,
                mode: str | None = None, status: str | None = None, rating: int | None = None, favorite: bool | None = None,
                folder: str | None = None, source: str | None = None, since: int | None = None, until: int | None = None,
                min_dur: float | None = None, max_dur: float | None = None, sort: str = "newest", limit: int = 200,
                offset: int = 0, unassigned: bool | None = None):
    ctx = ctx_of(request)
    where = ["v.trashed_at IS NULL"]
    args: list = []
    if q:
        where.append("(v.prompt_text LIKE ? OR v.title LIKE ? OR v.note LIKE ? OR v.name LIKE ? OR v.folder LIKE ?)")
        args += [f"%{q}%"] * 5
    for col, val in (("project_id", project_id), ("shot_id", shot_id), ("mode", mode), ("status", status),
                     ("folder", folder), ("source", source)):
        if val:
            where.append(f"v.{col}=?")
            args.append(val)
    if unassigned:
        where.append("v.project_id IS NULL")
    if rating:
        where.append("v.rating>=?")
        args.append(rating)
    if favorite:
        where.append("v.favorite=1")
    if since:
        where.append("COALESCE(v.finished_at, v.mtime)>=?")
        args.append(since)
    if until:
        where.append("COALESCE(v.finished_at, v.mtime)<?")
        args.append(until)
    if min_dur is not None:
        where.append("v.duration>=?")
        args.append(min_dur)
    if max_dur is not None:
        where.append("v.duration<=?")
        args.append(max_dur)
    order = SORTS.get(sort, SORTS["newest"])
    total = ctx.db.val(f"SELECT COUNT(*) FROM videos v WHERE {' AND '.join(where)}", args, 0)
    rows = ctx.db.q(f"SELECT {LIST_COLS}, p.name AS project_name FROM videos v LEFT JOIN projects p ON p.id=v.project_id "
                    f"WHERE {' AND '.join(where)} ORDER BY {order} LIMIT ? OFFSET ?", args + [max(1, min(1000, limit)), max(0, offset)])
    return {"items": [_item(r) for r in rows], "total": total}


@router.get("/videos/facets")
def facets(request: Request):
    ctx = ctx_of(request)
    folders = ctx.db.q("SELECT folder, COUNT(*) AS n FROM videos WHERE trashed_at IS NULL GROUP BY folder ORDER BY n DESC LIMIT 60")
    projects = ctx.db.q("SELECT p.id, p.name, COUNT(v.id) AS n FROM projects p LEFT JOIN videos v ON v.project_id=p.id AND v.trashed_at IS NULL GROUP BY p.id ORDER BY p.updated_at DESC")
    counts = ctx.db.one("SELECT COUNT(*) AS total, SUM(status='pending') AS pending, SUM(status='adopted') AS adopted, "
                        "SUM(status='rejected') AS rejected, SUM(favorite=1) AS favorite FROM videos WHERE trashed_at IS NULL") or {}
    return {"folders": folders, "projects": projects, "counts": counts}


def _video(ctx, vid: str) -> dict:
    v = ctx.db.one("SELECT * FROM videos WHERE id=?", (vid,))
    if not v:
        raise HTTPException(404, "视频不存在")
    return v


@router.get("/videos/{vid}")
def get_video(vid: str, request: Request):
    ctx = ctx_of(request)
    v = _video(ctx, vid)
    o = dict(v)
    for k in ("probe", "params", "wb", "tags", "cuts", "speech"):
        o[k] = loads(o.pop(f"{k}_json", None), None)
    o["tags"] = o.get("tags") or []
    o["poster_url"] = f"/api/videos/{vid}/poster.jpg" if v.get("poster") else None
    o["sprite_url"] = f"/api/videos/{vid}/sprite.jpg" if v.get("sprite") else None
    o["peaks_url"] = f"/api/videos/{vid}/peaks.json" if v.get("peaks") else None
    o["file_url"] = f"/api/videos/{vid}/file"
    o["exists"] = Path(v["path"]).exists()
    if not is_local(request):
        o["path"] = Path(v["path"]).name
    if v.get("job_id"):
        j = ctx.db.one("SELECT * FROM jobs WHERE id=?", (v["job_id"],))
        if j:
            o["job"] = {k: j.get(k) for k in ("id", "state", "title", "prompt_id", "created_at", "queued_at", "submitted_at",
                                              "started_at", "first_step_at", "sampling_end_at", "finished_at", "attempt")}
            for k in ("spec", "derived", "eta", "phases", "step_times", "resources", "resource_series", "cold"):
                o["job"][k] = loads(j.get(f"{k}_json"), None)
    if v.get("project_id"):
        o["project"] = ctx.db.one("SELECT id, name FROM projects WHERE id=?", (v["project_id"],))
    if v.get("shot_id"):
        o["shot"] = ctx.db.one("SELECT id, code, title, picked_video_id FROM shots WHERE id=?", (v["shot_id"],))
    o["markers"] = ctx.db.q("SELECT * FROM markers WHERE video_id=? ORDER BY t", (vid,))
    refs = (o.get("params") or {}).get("refs") or []
    o["ref_thumbs"] = []
    for name in refs:
        a = None
        if (o.get("wb") or {}).get("spec"):
            pass
        o["ref_thumbs"].append({"name": name, "url": f"/api/videos/{vid}/ref?name={name}"})
    if (o.get("wb") or {}).get("spec", {}).get("refs"):
        o["ref_assets"] = [ctx.assets.row(r["asset_id"]) for r in o["wb"]["spec"]["refs"] if r.get("asset_id") and ctx.assets.row(r["asset_id"])]
    return o


@router.get("/videos/{vid}/ref")
def video_ref(vid: str, name: str, request: Request):
    """Reference image of an imported video, read-only from ComfyUI's input folder."""
    ctx = ctx_of(request)
    _video(ctx, vid)
    base = (Path(ctx.comfy_main) / "input").resolve()
    p = (base / name).resolve()
    if base not in p.parents or not p.is_file():
        raise HTTPException(404, "找不到参考图")
    t = ctx.paths.cache / "thumbs" / ("ref_" + str(abs(hash(str(p)))) + ".jpg")
    if not t.exists():
        try:
            media.thumb(p, t)
        except media.MediaError:
            return FileResponse(p)
    return FileResponse(t, headers={"Cache-Control": "public, max-age=3600"})


class PatchVideo(BaseModel):
    rating: int | None = None
    status: str | None = None
    favorite: bool | None = None
    title: str | None = None
    note: str | None = None
    tags: list[str] | None = None
    project_id: str | None = None
    episode_id: str | None = None
    shot_id: str | None = None


def _apply_patch(ctx, vid: str, body: PatchVideo) -> None:
    f: dict = {}
    if body.rating is not None:
        f["rating"] = max(0, min(5, int(body.rating)))
    if body.status is not None:
        if body.status not in ("pending", "adopted", "rejected"):
            raise HTTPException(400, "状态只能是 pending / adopted / rejected")
        f["status"] = body.status
    if body.favorite is not None:
        f["favorite"] = 1 if body.favorite else 0
    if body.title is not None:
        f["title"] = body.title[:200]
    if body.note is not None:
        f["note"] = body.note[:4000]
    if body.tags is not None:
        f["tags_json"] = dumps([t[:30] for t in body.tags][:30])
    if body.project_id is not None:
        f["project_id"] = body.project_id or None
        if not body.project_id:
            f["episode_id"] = None
            f["shot_id"] = None
    if body.episode_id is not None:
        f["episode_id"] = body.episode_id or None
    if body.shot_id is not None:
        f["shot_id"] = body.shot_id or None
    if f:
        ctx.db.update("videos", "id", vid, f)
    if body.status == "adopted":
        v = ctx.db.one("SELECT shot_id FROM videos WHERE id=?", (vid,))
        if v and v["shot_id"]:
            ctx.db.x("UPDATE shots SET picked_video_id=?, updated_at=? WHERE id=?", (vid, now_ms(), v["shot_id"]))


@router.patch("/videos/{vid}")
def patch_video(vid: str, body: PatchVideo, request: Request):
    ctx = ctx_of(request)
    _video(ctx, vid)
    _apply_patch(ctx, vid, body)
    ctx.library.publish(updated=[vid])
    return {"ok": True}


class BulkBody(BaseModel):
    ids: list[str]
    patch: PatchVideo | None = None
    action: str | None = None   # trash


@router.post("/videos/bulk")
async def bulk(body: BulkBody, request: Request):
    ctx = ctx_of(request)
    ids = body.ids[:500]
    if body.action == "trash":
        local_only(request)
        for vid in ids:
            await _trash(ctx, vid)
        return {"ok": True, "trashed": len(ids)}
    if body.patch:
        for vid in ids:
            _apply_patch(ctx, vid, body.patch)
    ctx.library.publish(updated=ids)
    return {"ok": True}


@router.get("/videos/{vid}/file")
def video_file(vid: str, request: Request):
    ctx = ctx_of(request)
    v = _video(ctx, vid)
    p = Path(v["path"])
    if not p.exists():
        raise HTTPException(404, "视频文件不存在（可能被移动或删除了）")
    ct = "video/mp4" if p.suffix.lower() in (".mp4", ".m4v", ".mov") else "video/webm"
    return media_response(request, p, ct, filename=p.name)


@router.get("/videos/{vid}/poster.jpg")
async def video_poster(vid: str, request: Request):
    ctx = ctx_of(request)
    v = _video(ctx, vid)
    p = ctx.paths.cache / "posters" / f"{vid}.jpg"
    if not p.exists():
        name = await asyncio.to_thread(ctx.library.ensure_poster, v)
        if not name:
            raise HTTPException(404, "没有封面")
    return FileResponse(p, headers={"Cache-Control": "public, max-age=604800"})


@router.get("/videos/{vid}/sprite.jpg")
def video_sprite(vid: str, request: Request):
    ctx = ctx_of(request)
    v = _video(ctx, vid)
    if not v.get("sprite"):
        raise HTTPException(404, "刷帧图还没生成")
    return FileResponse(ctx.paths.cache / "sprites" / v["sprite"], headers={"Cache-Control": "public, max-age=604800"})


@router.get("/videos/{vid}/peaks.json")
def video_peaks(vid: str, request: Request):
    ctx = ctx_of(request)
    v = _video(ctx, vid)
    if not v.get("peaks"):
        raise HTTPException(404, "波形还没生成")
    return FileResponse(ctx.paths.cache / "peaks" / v["peaks"], media_type="application/json",
                        headers={"Cache-Control": "public, max-age=604800"})


@router.post("/videos/{vid}/analyze")
def analyze(vid: str, request: Request):
    ctx = ctx_of(request)
    _video(ctx, vid)
    if ctx.library.analysis:
        ctx.library.analysis.enqueue(vid, priority=0, force=True)
    return {"ok": True}


@router.post("/videos/{vid}/reveal", dependencies=[Depends(local_only)])
def reveal(vid: str, request: Request):
    v = _video(ctx_of(request), vid)
    win.reveal(v["path"])
    return {"ok": True}


@router.post("/videos/{vid}/open", dependencies=[Depends(local_only)])
def open_default(vid: str, request: Request):
    v = _video(ctx_of(request), vid)
    win.open_default(v["path"])
    return {"ok": True}


_pending_trash: dict[str, asyncio.Task] = {}


async def _trash(ctx, vid: str) -> None:
    v = ctx.db.one("SELECT * FROM videos WHERE id=?", (vid,))
    if not v:
        return
    ctx.fs.check_trash(v["path"])          # raises BoundaryError (403) for read-only places
    ctx.db.update("videos", "id", vid, {"trashed_at": now_ms()})
    ctx.library.publish(removed=[vid])

    async def later():
        await asyncio.sleep(8)
        await asyncio.to_thread(_really_trash, ctx, vid)
        _pending_trash.pop(vid, None)
    old = _pending_trash.pop(vid, None)
    if old:
        old.cancel()
    _pending_trash[vid] = asyncio.create_task(later())


def _really_trash(ctx, vid: str) -> None:
    from send2trash import send2trash
    from ..core.fsguard import retry
    v = ctx.db.one("SELECT * FROM videos WHERE id=?", (vid,))
    if not v or not v.get("trashed_at"):
        return
    p = Path(v["path"])
    CACHE.drop(p)
    if p.exists():
        ctx.fs.check_trash(p)
        retry(lambda: send2trash(str(p)), attempts=20, delay=0.5)
    ctx.db.x("UPDATE jobs SET output_video_id=NULL WHERE output_video_id=?", (vid,))
    ctx.db.x("UPDATE shots SET picked_video_id=NULL WHERE picked_video_id=?", (vid,))
    ctx.db.x("DELETE FROM videos WHERE id=?", (vid,))
    for sub, name in (("posters", f"{vid}.jpg"), ("sprites", v.get("sprite")), ("peaks", v.get("peaks"))):
        if name:
            try:
                (ctx.paths.cache / sub / name).unlink(missing_ok=True)
            except OSError:
                pass


@router.post("/videos/{vid}/trash", dependencies=[Depends(local_only)])
async def trash(vid: str, request: Request):
    await _trash(ctx_of(request), vid)
    return {"ok": True, "undo_seconds": 8}


@router.post("/videos/{vid}/untrash", dependencies=[Depends(local_only)])
def untrash(vid: str, request: Request):
    ctx = ctx_of(request)
    t = _pending_trash.pop(vid, None)
    if t:
        t.cancel()
    v = ctx.db.one("SELECT id FROM videos WHERE id=?", (vid,))
    if not v:
        raise HTTPException(410, "已经移到回收站了，请到 Windows 回收站里恢复")
    ctx.db.update("videos", "id", vid, {"trashed_at": None})
    ctx.library.publish(added=[vid])
    return {"ok": True}


class FrameBody(BaseModel):
    t: float
    project_id: str | None = None


@router.post("/videos/{vid}/frame")
async def capture_frame(vid: str, body: FrameBody, request: Request):
    ctx = ctx_of(request)
    v = _video(ctx, vid)
    tmp = ctx.paths.tmp / f"frame_{vid}_{int(body.t * 1000)}.png"
    await asyncio.to_thread(media.frame_png, v["path"], body.t, tmp)
    data = tmp.read_bytes()
    try:
        tmp.unlink()
    except OSError:
        pass
    name = f"{Path(v['name']).stem}_{body.t:.2f}s.png"
    a = await asyncio.to_thread(ctx.assets.import_bytes, data, name, "image/png", v["path"], body.project_id or v.get("project_id"), "frame")
    return a


class RerunBody(BaseModel):
    seed: str = "same"         # same | new
    overrides: dict | None = None
    count: int = 1
    backend: str | None = None # default: the machine picked in the composer


@router.post("/videos/{vid}/rerun")
def rerun(vid: str, body: RerunBody, request: Request):
    ctx = ctx_of(request)
    v = _video(ctx, vid)
    spec = None
    if v.get("job_id"):
        j = ctx.db.one("SELECT spec_json FROM jobs WHERE id=?", (v["job_id"],))
        spec = loads(j["spec_json"], None) if j else None
    if spec is None:
        wb = loads(v.get("wb_json"), None) or {}
        params = loads(v.get("params_json"), {}) or {}
        params["prompt"] = v.get("prompt_text")
        base = spec_from_params(params)
        spec = {k: base[k] for k in ("mode", "prompt", "seconds", "aspect", "megapixels", "steps", "attention", "turbo",
                                     "sampler", "scheduler", "seed", "ref_image_size")}
        # imported videos reference files in ComfyUI's input folder: import them as assets (read-only copy)
        refs = []
        for name in base.get("ref_names") or []:
            p = Path(ctx.comfy_main) / "input" / name
            if p.exists():
                a = ctx.assets.import_path(p, v.get("project_id"), "character")
                refs.append({"asset_id": a["id"], "kind": "image"})
        for name in base.get("audio_names") or []:
            p = Path(ctx.comfy_main) / "input" / name
            if p.exists():
                a = ctx.assets.import_path(p, v.get("project_id"), "voice")
                refs.append({"asset_id": a["id"], "kind": "audio"})
        if len(refs) < len(base.get("ref_names") or []):
            raise HTTPException(400, "这个视频用到的参考图在 ComfyUI 的 input 文件夹里找不到了，没法原样重跑")
        spec["refs"] = refs
        _ = wb
    if body.overrides:
        spec.update(body.overrides)
    if body.seed == "new":
        import random
        spec["seed"] = random.randrange(1, 2 ** 48)
    from .jobs import confirm_api
    body.backend=confirm_api(request,body.backend,body.count)
    spec["keep_seed"] = True
    try:
        made, warnings = ctx.engine.create(spec, body.count, {"project_id": v.get("project_id"), "episode_id": v.get("episode_id"),
                                                               "shot_id": v.get("shot_id")}, title=v.get("title"),
                                           seed_policy="fixed" if body.seed == "same" else "random", force=True,
                                           backend=body.backend)
    except Exception as e:
        raise HTTPException(400, str(e))
    return {"jobs": [m["id"] for m in made], "warnings": warnings}


@router.get("/videos/{vid}/spec")
def video_spec(vid: str, request: Request):
    """A composer-ready spec ("编辑后重跑")."""
    ctx = ctx_of(request)
    v = _video(ctx, vid)
    if v.get("job_id"):
        j = ctx.db.one("SELECT spec_json FROM jobs WHERE id=?", (v["job_id"],))
        if j:
            spec = loads(j["spec_json"], {})
            spec["refs"] = [dict(r, **({"asset": ctx.assets.row(r["asset_id"])} if r.get("asset_id") else {})) for r in spec.get("refs", [])]
            return spec
    params = loads(v.get("params_json"), {}) or {}
    params["prompt"] = v.get("prompt_text")
    return spec_from_params(params)


class MarkerBody(BaseModel):
    t: float
    text: str


@router.post("/videos/{vid}/markers")
def add_marker(vid: str, body: MarkerBody, request: Request):
    ctx = ctx_of(request)
    _video(ctx, vid)
    row = {"id": new_id("mk"), "video_id": vid, "t": round(body.t, 3), "text": body.text[:500], "created_at": now_ms()}
    ctx.db.insert("markers", row)
    return row


@router.delete("/videos/{vid}/markers/{mid}")
def del_marker(vid: str, mid: str, request: Request):
    ctx_of(request).db.x("DELETE FROM markers WHERE id=? AND video_id=?", (mid, vid))
    return {"ok": True}


@router.post("/library/scan")
async def scan(request: Request):
    ctx = ctx_of(request)
    if getattr(ctx.library, "scan_now", None):
        n = await ctx.library.scan_now()
        return {"ok": True, "found": n}
    return {"ok": False}


_ = time
