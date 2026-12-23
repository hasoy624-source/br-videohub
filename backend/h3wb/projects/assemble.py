"""Join the picked takes of an episode into one MP4 with real ffmpeg progress.

copy     : stream copy (lossless, fast) when every clip has the same codecs, size and fps
reencode : libx264 veryfast crf 18 / yuv420p / aac 192k / faststart (the parameters of 收片.py);
           clips are scaled/padded to the first clip's size and 24 fps when they differ.
Output goes to data\\exports\\<project>\\ (or a folder the user picked: new files only).
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import subprocess
import time
from pathlib import Path

from ..core.proc import popen_tool, tool_path
from ..db import dumps, loads, new_id, now_ms

log = logging.getLogger("h3wb.export")


def _safe(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|]+', "_", name).strip() or "export"


class Exports:
    def __init__(self, ctx):
        self.ctx = ctx
        self.db = ctx.db
        self.running: dict[str, subprocess.Popen] = {}

    def plan(self, episode_id: str) -> dict:
        ep = self.db.one("SELECT * FROM episodes WHERE id=?", (episode_id,))
        if not ep:
            raise KeyError(episode_id)
        shots = self.db.q("SELECT id, code, title, picked_video_id, seconds FROM shots WHERE episode_id=? ORDER BY position", (episode_id,))
        items, missing, total = [], [], 0.0
        sig = set()
        for s in shots:
            v = self.db.one("SELECT id, path, duration, width, height, fps, vcodec, acodec, a_rate FROM videos WHERE id=?", (s["picked_video_id"],)) if s["picked_video_id"] else None
            if v and Path(v["path"]).exists():
                items.append({"shot_id": s["id"], "code": s["code"], "title": s["title"], "video_id": v["id"], "duration": v["duration"],
                              "poster": f"/api/videos/{v['id']}/poster.jpg"})
                total += v["duration"] or 0
                sig.add((v["width"], v["height"], round(v["fps"] or 0, 2), v["vcodec"], v["acodec"], v["a_rate"]))
            else:
                missing.append({"shot_id": s["id"], "code": s["code"], "title": s["title"]})
        return {"episode": ep, "items": items, "missing": missing, "total_seconds": round(total, 3),
                "copy_ok": len(sig) <= 1 and bool(items)}

    def list(self, project_id: str | None = None) -> list[dict]:
        rows = self.db.q("SELECT * FROM exports" + (" WHERE project_id=?" if project_id else "") + " ORDER BY created_at DESC LIMIT 100",
                         (project_id,) if project_id else ())
        for r in rows:
            r["inputs"] = loads(r.pop("inputs_json", "[]"), [])
        return rows

    async def start(self, episode_id: str | None, video_ids: list[str] | None, mode: str, target_dir: str | None,
                    title: str | None, local: bool) -> dict:
        project_id = None
        if episode_id:
            p = self.plan(episode_id)
            if not p["items"]:
                raise ValueError("这一集还没有采用的片段")
            video_ids = [i["video_id"] for i in p["items"]]
            ep = p["episode"]
            project_id = ep["project_id"]
            proj = self.db.one("SELECT name FROM projects WHERE id=?", (project_id,))
            title = title or f"{proj['name'] if proj else '项目'}_{ep['title']}"
            if mode == "auto":
                mode = "copy" if p["copy_ok"] else "reencode"
        if not video_ids:
            raise ValueError("没有可以拼接的视频")
        if mode == "auto":
            mode = "reencode"
        vids = [self.db.one("SELECT * FROM videos WHERE id=?", (v,)) for v in video_ids]
        vids = [v for v in vids if v and Path(v["path"]).exists()]
        if not vids:
            raise ValueError("视频文件都不在了")
        if not project_id:
            project_id = vids[0].get("project_id")
        stamp = time.strftime("%Y%m%d-%H%M")
        fname = f"{_safe(title or '拼接')}_{stamp}.mp4"
        if target_dir:
            if not local:
                raise PermissionError("导出到别的文件夹只能在这台电脑上操作")
            folder = self.ctx.fs.allow_export_target(target_dir)
        else:
            pslug = (self.db.one("SELECT slug FROM projects WHERE id=?", (project_id,)) or {}).get("slug") if project_id else None
            folder = self.ctx.paths.exports / (pslug or "misc")
        out = folder / fname
        i = 1
        while out.exists():
            out = folder / f"{_safe(title or '拼接')}_{stamp}_{i}.mp4"
            i += 1
        self.ctx.fs.check_write(out, new_only=True) if target_dir else self.ctx.fs.check_write(out)
        eid = new_id("ex")
        self.db.insert("exports", {"id": eid, "project_id": project_id, "episode_id": episode_id, "title": title or "",
                                   "mode": mode, "inputs_json": dumps([v["id"] for v in vids]), "out_path": str(out),
                                   "state": "running", "progress": 0.0, "created_at": now_ms()})
        self.ctx.spawn(self._run(eid, vids, out, mode), f"export-{eid}")
        return self.db.one("SELECT * FROM exports WHERE id=?", (eid,))

    async def _run(self, eid: str, vids: list[dict], out: Path, mode: str) -> None:
        total = sum(float(v.get("duration") or 0) for v in vids) or 1.0
        ep_id = self.db.val("SELECT episode_id FROM exports WHERE id=?", (eid,))
        tmpdir = self.ctx.paths.tmp
        tmp_out = tmpdir / f"{eid}.mp4"
        listfile = tmpdir / f"{eid}.txt"
        listfile.write_text("".join("file '{}'\n".format(str(v["path"]).replace("'", "'\\''")) for v in vids), encoding="utf-8")
        same = len({(v["width"], v["height"], round(v.get("fps") or 0, 2)) for v in vids}) == 1
        ff = tool_path("ffmpeg")
        if mode == "copy":
            args = [ff, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(listfile), "-c", "copy",
                    "-movflags", "+faststart", "-progress", "pipe:1", "-nostats", str(tmp_out)]
        elif same:
            args = [ff, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(listfile), "-c:v", "libx264",
                    "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
                    "-movflags", "+faststart", "-progress", "pipe:1", "-nostats", str(tmp_out)]
        else:
            w, h = vids[0]["width"], vids[0]["height"]
            inputs: list[str] = []
            parts = []
            for i, v in enumerate(vids):
                inputs += ["-i", v["path"]]
                parts.append(f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,fps=24,setsar=1[v{i}];"
                             f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo[a{i}]")
            graph = ";".join(parts) + ";" + "".join(f"[v{i}][a{i}]" for i in range(len(vids))) + f"concat=n={len(vids)}:v=1:a=1[v][a]"
            gfile = tmpdir / f"{eid}.filter"
            gfile.write_text(graph, encoding="utf-8")
            args = [ff, "-y", "-v", "error", *inputs, "-filter_complex_script", str(gfile), "-map", "[v]", "-map", "[a]",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
                    "-movflags", "+faststart", "-progress", "pipe:1", "-nostats", str(tmp_out)]

        def run() -> tuple[int, str]:
            p = popen_tool(args, priority="below_normal")
            self.running[eid] = p
            last = 0.0
            assert p.stdout is not None
            for raw in p.stdout:
                line = raw.decode("utf-8", errors="replace").strip()
                if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
                    try:
                        us = int(line.split("=", 1)[1])
                    except ValueError:
                        continue
                    pct = min(0.99, (us / 1e6) / total)
                    if pct - last >= 0.01:
                        last = pct
                        self.db.update("exports", "id", eid, {"progress": round(pct, 3)})
                        self.ctx.hub.publish("exports", "export.progress", {"id": eid, "episode_id": ep_id, "progress": pct, "state": "running"}, key=f"export:{eid}")
            err = p.stderr.read().decode("utf-8", errors="replace") if p.stderr else ""
            p.wait()
            return p.returncode, err

        rc, err = await asyncio.to_thread(run)
        self.running.pop(eid, None)
        if rc != 0 or not tmp_out.exists():
            self.db.update("exports", "id", eid, {"state": "failed", "error": (err or "ffmpeg 失败")[-800:], "finished_at": now_ms()})
            self.ctx.hub.publish("exports", "export.progress", {"id": eid, "episode_id": ep_id, "state": "failed", "error": err[-300:]}, key=f"export:{eid}")
            return
        out.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.replace(tmp_out, out)
        except OSError:
            import shutil
            shutil.move(str(tmp_out), str(out))
        for f in (listfile, tmpdir / f"{eid}.filter"):
            try:
                f.unlink(missing_ok=True)
            except OSError:
                pass
        extra = {"source": "export", "title": self.db.one("SELECT title FROM exports WHERE id=?", (eid,))["title"]}
        row = self.db.one("SELECT project_id FROM exports WHERE id=?", (eid,))
        if row and row["project_id"]:
            extra["project_id"] = row["project_id"]
        video = None
        try:
            video = await asyncio.to_thread(self.ctx.library.register, out, "export", None, extra)
        except Exception as e:
            log.warning("export registered failed: %s", e)
        st = out.stat()
        self.db.update("exports", "id", eid, {"state": "done", "progress": 1.0, "size": st.st_size,
                                              "duration": video.get("duration") if video else None,
                                              "video_id": video["id"] if video else None, "finished_at": now_ms()})
        self.ctx.hub.publish("exports", "export.progress", {"id": eid, "episode_id": ep_id, "state": "done", "progress": 1.0,
                                                             "video_id": video["id"] if video else None, "path": str(out)}, key=f"export:{eid}")
        if video:
            self.ctx.library.publish(added=[video["id"]])
