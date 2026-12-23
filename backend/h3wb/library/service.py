"""Video library: register files in place (never copied), recover generation parameters from
the MP4's embedded ComfyUI graph, posters now and heavier analysis in a low-priority worker."""
from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path

from ..core.fsguard import norm
from ..db import dumps, loads, new_id, now_ms
from ..graphs.inspect import extract_params
from . import media

log = logging.getLogger("h3wb.library")

VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv"}


def path_key(p: str | os.PathLike) -> str:
    return norm(p)


class Library:
    def __init__(self, ctx):
        self.ctx = ctx
        self.db = ctx.db
        self._lock = asyncio.Lock()
        self.analysis = None          # set by the analysis worker (M3)

    # ---- roots ------------------------------------------------------------------------------------
    def roots(self) -> list[Path]:
        if self.ctx.library_roots_override:
            return [Path(p) for p in self.ctx.library_roots_override]
        return [Path(p) for p in self.ctx.settings.get("library", "roots", default=[]) if p]

    def root_of(self, p: Path) -> Path | None:
        for r in self.roots():
            try:
                p.relative_to(r)
                return r
            except ValueError:
                continue
        return None

    # ---- register -----------------------------------------------------------------------------------
    def get(self, video_id: str) -> dict | None:
        return self.db.one("SELECT * FROM videos WHERE id=?", (video_id,))

    def by_path(self, p: str | os.PathLike) -> dict | None:
        return self.db.one("SELECT * FROM videos WHERE path_key=?", (path_key(p),))

    def register(self, path: str | os.PathLike, source: str = "scan", job: dict | None = None,
                 extra: dict | None = None) -> dict:
        """Probe + upsert one video. Safe to call repeatedly (keeps ratings/notes)."""
        p = Path(path)
        st = p.stat()
        info = media.probe(p)
        tags = info.get("tags") or {}
        graph = media.embedded_json(tags, "prompt")
        wb = media.embedded_json(tags, "workbench")
        params = extract_params(graph) if graph else {}
        v = info.get("video") or {}
        a = info.get("audio") or {}
        existing = self.by_path(p)
        root = self.root_of(p)
        rel_folder = ""
        if root:
            try:
                rel_folder = str(p.parent.relative_to(root)).replace("\\", "/")
                if rel_folder == ".":
                    rel_folder = ""
            except ValueError:
                rel_folder = ""
        row = {
            "path": str(p), "path_key": path_key(p), "root": str(root) if root else None, "folder": rel_folder or p.parent.name,
            "name": p.name, "size": st.st_size, "mtime": int(st.st_mtime * 1000), "ctime": int(st.st_ctime * 1000),
            "container": info.get("container"), "vcodec": v.get("codec"), "vprofile": v.get("profile"),
            "pix_fmt": v.get("pix_fmt"), "width": v.get("width"), "height": v.get("height"), "fps": v.get("fps"),
            "frames": v.get("frames"), "duration": info.get("duration"), "bitrate": info.get("bitrate"),
            "acodec": a.get("codec"), "a_rate": a.get("sample_rate"), "a_channels": a.get("channels"),
            "probe_json": dumps({k: info[k] for k in ("container_long", "video", "audio")}),
            "mode": params.get("mode"), "prompt_text": params.get("prompt"),
            "params_json": dumps({k: val for k, val in params.items() if k not in ("prompt",)}) if params else None,
            "wb_json": dumps(wb) if wb else None, "indexed_at": now_ms(), "missing": 0,
        }
        if job:
            row.update({"source": "workbench", "job_id": job["id"], "project_id": job.get("project_id"),
                        "episode_id": job.get("episode_id"), "shot_id": job.get("shot_id"),
                        "comfy_prompt_id": job.get("prompt_id"),
                        "started_at": job.get("started_at"), "finished_at": job.get("finished_at"),
                        "run_seconds": ((job["finished_at"] - job["started_at"]) / 1000) if job.get("finished_at") and job.get("started_at") else None,
                        "run_exact": 1})
            if job.get("title"):
                row["title"] = job["title"]
        elif wb and not (existing and existing.get("job_id")):
            row.update({"project_id": wb.get("project_id"), "episode_id": wb.get("episode_id"), "shot_id": wb.get("shot_id")})
        if extra:
            row.update(extra)
        if existing:
            keep = {k: val for k, val in row.items() if not (k in ("source",) and existing.get("source") == "workbench")}
            if existing.get("job_id") and not job:
                for k in ("job_id", "project_id", "episode_id", "shot_id", "run_seconds", "run_exact", "started_at", "finished_at", "title"):
                    keep.pop(k, None)
            self.db.update("videos", "id", existing["id"], keep)
            vid = existing["id"]
        else:
            row.setdefault("source", source)
            row["id"] = new_id("v")
            self.db.insert("videos", row)
            vid = row["id"]
        out = self.get(vid)
        if out and not out.get("poster"):
            self.ensure_poster(out)
            out = self.get(vid)
        return out

    def ensure_poster(self, v: dict) -> str | None:
        dst = self.ctx.paths.cache / "posters" / f"{v['id']}.jpg"
        if not dst.exists():
            try:
                media.poster(v["path"], dst, duration=v.get("duration"))
            except (media.MediaError, OSError) as e:
                log.info("poster failed for %s: %s", v["path"], e)
                return None
        self.db.update("videos", "id", v["id"], {"poster": dst.name})
        return dst.name

    def publish(self, added: list[str] | None = None, updated: list[str] | None = None, removed: list[str] | None = None) -> None:
        self.ctx.hub.publish("library", "library.changed", {"added": added or [], "updated": updated or [], "removed": removed or []})

    # ---- scanning ------------------------------------------------------------------------------------------
    def _walk(self) -> dict[str, tuple[str, int, int]]:
        """path_key -> (path, size, mtime_ms) for every video under the roots (skips files still being written)."""
        out: dict[str, tuple[str, int, int]] = {}
        now = time.time()
        for root in self.roots():
            if not root.exists():
                continue
            stack = [root]
            while stack:
                d = stack.pop()
                try:
                    with os.scandir(d) as it:
                        for e in it:
                            try:
                                if e.is_dir(follow_symlinks=False):
                                    if not e.name.startswith((".", "_previews")):
                                        stack.append(Path(e.path))
                                elif Path(e.name).suffix.lower() in VIDEO_EXT:
                                    st = e.stat()
                                    if now - st.st_mtime < 10:
                                        continue
                                    out[path_key(e.path)] = (e.path, st.st_size, int(st.st_mtime * 1000))
                            except OSError:
                                continue
                except OSError:
                    continue
        return out

    async def scan_now(self) -> int:
        async with self._lock:
            files = await asyncio.to_thread(self._walk)
            known = {r["path_key"]: r for r in self.db.q("SELECT id, path_key, size, mtime, missing, source FROM videos")}
            added, updated, removed = [], [], []
            for key, (p, size, mtime) in files.items():
                k = known.get(key)
                if k and k["size"] == size and k["mtime"] == mtime and not k["missing"]:
                    continue
                try:
                    v = await asyncio.to_thread(self.register, p, "scan")
                except Exception as e:
                    log.info("index failed for %s: %s", p, e)
                    continue
                (updated if k else added).append(v["id"])
                if self.analysis:
                    self.analysis.enqueue(v["id"], priority=2 if not k else 3)
            for key, k in known.items():
                if key not in files and not k["missing"]:
                    # only mark as missing when the file is really gone (not just outside the roots)
                    row = self.db.one("SELECT path FROM videos WHERE id=?", (k["id"],))
                    if row and not Path(row["path"]).exists():
                        self.db.update("videos", "id", k["id"], {"missing": 1})
                        removed.append(k["id"])
            if added or updated or removed:
                await asyncio.to_thread(self.backfill_from_logs)
                self.publish(added, updated, removed)
            return len(added)

    async def _scan_loop(self) -> None:
        await asyncio.sleep(1.5)
        while True:
            try:
                await self.scan_now()
            except Exception:
                log.exception("scan failed")
            await asyncio.sleep(float(self.ctx.settings.get("library", "scan_interval_s", default=60) or 60))

    # ---- run times + ETA samples from ComfyUI logs ----------------------------------------------------------------
    def backfill_from_logs(self) -> int:
        from ..comfy.logparse import log_files, parse_file
        from ..graphs.canvas import tokens as tok
        from ..graphs.build import family_of
        if self.ctx.demo:
            return 0
        port = self.ctx.comfy.port if self.ctx.comfy else 8188
        for f in log_files(Path(self.ctx.comfy_main), port):
            for run in parse_file(f):
                key = f"{run['finished_at']}"
                self.db.upsert("log_runs", {"run_key": key, "finished_at": run["finished_at"], "seconds": run["seconds"],
                                            "steps": run.get("steps"), "s_per_it": run.get("s_per_it"),
                                            "sampling_s": run.get("sampling_s"), "log_file": run["log_file"]}, "run_key")
        runs = self.db.q("SELECT * FROM log_runs ORDER BY finished_at")
        if not runs:
            return 0
        vids = self.db.q("SELECT id, mtime, params_json, run_seconds, run_exact, frames, width, height FROM videos "
                         "WHERE job_id IS NULL AND missing=0")
        matched = 0
        for v in vids:
            best, gap = None, 15_000
            for r in runs:
                d = abs(r["finished_at"] - v["mtime"])
                if d < gap:
                    best, gap = r, d
            if not best:
                continue
            if not v.get("run_exact"):
                self.db.update("videos", "id", v["id"], {"run_seconds": best["seconds"], "run_exact": 0,
                                                         "finished_at": best["finished_at"],
                                                         "started_at": int(best["finished_at"] - best["seconds"] * 1000)})
            p = loads(v.get("params_json"), {}) or {}
            if best.get("s_per_it") and v.get("frames") and v.get("width") and p.get("mode"):
                n_refs = len(p.get("refs") or [])
                fam = family_of(p["mode"], p.get("attention") or "dense", bool(p.get("turbo")))
                derived = {"frames": v["frames"], "width": v["width"], "height": v["height"], "n_images": n_refs,
                           "steps": best.get("steps") or p.get("steps"),
                           "tokens": tok(v["frames"], v["width"], v["height"], [(v["width"], v["height"])] * n_refs)}
                sampling = best.get("sampling_s") or 0
                decode = max(0.0, best["seconds"] - sampling - 14) if sampling else None
                if self.ctx.engine:
                    self.ctx.engine.eta.add_sample(f"log:{best['run_key']}", "log", fam, derived,
                                                   {"decode": decode, "prep": None, "load": None, "save": None},
                                                   best["s_per_it"], best["seconds"], False)
            matched += 1
        return matched

    # ---- lifecycle -----------------------------------------------------------------------------------------
    async def start(self) -> None:
        from .analysis import Analysis
        self.analysis = Analysis(self.ctx, self)
        self.ctx.spawn(self.analysis.run(), "analysis")
        self.ctx.spawn(self._scan_loop(), "library-scan")
        self.analysis.enqueue_stale()

    def stop(self) -> None:
        pass
