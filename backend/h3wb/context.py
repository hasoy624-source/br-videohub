"""Service container shared by every route (``request.app.state.ctx``)."""
from __future__ import annotations

import asyncio
import logging
import secrets
from pathlib import Path

from .config import Paths, Settings
from .core.fsguard import FsGuard
from .core.hub import Hub
from .core.security import Security
from .db import DB

log = logging.getLogger("h3wb")

VERSION = "0.1.0"


class Ctx:
    def __init__(self, paths: Paths, settings: Settings, demo: bool = False):
        self.paths = paths
        self.settings = settings
        self.demo = demo
        self.boot_id = secrets.token_hex(6)
        self.version = VERSION
        self.port = 0
        self.db = DB(paths.db)
        self.hub = Hub()
        self.security = Security(settings, self.db)
        main_dir = Path(settings.get("comfy", "main_dir"))
        self.comfy_main = main_dir
        self.fs = FsGuard(
            write_roots=[paths.data, main_dir / "input" / "workbench", main_dir / "output" / "workbench"],
            trash_roots=[Path(p) for p in settings.get("library", "trash_roots", default=[])],
            readonly_roots=[Path(p) for p in settings.get("library", "readonly_roots", default=[])],
        )
        self.tasks: list[asyncio.Task] = []
        self.run_services = True
        self.comfy_url = settings.get("comfy", "url")
        self.library_roots_override: list[Path] | None = None
        self.alerts = None
        self.objinfo = None
        # services, filled in by start()
        self.sampler = None
        self.comfy = None
        self.engine = None
        self.library = None
        self.projects = None
        self.assets = None
        self.guard = None
        self.eta = None
        self.exports = None
        self.compute = None
        self.fake = None
        self.fake_cloud = None

    def spawn(self, coro, name: str) -> asyncio.Task:
        t = asyncio.create_task(coro, name=name)
        self.tasks.append(t)

        def _done(task: asyncio.Task):
            if not task.cancelled() and task.exception():
                log.error("background task %s crashed", name, exc_info=task.exception())
        t.add_done_callback(_done)
        return t

    async def start(self) -> None:
        from .services import start_services
        await start_services(self)

    async def stop(self) -> None:
        from .services import stop_services
        await stop_services(self)
        for t in self.tasks:
            t.cancel()
        for t in self.tasks:
            try:
                await t
            except (asyncio.CancelledError, Exception):
                pass
        self.db.close()
