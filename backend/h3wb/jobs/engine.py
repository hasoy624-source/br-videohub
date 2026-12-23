"""The job engine: a persistent queue in SQLite that feeds each compute backend one job at a time.

States: queued (hold flag) -> preparing -> submitting -> submitted -> running -> finalizing ->
succeeded | failed | cancelled | lost (+ cancelling).

- Every job names its backend ("local" = this PC, or a cloud machine). Each backend is a lane with its
  own active job, loaded model and ETA model, so this PC and a cloud machine run side by side.
- The job row (with its pre-generated prompt_id) is saved BEFORE POST /prompt, so a crash or a
  timeout can never lose or duplicate a job: reconciliation asks GET /api/jobs/{id}.
- Every job writes to its own output prefix, so a result can be recovered even when ComfyUI's
  in-memory history is gone. Cloud outputs are downloaded through /view into data\\cloud.
- Only events for our own prompt_ids are routed (fixed client_id websocket per backend).
- The resource guard (games, memory) only gates the local lane.
"""
from __future__ import annotations

import asyncio
import glob
import json
import logging
import os
import random
import time
import uuid
from pathlib import Path

from ..comfy.client import ComfyError, DownloadMismatch
from ..comfy.errors import explain_execution_error, explain_rejection
from ..db import dumps, loads, new_id, now_ms
from ..graphs.build import BuildError, build, normalize, quick_derive, title_from_prompt
from ..graphs.inspect import extract_params
from .eta import Eta
from .guard import Guard
from .tracker import Tracker

log = logging.getLogger("h3wb.engine")

ACTIVE = ("preparing", "submitting", "submitted", "running", "cancelling", "finalizing")
TERMINAL = ("succeeded", "failed", "cancelled", "lost")
SUMMARY_COLS = ("id, project_id, episode_id, shot_id, batch_id, title, mode, state, hold, priority, position, attempt, "
                "retry_of, prompt_id, created_at, queued_at, submitted_at, started_at, first_step_at, sampling_end_at, "
                "finished_at, steps_total, steps_done, error_kind, error_json, output_video_id, derived_json, eta_json, "
                "resources_json, spec_json, backend, updated_at")


class Lane:
    """Per-backend dispatch state."""

    def __init__(self) -> None:
        self.loaded_unet: str | None = None
        self.last_prep_key: str | None = None
        self.restarts_seen = 0
        self.freed_for: str | None = None
        self.idle_since: float | None = None


def job_out(r: dict, full: bool = False) -> dict:
    out = {k: v for k, v in r.items() if not k.endswith("_json")}
    for k in ("spec", "derived", "eta", "error", "resources", "phases", "step_times", "warnings", "cold", "phase_map",
              "cached_nodes", "resource_series"):
        if f"{k}_json" in r:
            out[k] = loads(r.get(f"{k}_json"), None)
    if not full:
        out.pop("resource_series", None)
        out.pop("phase_map", None)
    out["hold"] = bool(r.get("hold"))
    out["terminal"] = r.get("state") in TERMINAL
    return out


