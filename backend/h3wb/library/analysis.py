"""Low-priority analysis worker: hover-scrub sprite, waveform peaks, scene cuts, speech intervals.

One worker, IDLE-priority ffmpeg with 2 threads. Order: videos the user opens, new outputs, then old
imports. It pauses while free commit memory is under 3 GB (so it never adds risk to a running job).
"""
from __future__ import annotations

import asyncio
import heapq
import itertools
import json
import logging
import time
from pathlib import Path

from ..db import dumps, now_ms
from . import media

log = logging.getLogger("h3wb.analysis")
VERSION = 1
GB = 1024 ** 3


class Analysis:
    def __init__(self, ctx, library):
        self.ctx = ctx
        self.lib = library
        self.heap: list = []
        self.queued: dict[str, int] = {}
        self.seq = itertools.count()
        self.wake = asyncio.Event()
        self.current: str | None = None
        self.done = 0

    def enqueue(self, vid: str, priority: int = 2, force: bool = False) -> None:
        if force:
            self.ctx.db.update("videos", "id", vid, {"analysis_version": 0, "analysis_state": "queued"})
        old = self.queued.get(vid)
        if old is not None and old <= priority:
            return
        self.queued[vid] = priority
        heapq.heappush(self.heap, (priority, next(self.seq), vid))
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop is self.ctx.hub.loop:
            self.wake.set()
        elif self.ctx.hub.loop:
            self.ctx.hub.loop.call_soon_threadsafe(self.wake.set)

    def enqueue_stale(self) -> int:
        rows = self.ctx.db.q("SELECT id FROM videos WHERE trashed_at IS NULL AND missing=0 AND analysis_version < ? "
                             "ORDER BY COALESCE(finished_at, mtime) DESC", (VERSION,))
        for r in rows:
            self.enqueue(r["id"], priority=3)
        return len(rows)

    def status(self) -> dict:
        return {"pending": len(self.queued), "current": self.current, "done": self.done}

    async def run(self) -> None:
        while True:
            if not self.heap:
                self.wake.clear()
                await self.wake.wait()
                continue
            s = self.ctx.sampler.latest if self.ctx.sampler else None
            if s and (s["commit_limit"] - s["commit_used"]) < 3 * GB:
                await asyncio.sleep(10)
                continue
            prio, _, vid = heapq.heappop(self.heap)
            if self.queued.get(vid) != prio:
                continue
            self.queued.pop(vid, None)
            self.current = vid
            try:
                await asyncio.to_thread(self._analyze, vid)
                self.done += 1
                self.lib.publish(updated=[vid])
            except Exception as e:
                log.info("analysis failed for %s: %s", vid, e)
                self.ctx.db.update("videos", "id", vid, {"analysis_state": "failed", "analysis_version": VERSION})
            finally:
                self.current = None
            self.ctx.hub.publish("library", "analysis.progress", self.status(), key="analysis.progress")
            await asyncio.sleep(0.05)

    def _analyze(self, vid: str) -> None:
        v = self.ctx.db.one("SELECT * FROM videos WHERE id=?", (vid,))
        if not v or v.get("trashed_at"):
            return
        p = Path(v["path"])
        if not p.exists():
            self.ctx.db.update("videos", "id", vid, {"missing": 1})
            return
        self.ctx.db.update("videos", "id", vid, {"analysis_state": "running"})
        dur = float(v.get("duration") or 0) or 1.0
        cache = self.ctx.paths.cache
        fields: dict = {}
        if not v.get("poster"):
            self.lib.ensure_poster(v)
        n = 24 if dur >= 6 else 16
        sp = cache / "sprites" / f"{vid}.jpg"
        info = media.sprite(p, sp, dur, n=n, cols=8, width=240)
        fields.update({"sprite": sp.name, "sprite_cols": info["cols"], "sprite_rows": info["rows"], "sprite_n": info["n"]})
        if v.get("acodec"):
            pk = media.peaks(p, bins=800)
            pf = cache / "peaks" / f"{vid}.json"
            pf.write_text(json.dumps(pk), encoding="utf-8")
            fields["peaks"] = pf.name
            try:
                fields["speech_json"] = dumps(media.speech_intervals(p, dur))
            except media.MediaError:
                pass
        fields["cuts_json"] = dumps(media.scene_cuts(p))
        fields.update({"analysis_state": "done", "analysis_version": VERSION})
        self.ctx.db.update("videos", "id", vid, fields)
