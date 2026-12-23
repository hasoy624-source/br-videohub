"""Content-addressed reference assets (images / audio / video) under data\\assets.

Every reference is stored once by sha256. Uploading to ComfyUI uses the content hash as the file
name (``input/workbench/<sha16>.<ext>``), so the same file is never uploaded twice and two
different files can never collide.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import mimetypes
import shutil
from pathlib import Path

from ..db import dumps, loads, new_id, now_ms
from ..library import media

log = logging.getLogger("h3wb.assets")

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
AUDIO_EXT = {".wav", ".mp3", ".flac", ".m4a", ".ogg", ".aac", ".opus"}
VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv"}
MAX_BYTES = 100 * 1024 * 1024


def kind_of(name: str, mime: str | None = None) -> str | None:
    ext = Path(name).suffix.lower()
    if ext in IMAGE_EXT or (mime or "").startswith("image/"):
        return "image"
    if ext in AUDIO_EXT or (mime or "").startswith("audio/"):
        return "audio"
    if ext in VIDEO_EXT or (mime or "").startswith("video/"):
        return "video"
    return None


class Assets:
    def __init__(self, ctx):
        self.ctx = ctx
        self.root = ctx.paths.assets
        self._upload_lock = asyncio.Lock()

    def row(self, asset_id: str) -> dict | None:
        r = self.ctx.db.one("SELECT * FROM assets WHERE id=?", (asset_id,))
        return self._out(r) if r else None

    def by_sha(self, sha: str) -> dict | None:
        r = self.ctx.db.one("SELECT * FROM assets WHERE sha256=?", (sha,))
        return self._out(r) if r else None

    def _out(self, r: dict) -> dict:
        r = dict(r)
        r["tags"] = loads(r.pop("tags_json", "[]"), [])
        r["url"] = f"/api/assets/{r['id']}/file"
        r["thumb"] = f"/api/assets/{r['id']}/thumb.jpg"
        return r

    def path_of(self, a: dict) -> Path:
        return self.root / a["stored_path"]

    def import_bytes(self, data: bytes, name: str, mime: str | None = None, source_path: str | None = None,
                     project_id: str | None = None, role: str | None = None) -> dict:
        if len(data) > MAX_BYTES:
            raise ValueError("文件超过 100 MB")
        kind = kind_of(name, mime)
        if not kind:
            raise ValueError(f"不支持的文件类型：{Path(name).suffix or name}")
        sha = hashlib.sha256(data).hexdigest()
        existing = self.by_sha(sha)
        if existing:
            if existing.get("deleted_at"):
                self.ctx.db.x("UPDATE assets SET deleted_at=NULL WHERE id=?", (existing["id"],))
            if project_id:
                self.link(existing["id"], project_id, role)
            return self.row(existing["id"])
        ext = Path(name).suffix.lower() or (mimetypes.guess_extension(mime or "") or "")
        rel = f"{sha[:2]}/{sha}{ext}"
        dst = self.root / rel
        self.ctx.fs.write_bytes(dst, data)
        w = h = None
        dur = None
        try:
            p = media.probe(dst, timeout=20)
            v = p.get("video") or {}
            w, h = v.get("width"), v.get("height")
            dur = p.get("duration") if kind != "image" else None
        except media.MediaError:
            pass
        row = {"id": new_id("as"), "sha256": sha, "kind": kind, "ext": ext, "size": len(data), "width": w, "height": h,
               "duration": dur, "name": Path(name).name, "stored_path": rel, "source_path": source_path,
               "tags_json": "[]", "created_at": now_ms(), "deleted_at": None}
        self.ctx.db.insert("assets", row)
        if project_id:
            self.link(row["id"], project_id, role)
        return self.row(row["id"])

    def import_path(self, path: str | Path, project_id: str | None = None, role: str | None = None) -> dict:
        p = Path(path)
        if not p.is_file():
            raise FileNotFoundError(f"找不到文件：{p}")
        return self.import_bytes(p.read_bytes(), p.name, source_path=str(p), project_id=project_id, role=role)

    def link(self, asset_id: str, project_id: str, role: str | None = None, display_name: str | None = None) -> None:
        self.ctx.db.x("INSERT INTO asset_links(asset_id, project_id, role, display_name) VALUES(?,?,?,?) "
                      "ON CONFLICT(asset_id, project_id) DO UPDATE SET role=COALESCE(excluded.role, asset_links.role), "
                      "display_name=COALESCE(excluded.display_name, asset_links.display_name)",
                      (asset_id, project_id, role or "other", display_name))

    def list(self, project_id: str | None = None, kind: str | None = None, q: str | None = None, limit: int = 300) -> list[dict]:
        sql = "SELECT a.* FROM assets a"
        args: list = []
        where = ["a.deleted_at IS NULL"]
        if project_id:
            sql += " JOIN asset_links l ON l.asset_id=a.id"
            where.append("l.project_id=?")
            args.append(project_id)
        if kind:
            where.append("a.kind=?")
            args.append(kind)
        if q:
            where.append("a.name LIKE ?")
            args.append(f"%{q}%")
        sql += " WHERE " + " AND ".join(where) + " ORDER BY a.created_at DESC LIMIT ?"
        args.append(limit)
        rows = [self._out(r) for r in self.ctx.db.q(sql, args)]
        if rows:
            ids = [r["id"] for r in rows]
            qs = ",".join("?" * len(ids))
            links = self.ctx.db.q(f"SELECT l.*, p.name AS project_name FROM asset_links l JOIN projects p ON p.id=l.project_id WHERE l.asset_id IN ({qs})", ids)
            used = self.ctx.db.q(f"SELECT asset_id, COUNT(*) AS n FROM shot_refs WHERE asset_id IN ({qs}) GROUP BY asset_id", ids)
            by_links: dict = {}
            for l in links:
                by_links.setdefault(l["asset_id"], []).append({"project_id": l["project_id"], "project_name": l["project_name"],
                                                               "role": l["role"], "display_name": l["display_name"]})
            by_used = {u["asset_id"]: u["n"] for u in used}
            for r in rows:
                r["projects"] = by_links.get(r["id"], [])
                r["used_in_shots"] = by_used.get(r["id"], 0)
        return rows

    def thumb_path(self, a: dict) -> Path | None:
        if a["kind"] == "audio":
            return None
        t = self.ctx.paths.cache / "thumbs" / f"{a['sha256'][:24]}.jpg"
        if not t.exists():
            try:
                media.thumb(self.path_of(a), t)
            except media.MediaError:
                return None
        return t

    def soft_delete(self, asset_id: str) -> None:
        self.ctx.db.x("UPDATE assets SET deleted_at=? WHERE id=?", (now_ms(), asset_id))

    # ---- ComfyUI upload ------------------------------------------------------------------------------
    def comfy_name_for(self, a: dict) -> str:
        return f"workbench/{a['sha256'][:16]}{a['ext']}"

    async def ensure_uploaded(self, a: dict, backend=None) -> str:
        """Return the LoadImage/LoadAudio value for this asset on that machine, uploading it if needed.

        Local: the file in ComfyUI's input folder is checked directly. Cloud: uploaded once per connection
        (the cloud input folder can be wiped when the machine is re-created)."""
        name = self.comfy_name_for(a)
        bid = getattr(backend, "id", "local") or "local"
        async with self._upload_lock:
            if bid == "local":
                local_input = Path(self.ctx.comfy_main) / "input" / name
                if local_input.exists() and local_input.stat().st_size == a["size"]:
                    return name
                comfy = self.ctx.comfy
            else:
                comfy = backend.comfy
                seen = getattr(backend, "uploaded", None)
                session = (backend.session_row, id(comfy.client))
                if seen is not None and (a["sha256"], session) in seen:
                    return name
            if comfy is None:
                raise RuntimeError("ComfyUI 还没连接")
            res = await comfy.client.upload(self.path_of(a), Path(name).name, subfolder="workbench")
            got = f"{res.get('subfolder') or 'workbench'}/{res.get('name')}"
            self.ctx.db.upsert("comfy_uploads", {"backend": bid, "sha256": a["sha256"], "comfy_name": got,
                                                 "uploaded_at": now_ms()}, "backend, sha256")
            if bid != "local":
                if getattr(backend, "uploaded", None) is None:
                    backend.uploaded = set()
                backend.uploaded.add((a["sha256"], (backend.session_row, id(comfy.client))))
            return got

    def copy_to(self, a: dict, dst: Path) -> None:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.path_of(a), dst)

    def update(self, asset_id: str, fields: dict) -> dict | None:
        allowed = {}
        if "name" in fields:
            allowed["name"] = str(fields["name"])[:200]
        if "tags" in fields:
            allowed["tags_json"] = dumps([str(t)[:40] for t in fields["tags"]][:30])
        if allowed:
            self.ctx.db.update("assets", "id", asset_id, allowed)
        return self.row(asset_id)