class Engine:
    def __init__(self, ctx):
        self.ctx = ctx
        self.db = ctx.db
        self.eta = Eta(ctx.db)                  # this PC; cloud machines get their own (eta_for)
        self.etas: dict[str, Eta] = {"local": self.eta}
        self.guard = Guard(ctx)
        self.trackers: dict[str, Tracker] = {}
        self.job_backend: dict[str, str] = {}
        self.cloud_t0: dict[str, float] = {}
        self.by_prompt: dict[str, str] = {}
        self.outputs: dict[str, dict] = {}
        self.previews: dict[str, bytes] = {}
        self.cancel_requested: set[str] = set()
        self.finalizing: set[str] = set()
        self.lanes: dict[str, Lane] = {}
        self.wake = asyncio.Event()
        self.guard_state: dict = {"blocked": False, "reasons": [], "codes": []}
        self._last_queue_blob = ""
        self._queue_dirty = True
        self._last_free_check = time.time()

    # compatibility: the local lane's loaded model
    @property
    def loaded_unet(self) -> str | None:
        return self.lane("local").loaded_unet

    def lane(self, bid: str) -> Lane:
        ln = self.lanes.get(bid)
        if ln is None:
            ln = self.lanes[bid] = Lane()
        return ln

    def backend(self, bid: str | None):
        comp = getattr(self.ctx, "compute", None)
        return comp.get(bid or "local") if comp else None

    def eta_for(self, bid: str | None) -> Eta:
        bid = bid or "local"
        e = self.etas.get(bid)
        if e is None:
            be = self.backend(bid)
            e = self.etas[bid] = Eta(self.db, backend=bid, speed=be.speed if be else 1.0, base=self.eta,
                                     label=be.name if be else bid)
        return e

    # ---- lifecycle --------------------------------------------------------------------------------------
    def attach(self, be) -> None:
        """Route one backend's ComfyUI events into the engine (called for every backend, also added later)."""
        from ..graphs.inspect import describe
        c = be.comfy
        bid = be.id
        c.listen(lambda t, d, bid=bid: self.on_event(t, d, bid))
        c.listen_binary(lambda fmt, img, meta, bid=bid: self.on_preview(fmt, img, meta, bid))
        c.on_connect(lambda ok, bid=bid: self.on_connect(ok, bid))
        c.owns = lambda pid: self.by_prompt.get(pid)
        c.describe_graph = describe
        c.estimate_graph = lambda g, bid=bid: self.estimate_external(g, bid)
        self.lane(bid)
        self.etas.pop(bid, None) if bid != "local" else None

    async def start(self) -> None:
        comp = getattr(self.ctx, "compute", None)
        if comp is not None:
            comp.added_hooks.append(self.attach)
            for be in list(comp.backends.values()):
                self.attach(be)
        for r in self.db.q("SELECT * FROM jobs WHERE state IN (%s)" % ",".join("?" * len(ACTIVE)), ACTIVE):
            if r.get("backend")=="video-api": continue
            if r.get("prompt_id"):
                self.by_prompt[r["prompt_id"]] = r["id"]
                self._make_tracker(r)
        self.ctx.spawn(self._dispatch_loop(), "engine-dispatch")
        self.ctx.spawn(self._ticker(), "engine-ticker")

    def stop(self) -> None:
        pass

    @property
    def paused(self) -> bool:
        return bool(self.ctx.settings.get("queue", "paused", default=False))

    def settings_changed(self) -> None:
        self._queue_dirty = True
        self.wake.set()

    # ---- helpers ------------------------------------------------------------------------------------------
    def job(self, jid: str) -> dict | None:
        return self.db.one("SELECT * FROM jobs WHERE id=?", (jid,))

    def _update(self, jid: str, publish: bool = True, **fields) -> dict | None:
        fields["updated_at"] = now_ms()
        self.db.update("jobs", "id", jid, fields)
        r = self.job(jid)
        if publish and r:
            self._publish_job(r)
        self._queue_dirty = True
        return r

    def _publish_job(self, r: dict) -> None:
        self.ctx.hub.publish("jobs", "job.update", {"id": r["id"], "state": r["state"], "terminal": r["state"] in TERMINAL,
                                                     "title": r.get("title"), "video_id": r.get("output_video_id"),
                                                     "error": loads(r.get("error_json"), None), "shot_id": r.get("shot_id"),
                                                     "project_id": r.get("project_id")})

    def _active(self, bid: str | None = None) -> list[dict]:
        q = "SELECT * FROM jobs WHERE state IN (%s)" % ",".join("?" * len(ACTIVE))
        args: list = list(ACTIVE)
        if bid:
            q += " AND backend=?"
            args.append(bid)
        return self.db.q(q + " ORDER BY submitted_at", args)

    def _next_queued(self, bid: str = "local") -> dict | None:
        return self.db.one("SELECT * FROM jobs WHERE state='queued' AND hold=0 AND backend=? ORDER BY priority DESC, position ASC LIMIT 1",
                           (bid,))

    def _make_tracker(self, r: dict) -> Tracker:
        derived = loads(r.get("derived_json"), {}) or {}
        pm = loads(r.get("phase_map_json"), {}) or {}
        sampler = next((n for n, p in pm.items() if p == "sample"), "")
        self.job_backend[r["id"]] = r.get("backend") or "local"
        est = loads(r.get("eta_json"), {}) or self.eta_for(r.get("backend")).estimate(derived)
        cold = (loads(r.get("cold_json"), {}) or {}).get("unet", False)
        tr = Tracker(r["id"], derived, pm, sampler, est, cold_unet=cold)
        if r.get("started_at"):
            tr.started_at = r["started_at"] / 1000
            tr.phase = "prep"
            tr.phase_t["prep"] = tr.started_at
        self.trackers[r["id"]] = tr
        return tr

    # ---- creation -----------------------------------------------------------------------------------------
    def _ref_sizes(self, spec: dict) -> list[tuple[int, int]]:
        sizes = []
        for ref in spec.get("refs", []):
            if ref.get("kind", "image") != "image":
                continue
            a = self.ctx.assets.row(ref["asset_id"]) if ref.get("asset_id") else None
            sizes.append((int(a.get("width") or 0), int(a.get("height") or 0)) if a else (0, 0))
        return sizes

    def _available(self, bid: str | None):
        be = self.backend(bid)
        oi = be.objinfo if be else self.ctx.objinfo
        return oi.summary() if oi and oi.data else None

    def validate_spec(self, spec: dict, bid: str | None = None) -> tuple[dict, list[dict]]:
        """Normalize and dry-run build with placeholder names to surface warnings (no upload)."""
        if bid=="video-api": return self.ctx.compute.video.prepare(spec)
        if spec.get("video_api"):
            spec={k:v for k,v in spec.items() if k!="video_api"}
        s = normalize(spec)
        refs = []
        for r in spec.get("refs", []):
            a = self.ctx.assets.row(r.get("asset_id", "")) if r.get("asset_id") else None
            if not a:
                raise BuildError("参考素材不存在或已删除")
            refs.append({"kind": a["kind"] if a["kind"] != "video" else "video", "name": f"workbench/{a['sha256'][:16]}{a['ext']}",
                         "w": a.get("width"), "h": a.get("height"), "asset_id": a["id"]})
        if any(r["kind"] == "video" for r in refs):
            raise BuildError("参考视频暂不支持（只支持参考图和参考音频）")
        res = build({**s, "refs": refs}, available=self._available(bid))
        s["refs"] = [{"asset_id": r["asset_id"], "kind": r["kind"]} for r in refs]
        for k in ("turbo_steps",):
            if spec.get(k):
                s[k] = spec[k]
        return s, res.warnings

    def resolve_backend(self, backend: str | None) -> str:
        comp = getattr(self.ctx, "compute", None)
        bid = backend or (comp.default_id() if comp else "local")
        if comp is not None and bid not in comp.backends:
            raise BuildError("没有这台算力（可能已经被移除）")
        return bid

    def derive(self,s,bid):
        if bid=="video-api":
            o=s["video_api"]
            return {"family":o["title"],"unet":o["model"],"seconds_actual":s["seconds"],"steps":0}
        return quick_derive(s,self._ref_sizes(s))

    def create(self, spec: dict, count: int = 1, target: dict | None = None, title: str | None = None,
               seed_policy: str | None = None, front: bool = False, force: bool = False,
               backend: str | None = None) -> tuple[list[dict], list[dict]]:
        bid = self.resolve_backend(backend)
        s, warnings = self.validate_spec(spec, bid)
        blocks = [w for w in warnings if w.get("level") == "block"]
        if blocks and not force:
            raise BlockedError(blocks, warnings)
        count = max(1, min(8, int(count or 1)))
        policy = seed_policy or self.ctx.settings.get("defaults", "seed_policy", default="random")
        base_seed = int(spec.get("seed") if spec.get("seed") not in (None, "") else self.ctx.settings.get("defaults", "seed", default=20261114))
        target = target or {}
        pos_row = self.db.one("SELECT MIN(position) AS lo, MAX(position) AS hi FROM jobs WHERE state='queued'") or {}
        lo, hi = pos_row.get("lo"), pos_row.get("hi")
        batch = new_id("b") if count > 1 else None
        made = []
        shot = self.db.one("SELECT code, title FROM shots WHERE id=?", (target.get("shot_id"),)) if target.get("shot_id") else None
        name = title or (f"{shot['code']} {shot['title']}".strip() if shot else title_from_prompt(s["prompt"]))
        for i in range(count):
            if policy == "random" and not spec.get("keep_seed"):
                seed = random.randrange(1, 2 ** 48)
            else:
                seed = base_seed + i
            js = {**s, "seed": seed}
            jid = new_id("j")
            if front:
                position = (lo if lo is not None else 0) - (count - i)
            else:
                position = (hi if hi is not None else 0) + i + 1
            row = {"id": jid, "project_id": target.get("project_id"), "episode_id": target.get("episode_id"),
                   "shot_id": target.get("shot_id"), "batch_id": batch, "title": name + (f" #{i + 1}" if count > 1 else ""),
                   "mode": js["mode"], "spec_json": dumps(js), "state": "queued", "hold": 0, "priority": 0,
                   "position": float(position), "attempt": 0, "created_at": now_ms(), "queued_at": now_ms(),
                   "derived_json": dumps(self.derive(js,bid)), "warnings_json": dumps(warnings),
                   "backend": bid, "updated_at": now_ms()}
            self.db.insert("jobs", row)
            made.append(self.job(jid))
        for r in made:
            self._publish_job(r)
        self._queue_dirty = True
        self.wake.set()
        return made, warnings

    # ---- queue operations ----------------------------------------------------------------------------------------
    def reorder(self, ids: list[str]) -> None:
        with self.db.tx():
            for i, jid in enumerate(ids):
                self.db.x("UPDATE jobs SET position=?, updated_at=? WHERE id=? AND state='queued'", (float(i + 1), now_ms(), jid))
        self._queue_dirty = True

    def to_top(self, jid: str) -> None:
        lo = self.db.val("SELECT MIN(position) FROM jobs WHERE state='queued'", default=0)
        self._update(jid, position=float(lo) - 1)

    def set_hold(self, jid: str, hold: bool) -> None:
        self._update(jid, hold=1 if hold else 0)
        self.wake.set()

    def update_spec(self, jid: str, spec: dict) -> dict:
        r = self.job(jid)
        if not r or r["state"] != "queued":
            raise ValueError("只有还在排队的任务可以改参数")
        old = loads(r["spec_json"], {})
        s, warnings = self.validate_spec({**old, **spec}, r.get("backend"))
        s["seed"] = spec.get("seed", old.get("seed"))
        return self._update(jid, spec_json=dumps(s), derived_json=dumps(self.derive(s,r.get("backend"))),
                            warnings_json=dumps(warnings), mode=s["mode"])

    def set_backend(self, jid: str, backend: str) -> dict:
        """Move a queued job to another machine (e.g. the cloud machine is off)."""
        r = self.job(jid)
        if not r or r["state"] != "queued":
            raise ValueError("只有还在排队的任务可以换算力")
        bid = self.resolve_backend(backend)
        spec=loads(r["spec_json"],{})
        spec,warnings=self.validate_spec(spec,bid)
        r = self._update(jid, backend=bid,spec_json=dumps(spec),derived_json=dumps(self.derive(spec,bid)),warnings_json=dumps(warnings))
        self.wake.set()
        return r

    def delete(self, jid: str) -> None:
        r = self.job(jid)
        if not r:
            return
        if r["state"] in ACTIVE:
            raise ValueError("正在运行的任务不能删除，请先取消")
        self.db.x("DELETE FROM jobs WHERE id=?", (jid,))
        self.ctx.hub.publish("jobs", "job.update", {"id": jid, "state": "deleted", "terminal": True})
        self._queue_dirty = True

    def clear_history(self, older_than_ms: int | None = None) -> int:
        q = "DELETE FROM jobs WHERE state IN ('succeeded','failed','cancelled','lost')"
        args: list = []
        if older_than_ms:
            q += " AND finished_at < ?"
            args.append(older_than_ms)
        n = self.db.x(q, args)
        self._queue_dirty = True
        return n

    async def cancel(self, jid: str, reason: str | None = None) -> dict | None:
        r = self.job(jid)
        if not r:
            return None
        if r["state"] == "queued":
            return self._terminal(jid, "cancelled", {"kind": "cancelled", "title": "已取消", "message": reason or "排队中取消"})
        if r["state"] in TERMINAL:
            return r
        if r.get("backend")=="video-api":
            raise ValueError("已提交给视频服务商，当前接口不支持中途取消")
        pid = r.get("prompt_id")
        self.cancel_requested.add(jid)
        if r["state"] == "preparing" or not pid:
            return self._terminal(jid, "cancelled", {"kind": "cancelled", "title": "已取消", "message": reason or ""})
        be = self.backend(r.get("backend"))
        comfy = be.comfy if be else self.ctx.comfy
        try:
            await comfy.client.cancel(pid)
        except ComfyError:
            if not comfy.online:
                return self._terminal(jid, "cancelled", {"kind": "cancelled", "title": "已取消",
                                                         "message": "ComfyUI 离线" if not (be and be.remote) else "云端没连上，已在工作台取消；云端可能还在跑完这一条"})
            raise
        return self._update(jid, state="cancelling",
                            error_json=dumps({"kind": "cancelling", "title": "取消中", "message": reason or ""}) if reason else None)

    def retry(self, jid: str, seed: str = "same") -> dict:
        r = self.job(jid)
        if not r:
            raise ValueError("任务不存在")
        spec = loads(r["spec_json"], {})
        if r.get("backend")=="video-api":
            if r["state"] not in TERMINAL: raise ValueError("该任务仍在进行")
            if r.get("error_kind")=="api_unknown": raise ValueError("提交回执未知，请先核账，不能自动重发")
            if r.get("error_kind")=="api_fetch" and r.get("prompt_id"):
                row=self._update(jid,state="submitted",error_kind=None,error_json=None,finished_at=None)
                self.ctx.compute.video.start(row)
                return row
        if seed == "new":
            spec["seed"] = random.randrange(1, 2 ** 48)
        spec["keep_seed"] = True
        bid = r.get("backend") or "local"
        comp = getattr(self.ctx, "compute", None)
        if comp is not None and bid not in comp.backends:
            bid = "local"
        made, _ = self.create(spec, 1, {"project_id": r.get("project_id"), "episode_id": r.get("episode_id"),
                                        "shot_id": r.get("shot_id")}, title=r.get("title"), seed_policy="fixed", force=True,
                              backend=bid)
        self.db.update("jobs", "id", made[0]["id"], {"retry_of": jid})
        return self.job(made[0]["id"])

    def pause(self) -> None:
        self.ctx.settings.update({"queue": {"paused": True}})
        self._queue_dirty = True

    def resume(self) -> None:
        self.ctx.settings.update({"queue": {"paused": False}})
        self._queue_dirty = True
        self.wake.set()

    def set_start_at(self, at_ms: int | None) -> None:
        self.ctx.settings.update({"guard": {"start_at": at_ms}})
        self._queue_dirty = True
        self.wake.set()

    # ---- dispatch ------------------------------------------------------------------------------------------------------
    async def _dispatch_loop(self) -> None:
        while True:
            try:
                await asyncio.wait_for(self.wake.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                pass
            self.wake.clear()
            try:
                await self._tick_dispatch()
            except Exception:
                log.exception("dispatch failed")

    def _lane_backends(self) -> list:
        comp = getattr(self.ctx, "compute", None)
        if comp is None:
            return []
        return list(comp.backends.values())

    async def _tick_dispatch(self) -> None:
        for be in self._lane_backends():
            try:
                await self._tick_lane(be)
            except Exception:
                log.exception("dispatch failed on %s", be.id)

    async def _tick_lane(self, be) -> None:
        if be.id=="video-api":
            start=self.ctx.settings.get("guard","start_at")
            if self.paused or (start and time.time()*1000<start) or self._active(be.id): return
            row=self._next_queued(be.id)
            if row: self.ctx.compute.video.start(row)
            return
        c = be.comfy
        ln = self.lane(be.id)
        if c.restart_counter != ln.restarts_seen:
            ln.restarts_seen = c.restart_counter
            ln.loaded_unet = None
            ln.last_prep_key = None
        if self._active(be.id):
            return
        nxt = self._next_queued(be.id)
        if not nxt:
            if be.id == "local":
                self._maybe_free_idle(be)
            return
        ln.idle_since = None
        if be.id == "local":
            try:
                spec = loads(nxt["spec_json"], {}) or {}
                warm = ln.loaded_unet is not None and quick_derive(spec, self._ref_sizes(spec))["unet"] == ln.loaded_unet
            except Exception:
                warm = False
            g = self.guard.check_dispatch(warm=warm)
            # A model switch held back only by memory: most of it is the old model ComfyUI still keeps.
            # Let ComfyUI drop it first (it would anyway, and two big models at once is what overflows 32 GB).
            if g["codes"] == ["commit"] and not warm and ln.freed_for != nxt["id"] and c.online and c.idle():
                ln.freed_for = nxt["id"]
                log.info("unloading %s before a model switch (commit memory short)", ln.loaded_unet)
                try:
                    await c.free()
                    ln.loaded_unet = None
                    ln.last_prep_key = None
                    g = {**g, "reasons": g["reasons"] + ["要换模型：已让 ComfyUI 先卸载旧模型，等内存释放"]}
                except Exception:
                    log.exception("free before model switch failed")
            if g != self.guard_state:
                self.guard_state = g
                self._queue_dirty = True
            if self.paused or g["blocked"]:
                return
        else:
            # cloud lanes: the local resource guard does not apply; pause and "start at" do (queue-wide)
            start_at = self.ctx.settings.get("guard", "start_at")
            if self.paused or (start_at and time.time() * 1000 < start_at):
                return
        if not c.online or not c.idle():
            return
        await self._submit(nxt, be)

    def _maybe_free_idle(self, be) -> None:
        mins = float(self.ctx.settings.get("guard", "free_vram_idle_min", default=0) or 0)
        c = be.comfy
        ln = self.lane(be.id)
        if mins <= 0 or not c.online or not c.idle() or ln.loaded_unet is None:
            ln.idle_since = None
            return
        ln.idle_since = ln.idle_since or time.time()
        if time.time() - ln.idle_since >= mins * 60:
            ln.idle_since = None
            ln.loaded_unet = None
            self.ctx.spawn(c.free(), "auto-free")

    def _prefix(self, r: dict) -> str:
        short = r["id"].split("_")[-1][:8]
        if r.get("project_id"):
            code = "x"
            if r.get("shot_id"):
                s = self.db.one("SELECT code FROM shots WHERE id=?", (r["shot_id"],))
                if s:
                    code = "".join(ch if ch.isascii() and (ch.isalnum() or ch in "_-") else "_" for ch in s["code"]) or "x"
            return f"workbench/{r['project_id']}/{code}_{short}"
        return f"workbench/adhoc/{time.strftime('%Y%m%d')}_{short}"

    async def _prepare(self, r: dict, be=None) -> tuple[dict, dict, dict] | None:
        """Upload references and build the graph. Returns (graph, derived, phase_map) or None on failure."""
        spec = loads(r["spec_json"], {})
        named = []
        for ref in spec.get("refs", []):
            a = self.ctx.assets.row(ref["asset_id"])
            if not a:
                self._terminal(r["id"], "failed", {"kind": "missing_file", "title": "参考素材不见了", "message": "这个任务用到的参考素材已被删除"})
                return None
            name = await self.ctx.assets.ensure_uploaded(a, be if (be is not None and be.remote) else None)
            named.append({"kind": a["kind"], "name": name, "w": a.get("width"), "h": a.get("height")})
        res = build({**spec, "refs": named, "output_prefix": self._prefix(r)}, available=self._available(be.id if be else None))
        return res.graph, res.derived, res.phase_map

    async def _submit(self, r: dict, be=None, front: bool = False) -> bool:
        jid = r["id"]
        be = be or self.backend(r.get("backend"))
        if be is None:
            self._terminal(jid, "failed", {"kind": "backend", "title": "算力不存在", "message": "这个任务排给的算力已被移除"})
            return False
        ln = self.lane(be.id)
        self._update(jid, state="preparing")
        try:
            prepared = await self._prepare(r, be)
        except BuildError as e:
            self._terminal(jid, "failed", {"kind": "build", "title": "参数有问题", "message": str(e)})
            return False
        except (ComfyError, OSError) as e:
            self._update(jid, state="queued", attempt=(r.get("attempt") or 0) + 1)
            log.warning("prepare failed for %s: %s", jid, e)
            return False
        if not prepared:
            return False
        graph, derived, phase_map = prepared
        spec = loads(r["spec_json"], {})
        prep_key = json.dumps([spec.get("prompt"), spec.get("refs"), spec.get("seconds"), spec.get("aspect"), spec.get("megapixels")], ensure_ascii=False)
        cold_unet = ln.loaded_unet != derived.get("unet")
        cached_prep = prep_key == ln.last_prep_key and not cold_unet
        est = self.eta_for(be.id).estimate(derived, cold_unet=cold_unet, cached_prep=cached_prep)
        pid = str(uuid.uuid4())
        prefix = graph[[k for k, v in graph.items() if v.get("class_type") == "SaveVideo"][0]]["inputs"]["filename_prefix"]
        self._update(jid, state="submitting", prompt_id=pid, graph_json=dumps(graph), derived_json=dumps(derived),
                     phase_map_json=dumps(phase_map), output_prefix=prefix, eta_json=dumps(est),
                     cold_json=dumps({"unet": cold_unet, "prep_cached": cached_prep}), steps_total=derived.get("steps"),
                     submitted_at=now_ms())
        self.by_prompt[pid] = jid
        row = self.job(jid)
        self._make_tracker(row)
        wb = {"job_id": jid, "project_id": r.get("project_id"), "episode_id": r.get("episode_id"), "shot_id": r.get("shot_id"),
              "title": r.get("title"), "spec": {k: v for k, v in spec.items() if k != "prompt"}, "app": "h3-workbench",
              "backend": be.id, "machine": be.name}
        extra = {"extra_pnginfo": {"workbench": wb},
                 "preview_method": "latent2rgb" if self.ctx.settings.get("comfy", "preview", default=True) else "none"}
        comfy = be.comfy
        try:
            resp = await comfy.client.submit(graph, pid, comfy.client_id, extra, front=front)
        except ComfyError as e:
            if e.status == 400:
                self._terminal(jid, "failed", explain_rejection(e.data))
                return False
            info = None
            try:
                info = await comfy.client.job(pid)
            except ComfyError:
                pass
            if info:
                self._update(jid, state="submitted")
                self._begin_resources(jid, be)
                return True
            self.by_prompt.pop(pid, None)
            self.trackers.pop(jid, None)
            self._update(jid, state="queued", prompt_id=None, attempt=(r.get("attempt") or 0) + 1)
            return False
        self._update(jid, state="submitted", comfy_number=resp.get("number"))
        self._begin_resources(jid, be)
        ln.loaded_unet = derived.get("unet")
        ln.last_prep_key = prep_key
        return True

    def _begin_resources(self, jid: str, be) -> None:
        if be.remote:
            self.cloud_t0[jid] = time.time()
        elif self.ctx.sampler:
            self.ctx.sampler.begin_job(jid)

    def _end_resources(self, jid: str) -> tuple[dict | None, list | None]:
        t0 = self.cloud_t0.pop(jid, None)
        if t0 is not None:
            be = self.backend(self.job_backend.get(jid))
            return (be.resources_between(t0, time.time()) if be else None), None
        return self.ctx.sampler.end_job(jid) if self.ctx.sampler else (None, None)

    async def handoff(self) -> int:
        """Submit every job queued for this PC to ComfyUI now (before quitting the workbench)."""
        n = 0
        local = self.backend("local")
        while True:
            r = self._next_queued("local")
            if not r:
                break
            ok = await self._submit(r, local)
            if not ok:
                break
            n += 1
        return n

    # ---- events --------------------------------------------------------------------------------------------------------
    def on_event(self, t: str, d: dict, bid: str = "local") -> None:
        pid = d.get("prompt_id")
        if not pid:
            return
        jid = self.by_prompt.get(pid)
        if not jid:
            return
        tr = self.trackers.get(jid)
        if not tr:
            r = self.job(jid)
            # late messages for a job that is already being finalized must not resurrect its tracker
            if not r or r["state"] not in ("submitting", "submitted", "running", "cancelling"):
                return
            tr = self._make_tracker(r)
        now = time.time()
        ts = (d.get("timestamp") / 1000) if isinstance(d.get("timestamp"), (int, float)) else now
        if t == "execution_start":
            tr.on_start(ts)
            self._update(jid, state="running", started_at=int(ts * 1000))
        elif t == "execution_cached":
            tr.on_cached(d.get("nodes") or [])
            self.db.update("jobs", "id", jid, {"cached_nodes_json": dumps(d.get("nodes") or [])})
        elif t == "executing":
            tr.on_executing(d.get("node"), now)
        elif t == "progress":
            before = len(tr.step_t)
            tr.on_progress(int(d.get("value") or 0), int(d.get("max") or 0), d.get("node"), now)
            if before == 0 and tr.step_t:
                self.db.update("jobs", "id", jid, {"first_step_at": int(now * 1000)})
            self.db.update("jobs", "id", jid, {"steps_done": len(tr.step_t)})
        elif t == "executed":
            out = d.get("output") or {}
            if out:
                self.outputs[jid] = {**self.outputs.get(jid, {}), str(d.get("node")): out}
        elif t == "execution_success":
            tr.on_finish(ts)
            self._update(jid, state="finalizing")
            self.ctx.spawn(self.finalize(jid, outputs=self.outputs.pop(jid, None)), f"finalize-{jid}")
        elif t == "execution_error":
            tr.on_finish(ts)
            self._terminal(jid, "failed", explain_execution_error(d))
        elif t == "execution_interrupted":
            tr.on_finish(ts)
            if jid in self.cancel_requested:
                r = self.job(jid)
                err = loads(r.get("error_json"), None) if r else None
                self._terminal(jid, "cancelled", {"kind": "cancelled", "title": "已取消",
                                                  "message": (err or {}).get("message") or "你取消了这个任务"})
            else:
                self._terminal(jid, "cancelled", {"kind": "interrupted", "title": "在 ComfyUI 里被中断",
                                                  "message": "任务在 ComfyUI 那边被中断了（可能是 ComfyUI 页面上点了取消）"})
        self._publish_progress(jid)

    def on_preview(self, fmt: int, img: bytes, meta: dict | None, bid: str = "local") -> None:
        jid = None
        if meta and meta.get("prompt_id"):
            jid = self.by_prompt.get(meta["prompt_id"])
        if not jid:
            running = [j for j, tr in self.trackers.items()
                       if tr.phase in ("load", "sample") and self.job_backend.get(j, "local") == bid]
            jid = running[0] if len(running) == 1 else None
        if not jid:
            return
        self.previews[jid] = img
        tr = self.trackers.get(jid)
        if tr:
            tr.preview_rev += 1

    async def on_connect(self, connected: bool, bid: str = "local") -> None:
        if connected:
            if bid != "local":
                ln = self.lane(bid)              # a cloud ComfyUI may have restarted while we were away
                ln.loaded_unet = None
                ln.last_prep_key = None
            try:
                await self.reconcile(bid)
            except Exception:
                log.exception("reconcile failed")
            self.wake.set()

    # ---- reconciliation ------------------------------------------------------------------------------------------------------
    def _find_output(self, r: dict) -> Path | None:
        if (r.get("backend") or "local") != "local":
            return None                          # cloud outputs are only reachable through ComfyUI itself
        prefix = r.get("output_prefix")
        if not prefix:
            return None
        base = Path(self.ctx.comfy_main) / "output"
        pat = str(base / (prefix + "_*.mp4"))
        files = sorted(glob.glob(pat), key=lambda p: os.path.getmtime(p), reverse=True)
        return Path(files[0]) if files else None

    async def reconcile(self, bid: str = "local") -> None:
        be = self.backend(bid)
        c = be.comfy if be else self.ctx.comfy
        for r in self._active(bid):
            jid, st, pid = r["id"], r["state"], r.get("prompt_id")
            if jid in self.finalizing:
                continue
            if st == "preparing" or not pid:
                self._update(jid, state="queued", prompt_id=None)
                continue
            try:
                info = await c.client.job(pid)
            except ComfyError:
                return          # ComfyUI went away again; try on the next connect
            if info is None:
                found = await asyncio.to_thread(self._find_output, r)
                if found:
                    await self.finalize(jid, path=found, recovered=True)
                elif st in ("submitting", "submitted") and (r.get("attempt") or 0) < 1:
                    self.by_prompt.pop(pid, None)
                    self.trackers.pop(jid, None)
                    self._update(jid, state="queued", prompt_id=None, attempt=(r.get("attempt") or 0) + 1)
                else:
                    self._terminal(jid, "lost", {"kind": "lost", "title": "任务丢失",
                                                 "hint": "可以点「重新排队」再跑一次。",
                                                 "message": "ComfyUI 重启过或队列被清空，这个任务没有跑完，也没有找到输出文件。"
                                                 if bid == "local" else "云端 ComfyUI 重启过或开发机被重建，这个任务没有跑完。"})
                continue
            status = info.get("status")
            self.by_prompt[pid] = jid
            if jid not in self.trackers:
                self._make_tracker(r)
            if status == "pending":
                if st != "submitted":
                    self._update(jid, state="submitted")
            elif status == "in_progress":
                if st not in ("running", "cancelling"):
                    self._update(jid, state="running", started_at=r.get("started_at") or now_ms())
            elif status == "completed":
                times = {"start": info.get("execution_start_time"), "end": info.get("execution_end_time")}
                await self.finalize(jid, outputs=info.get("outputs"), times=times, recovered=True)
            elif status == "failed":
                self._terminal(jid, "failed", explain_execution_error(info.get("execution_error") or {}))
            elif status == "cancelled":
                self._terminal(jid, "cancelled", {"kind": "cancelled", "title": "已取消", "message": ""})

    # ---- finalize / terminal --------------------------------------------------------------------------------------------------
    @staticmethod
    def _output_item(outputs: dict | None) -> dict | None:
        if not outputs:
            return None
        for node_out in outputs.values():
            if not isinstance(node_out, dict):
                continue
            for key in ("images", "videos", "gifs"):
                for item in node_out.get(key) or []:
                    if isinstance(item, dict) and item.get("filename") and item.get("type", "output") == "output":
                        return item
        return None

    def _output_path(self, outputs: dict | None) -> Path | None:
        item = self._output_item(outputs)
        if not item:
            return None
        return Path(self.ctx.comfy_main) / "output" / (item.get("subfolder") or "") / item["filename"]

    async def _fetch_cloud_output(self, jid: str, r: dict, be, outputs: dict | None) -> tuple[object | None, dict | None]:
        """Download a cloud job's video into data\\cloud. Returns (CloudFile, the ComfyUI output item)."""
        item = self._output_item(outputs)
        if not item and r.get("prompt_id"):
            try:
                info = await be.comfy.client.job(r["prompt_id"])
                item = self._output_item((info or {}).get("outputs"))
            except ComfyError:
                item = None
        if not item:
            return None, None
        last: Exception | None = None
        for attempt in range(3):
            try:
                return await self.ctx.compute.download_output(be, item), item
            except DownloadMismatch:    # already fetched several times and compared: again right now won't help
                raise
            except Exception as e:      # tunnel hiccup: try again shortly
                last = e
                await asyncio.sleep(2.0 * (attempt + 1))
        raise last if last else RuntimeError("下载失败")

    def _cloud_file_notes(self, jid: str, r: dict, cf) -> list[dict]:
        """How the cloud video arrived: warnings stored on the job, each also raised as an alert (the alert bar
        is where a finished job's problems are seen)."""
        notes: list[tuple[dict, str]] = []
        if cf is None:
            return []
        if cf.damaged and cf.verified:
            how = "直接走 ssh 重新拷了一份" if cf.via == "ssh" else "已自动重新下载"
            notes.append(({"level": "info", "code": "cloud_redownloaded",
                           "text": f"前 {cf.damaged} 次下载的文件在传输中损坏（和云端对不上），{how}，核对一致。"},
                          "云端视频传输时损坏过，已重新下载"))
        if not cf.verified:
            notes.append(({"level": "warn", "code": "cloud_unverified",
                           "text": "没能在云端算出校验值，这份视频没有核对过；云端的原文件先保留着。"},
                          "云端视频没能核对"))
        if cf.decode_errors > 0:
            where = "和云端的原文件一模一样，说明在云端就坏了" if cf.verified else "没核对过，不确定是传输还是云端的问题"
            notes.append(({"level": "bad", "code": "cloud_decode_errors",
                           "text": f"视频解码时有 {cf.decode_errors} 处错误，画面可能花屏（{where}）；云端的原文件先保留着。"},
                          "云端视频有损坏"))
        if self.ctx.alerts:
            for note, title in notes:
                self.ctx.alerts.raise_(f"{note['code']}:{jid}", note["level"], title,
                                       f"「{r.get('title') or jid}」{note['text']}")
        return [n for n, _ in notes]

    async def finalize(self, jid: str, outputs: dict | None = None, path: Path | None = None, recovered: bool = False,
                       times: dict | None = None) -> None:
        if jid in self.finalizing:      # a reconnect/reconcile can race the normal finish
            return
        self.finalizing.add(jid)
        try:
            await self._finalize(jid, outputs, path, recovered, times)
        finally:
            self.finalizing.discard(jid)

    async def _finalize(self, jid: str, outputs: dict | None, path: Path | None, recovered: bool,
                        times: dict | None) -> None:
        r = self.job(jid)
        if not r or r["state"] in TERMINAL:
            return
        be = self.backend(r.get("backend"))
        cloud_item = None
        cloud_file = None
        if be is not None and be.remote and be.id!="video-api":
            try:
                cloud_file, cloud_item = await self._fetch_cloud_output(jid, r, be, outputs)
            except DownloadMismatch as e:
                self._terminal(jid, "failed", {"kind": "download_mismatch", "title": "下载的视频和云端对不上", "message": str(e),
                                               "hint": "传输过程中文件被弄坏了，所以没有收下这份视频。云端的原文件没有删，还在云端 ComfyUI 的 output 里；"
                                                       "网络稳定后点「重新排队」（同一个种子会生成几乎一样的画面），也可以手动从云端取回。"})
                return
            except Exception as e:
                self._terminal(jid, "failed", {"kind": "download", "title": "下载云端视频失败", "message": str(e),
                                               "hint": "视频还在云端，连接正常后点「重新排队」会重新生成；也可以在云端 ComfyUI 的 output 里找到它。"})
                return
            p = cloud_file.path if cloud_file is not None else None
            if not p:
                self._terminal(jid, "failed", {"kind": "no_output", "title": "没有找到输出视频",
                                               "message": "云端 ComfyUI 说跑完了，但没有返回视频文件。"})
                return
        else:
            p = path or self._output_path(outputs) or await asyncio.to_thread(self._find_output, r)
            for _ in range(20):
                if p and p.exists():
                    break
                await asyncio.sleep(0.5)
                p = p or await asyncio.to_thread(self._find_output, r)
            if not p or not p.exists():
                self._terminal(jid, "failed", {"kind": "no_output", "title": "没有找到输出视频",
                                               "message": "ComfyUI 说跑完了，但没有找到生成的视频文件。"})
                return
            # wait for the size to settle (faststart rewrites the file at the end)
            last = -1
            for _ in range(20):
                size = p.stat().st_size
                if size == last and size > 0:
                    break
                last = size
                await asyncio.sleep(0.3)
        tr = self.trackers.pop(jid, None)
        self.by_prompt.pop(r.get("prompt_id") or "", None)   # before any await: later events are not ours to track
        res, series = self._end_resources(jid)
        summ = tr.summary() if tr else {"phases": {}, "step_median": None, "step_times": [], "load_s": None, "sampling_s": None}
        finished = now_ms()
        started = r.get("started_at")
        if times and times.get("start"):
            started = int(times["start"])
        if times and times.get("end"):
            finished = int(times["end"])
        sampling_end = None
        if tr and tr.step_t:
            sampling_end = int(tr.step_t[-1] * 1000)
        r = self._update(jid, publish=False, finished_at=finished, started_at=started, sampling_end_at=sampling_end,
                         phases_json=dumps(summ["phases"]), step_times_json=dumps(summ["step_times"]),
                         resources_json=dumps(res) if res else None, resource_series_json=dumps(series) if series else None,
                         steps_done=len(summ["step_times"]) or r.get("steps_done"))
        try:
            video = await asyncio.to_thread(self.ctx.library.register, p, "workbench", r)
        except Exception as e:
            log.exception("register failed")
            self._terminal(jid, "failed", {"kind": "probe", "title": "视频读取失败", "message": str(e)})
            return
        bid = r.get("backend") or "local"
        self.db.update("videos", "id", video["id"], {"backend": bid})
        self.by_prompt.pop(r.get("prompt_id") or "", None)
        self.cancel_requested.discard(jid)
        self.job_backend.pop(jid, None)
        notes = self._cloud_file_notes(jid, r, cloud_file)
        fields = {"warnings_json": dumps((loads(r.get("warnings_json"), []) or []) + notes)} if notes else {}
        r = self._update(jid, state="succeeded", output_video_id=video["id"], **fields)
        # the cloud copy goes only once the local one matches it byte for byte and decodes cleanly
        if cloud_item is not None and be is not None and cloud_file is not None and cloud_file.clean:
            self.ctx.spawn(self.ctx.compute.delete_output(be, cloud_item), f"cloud-clean-{jid}")
        if r.get("shot_id"):
            self.db.x("UPDATE shots SET updated_at=? WHERE id=?", (now_ms(), r["shot_id"]))
        if r.get("project_id"):
            self.db.x("UPDATE projects SET updated_at=? WHERE id=?", (now_ms(), r["project_id"]))
        derived = loads(r.get("derived_json"), {}) or {}
        cold = (loads(r.get("cold_json"), {}) or {}).get("unet", False)
        phases = dict(summ["phases"])
        if summ.get("load_s") is not None:
            phases["load"] = summ["load_s"]
        total = (finished - started) / 1000 if started else None
        if summ.get("step_median"):
            self.eta_for(bid).add_sample(jid, "job", derived.get("family", "ref2va/int8"), derived, phases, summ["step_median"], total, cold)
        self.ctx.library.publish(added=[video["id"]])
        if self.ctx.library.analysis:
            self.ctx.library.analysis.enqueue(video["id"], priority=1)
        self.wake.set()

    def _terminal(self, jid: str, state: str, err: dict | None) -> dict | None:
        r = self.job(jid)
        if not r:
            return None
        res, series = self._end_resources(jid)
        self.job_backend.pop(jid, None)
        tr = self.trackers.pop(jid, None)
        fields = {"state": state, "finished_at": now_ms(), "error_kind": (err or {}).get("kind"),
                  "error_json": dumps(err) if err else None}
        if tr:
            summ = tr.summary()
            fields.update(phases_json=dumps(summ["phases"]), step_times_json=dumps(summ["step_times"]))
        if res:
            fields.update(resources_json=dumps(res), resource_series_json=dumps(series))
        if r.get("prompt_id"):
            self.by_prompt.pop(r["prompt_id"], None)
        self.cancel_requested.discard(jid)
        self.previews.pop(jid, None)
        out = self._update(jid, **fields)
        self.wake.set()
        return out

    async def before_comfy_stop(self, bid: str = "local") -> None:
        """Called before the user stops/restarts a ComfyUI; running jobs become lost on reconnect."""
        self.lane(bid).loaded_unet = None

    # ---- progress & snapshots ---------------------------------------------------------------------------------------------------------
    def _publish_progress(self, jid: str) -> None:
        tr = self.trackers.get(jid)
        if not tr:
            return
        r = self.db.one("SELECT state FROM jobs WHERE id=?", (jid,))
        self.ctx.hub.publish("queue", "job.progress", tr.snapshot(state=r["state"] if r else "running"), key=f"job.progress:{jid}")

    def progress_all(self) -> list[dict]:
        out = []
        for jid, tr in list(self.trackers.items()):
            r = self.db.one("SELECT state FROM jobs WHERE id=?", (jid,))
            out.append(tr.snapshot(state=r["state"] if r else "running"))
        return out

    def estimate_for(self, spec: dict, ahead_unet: str | None = None, bid: str | None = None) -> dict:
        bid = bid or "local"
        d = quick_derive(spec, self._ref_sizes(spec))
        cold = (ahead_unet or self.lane(bid).loaded_unet) != d["unet"]
        eta = self.eta_for(bid)
        est = eta.estimate(d, cold_unet=cold)
        est["derived"] = d
        est["cold_unet"] = cold
        est["why"] = eta.why(est, cold)
        est["backend"] = bid
        return est

    def estimate_external(self, graph: dict, bid: str = "local") -> float | None:
        p = extract_params(graph)
        if not p.get("frames"):
            return None
        from ..graphs.canvas import tokens as tok
        w, h = p.get("width") or 864, p.get("height") or 480
        d = {"frames": p["frames"], "width": w, "height": h, "tokens": tok(p["frames"], w, h, [(w, h)] * len(p.get("refs") or [])),
             "steps": p.get("steps") or 20, "family": ("ref2va" if p.get("mode") == "ref2va" else "fl2va") + "/" + (p.get("attention") or "dense"),
             "n_images": len(p.get("refs") or [])}
        return self.eta_for(bid).estimate(d)["p50"]

    def _lane_timelines(self, now: float) -> dict[str, dict]:
        """Where each machine's line stands right now: when its current work ends and which model it holds."""
        lanes: dict[str, dict] = {}
        for be in self._lane_backends():
            t = now
            for ext in be.comfy.external_jobs() if be.comfy else []:
                t += float(ext.get("eta_s") or 0)
            lanes[be.id] = {"t": t, "prev_unet": self.lane(be.id).loaded_unet, "active": None}
        for a in self._active():
            bid = a.get("backend") or "local"
            L = lanes.setdefault(bid, {"t": now, "prev_unet": None, "active": None})
            tr = self.trackers.get(a["id"])
            if tr:
                L["t"] += tr.remaining(now)
            L["prev_unet"] = (loads(a.get("derived_json"), {}) or {}).get("unet", L["prev_unet"])
            L["active"] = L["active"] or a
        return lanes

    def lane_finish_at(self, bid: str) -> tuple[float, str | None, int]:
        """(time the line is free, model it will hold, jobs ahead) for a new job on that machine."""
        snap_lanes = self._lane_timelines(time.time())
        L = snap_lanes.get(bid) or {"t": time.time(), "prev_unet": None, "active": None}
        t, prev = L["t"], L["prev_unet"]
        eta = self.eta_for(bid)
        ahead = 1 if L["active"] else 0
        for r in self.db.q("SELECT * FROM jobs WHERE state='queued' AND hold=0 AND backend=? ORDER BY priority DESC, position ASC LIMIT 500", (bid,)):
            d = loads(r.get("derived_json"), {}) or {}
            if not d:
                continue
            est = eta.estimate(d, cold_unet=d.get("unet") != prev)
            t += float(est.get("p50") or 0) + 2
            prev = d.get("unet", prev)
            ahead += 1
        return t, prev, ahead

    def _active_item(self, a: dict) -> dict:
        spec = loads(a["spec_json"], {}) or {}
        return {"id": a["id"], "title": a["title"], "state": a["state"], "mode": a["mode"],
                "hold": False, "priority": 0, "eta_start": None, "eta_finish": None, "eta_s": None,
                "project_id": a.get("project_id"), "shot_id": a.get("shot_id"), "backend": a.get("backend") or "local",
                "seconds": spec.get("seconds"), "attention": spec.get("attention"), "turbo": spec.get("turbo"),
                "created_at": a["created_at"], "thumb": self._thumb_for(spec)}

    def queue_snapshot(self) -> dict:
        now = time.time()
        lanes = self._lane_timelines(now)
        active_rows = self._active()
        items = []
        rows = self.db.q("SELECT * FROM jobs WHERE state='queued' ORDER BY hold ASC, priority DESC, position ASC LIMIT 500")
        for r in rows:
            bid = r.get("backend") or "local"
            L = lanes.setdefault(bid, {"t": now, "prev_unet": None, "active": None})
            spec = loads(r["spec_json"], {}) or {}
            d = loads(r.get("derived_json"), {}) or {}
            if not d:
                try:
                    d = quick_derive(spec, self._ref_sizes(spec))
                except BuildError:
                    d = {}
            cold = d.get("unet") != L["prev_unet"]
            est = self.eta_for(bid).estimate(d, cold_unet=cold) if d and bid!="video-api" else {"p50": None, "p10": None, "p90": None}
            item = {"id": r["id"], "title": r["title"], "state": r["state"], "mode": r["mode"], "hold": bool(r["hold"]),
                    "priority": r["priority"], "family": d.get("family"),
                    "model_switch": bool(d) and cold and L["prev_unet"] is not None, "backend": bid,
                    "project_id": r.get("project_id"), "shot_id": r.get("shot_id"), "seconds": spec.get("seconds"),
                    "steps": d.get("steps"), "attention": spec.get("attention"), "turbo": spec.get("turbo"),
                    "created_at": r["created_at"], "eta_s": est.get("p50"), "eta_lo": est.get("p10"), "eta_hi": est.get("p90"),
                    "eta_start": None, "eta_finish": None,
                    "thumb": self._thumb_for(spec)}
            if bid=="video-api" and not r["hold"]: L["queued"]=L.get("queued",0)+1
            if not r["hold"] and est.get("p50"):
                item["eta_start"] = int(L["t"] * 1000)
                L["t"] += float(est["p50"]) + 2
                item["eta_finish"] = int(L["t"] * 1000)
                L["prev_unet"] = d.get("unet", L["prev_unet"])
                L["queued"] = L.get("queued", 0) + 1
            items.append(item)
        day0 = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1)) * 1000
        done_today = self.db.val("SELECT COUNT(*) FROM jobs WHERE state='succeeded' AND finished_at>=?", (day0,), 0)
        failed_today = self.db.val("SELECT COUNT(*) FROM jobs WHERE state IN ('failed','lost') AND finished_at>=?", (day0,), 0)
        gpu_s = self.db.val("SELECT SUM(finished_at - started_at)/1000.0 FROM jobs WHERE state='succeeded' AND finished_at>=? AND started_at IS NOT NULL", (day0,), 0)
        actives = [self._active_item(a) for a in active_rows]
        queued_n = sum(1 for i in items if not i["hold"])
        busy = [L for L in lanes.values() if L.get("active") or L.get("queued")]
        finish = max((L["t"] for L in busy), default=None)
        cloud_cost = self.db.val("SELECT COALESCE(SUM(amount),0) FROM api_cost WHERE refunded=0 AND stamp>=?",(day0,)) if self.backend("video-api") else 0
        return {
            "paused": self.paused, "guard": self.guard_state, "schedule": self.ctx.settings.get("guard", "schedule"),
            "start_at": self.ctx.settings.get("guard", "start_at"), "items": items,
            "active": actives[0] if actives else None, "actives": actives,
            "lanes": [{"backend": bid, "finish_at": int(L["t"] * 1000) if (L.get("active") or L.get("queued")) else None,
                       "queued": L.get("queued", 0), "active": bool(L.get("active"))} for bid, L in lanes.items()],
            "counts": {"queued": queued_n, "active": len(actives), "done_today": done_today,
                       "failed_today": failed_today, "gpu_s_today": round(gpu_s or 0), "cloud_cost_today": round(cloud_cost, 2)},
            "eta_all_s": round(finish - now) if finish else None,
            "finish_all_at": int(finish * 1000) if finish else None,
        }

    def _thumb_for(self, spec: dict) -> str | None:
        for ref in spec.get("refs", []):
            if ref.get("kind", "image") == "image" and ref.get("asset_id"):
                return f"/api/assets/{ref['asset_id']}/thumb.jpg"
        return None

    async def _ticker(self) -> None:
        tick = 0
        while True:
            await asyncio.sleep(0.5)
            tick += 1
            try:
                for jid in list(self.trackers):
                    self._publish_progress(jid)
                if tick % 4 == 0:
                    self._guard_running()
                if tick % 2 == 0 or self._queue_dirty:
                    self._publish_queue()
            except Exception:
                log.exception("ticker failed")

    def _guard_running(self) -> None:
        running = [r for r in self._active("local") if r["state"] in ("submitted", "running")]
        if not running:
            return
        action = self.guard.check_running()
        if action:
            r = running[0]
            msg = "可用提交内存持续低于安全线，已自动取消防止死机" if action == "emergency" else "检测到游戏，按设置取消了当前任务"
            if self.ctx.alerts:
                self.ctx.alerts.raise_("guard_" + action, "bad", msg)
            self.ctx.spawn(self.cancel(r["id"], reason=msg), "guard-cancel")

    def _publish_queue(self) -> None:
        """Called every second (ETAs move) and right after structural changes; latest-wins per client."""
        snap = self.queue_snapshot()
        self._queue_dirty = False
        self.ctx.hub.publish("queue", "queue.snapshot", snap, key="queue.snapshot")


class BlockedError(Exception):
    def __init__(self, blocks: list[dict], warnings: list[dict]):
        super().__init__("; ".join(b["text"] for b in blocks))
        self.blocks = blocks
        self.warnings = warnings
