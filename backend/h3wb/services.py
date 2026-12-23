"""Start/stop order for background services: data -> monitors -> ComfyUI link -> engines."""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path

log = logging.getLogger("h3wb")


def _daily_backup(ctx, keep: int = 7) -> None:
    """One SQLite online backup per day in data\\backups (safe while the DB is open)."""
    import sqlite3
    import time as _t
    folder = ctx.paths.data / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"workbench-{_t.strftime('%Y%m%d')}.db"
    if target.exists():
        return
    try:
        dst = sqlite3.connect(str(target))
        with ctx.db.lock:
            ctx.db.conn.backup(dst)
        dst.close()
    except sqlite3.Error as e:
        log.warning("backup failed: %s", e)
        return
    old = sorted(folder.glob("workbench-*.db"))
    for p in old[:-keep]:
        try:
            p.unlink()
        except OSError:
            pass


async def start_services(ctx) -> None:
    from .alerts import Alerts
    ctx.alerts = Alerts(ctx)
    if not getattr(ctx, "run_services", True):
        return
    await asyncio.to_thread(_daily_backup, ctx)

    # ---- demo: a fake ComfyUI in-process (never the real one, never :8188) ----------------------------
    demo_cloud_url = None
    if ctx.demo:
        from .fake_comfy.server import start_fake
        import os
        root = ctx.paths.data / "fake_comfy"
        speed = float(os.environ.get("H3WB_FAKE_SPEED", "1.0"))
        ctx.fake = await asyncio.to_thread(start_fake, root, speed, 1.4)
        url = ctx.fake.url
        ctx.comfy_main = root
        ctx.fs.write_roots = [ctx.paths.data, root / "input" / "workbench", root / "output" / "workbench"]
        ctx.fs.trash_roots = [root / "output"]
        ctx.library_roots_override = [root / "output"]
    else:
        url = ctx.settings.get("comfy", "url")
    if ctx.demo and url.rstrip("/").endswith(":8188"):
        raise RuntimeError("演示模式不能连接真实的 ComfyUI（8188）")
    ctx.comfy_url = url

    # ---- monitoring --------------------------------------------------------------------------------------
    from .monitor.sampler import Sampler
    drive = Path(ctx.paths.data).drive or "C:"
    ctx.sampler = Sampler(ctx.hub, ctx.settings, comfy_pid_fn=lambda: ctx.comfy.pid if ctx.comfy else None,
                          on_alert=ctx.alerts.on_sampler, data_drive=drive.upper())
    ctx.sampler.start()

    # ---- ComfyUI link (created first, started last so every listener is registered) -------------------------
    from .comfy.objectinfo import ObjectInfo
    from .comfy.service import ComfyService
    ctx.objinfo = ObjectInfo()
    ctx.comfy = ComfyService(ctx, url, demo=ctx.demo)

    async def _oi(connected: bool):
        if connected:
            await ctx.objinfo.refresh(ctx.comfy.client)
    ctx.comfy.on_connect(_oi)

    # ---- data services + engine --------------------------------------------------------------------------------
    from .jobs.engine import Engine
    from .library.service import Library
    from .projects.assemble import Exports
    from .projects.assets import Assets
    from .projects.service import Projects
    from .remote.registry import Compute
    ctx.assets = Assets(ctx)
    ctx.library = Library(ctx)
    ctx.projects = Projects(ctx)
    ctx.exports = Exports(ctx)
    ctx.compute = Compute(ctx)
    ctx.engine = Engine(ctx)
    await ctx.engine.start()                     # registers on compute, so every backend gets routed
    await ctx.compute.start(ctx.comfy, demo_cloud_url)
    for name in ("projects", "exports"):
        starter = _STARTERS.get(name)
        if starter:
            await starter(ctx)
    await ctx.library.start()
    await ctx.comfy.start()

    _register_snapshots(ctx)


def _register_snapshots(ctx) -> None:
    hub = ctx.hub

    async def sys_snap(client):
        n = 120 if client.mobile else 300
        return [("sys.snapshot", {"samples": ctx.sampler.snapshot(n) if ctx.sampler else []})]

    async def comfy_snap(client):
        return [("comfy.status", ctx.comfy.status())] if ctx.comfy else []

    async def log_snap(client):
        out = []
        comp = getattr(ctx, "compute", None)
        services = [be.comfy for be in comp.backends.values()] if comp else ([ctx.comfy] if ctx.comfy else [])
        for c in services:
            if c is not None:
                out.append(("log.lines", {"backend": c.backend_id, "lines": list(c.log_lines)[-300:], "live": c.live_line, "reset": True}))
        return out

    async def alerts_snap(client):
        return [("alerts.snapshot", {"active": list(ctx.alerts.active.values())})]

    async def compute_snap(client):
        comp = getattr(ctx, "compute", None)
        if not comp:
            return []
        out = [("compute.status", comp.all_status())]
        for be in comp.backends.values():
            if be.deploy.get("state") not in (None, "idle"):
                out.append(("compute.deploy", {"id": be.id, "deploy": be.deploy, "log": list(be.deploy_log)[-60:]}))
        return out

    hub.register_snapshot("sys", sys_snap)
    hub.register_snapshot("comfy", comfy_snap)
    hub.register_snapshot("log", log_snap)
    hub.register_snapshot("alerts", alerts_snap)
    hub.register_snapshot("compute", compute_snap)
    if ctx.engine:
        async def queue_snap(client):
            return [("queue.snapshot", ctx.engine.queue_snapshot())] + [
                ("job.progress", p) for p in ctx.engine.progress_all()]
        hub.register_snapshot("queue", queue_snap)
        hub.register_snapshot("jobs", lambda client: _empty())


async def _empty():
    return []


_STARTERS: dict = {}


def register_starter(name: str):
    def deco(fn):
        _STARTERS[name] = fn
        return fn
    return deco


async def stop_services(ctx) -> None:
    for name in ("exports", "projects", "engine", "library"):
        svc = getattr(ctx, name, None)
        stop = getattr(svc, "stop", None)
        if stop:
            try:
                r = stop()
                if asyncio.iscoroutine(r):
                    await r
            except Exception:
                log.exception("stopping %s failed", name)
    if ctx.sampler:
        ctx.sampler.stop()
    comp = getattr(ctx, "compute", None)
    if comp:
        try:
            await comp.stop()
        except Exception:
            log.exception("stopping compute failed")
    if ctx.comfy:
        try:
            await ctx.comfy.close()
        except Exception:
            pass
    if ctx.fake:
        await asyncio.to_thread(ctx.fake.stop)
    if getattr(ctx, "fake_cloud", None):
        await asyncio.to_thread(ctx.fake_cloud.stop)
