"""ComfyUI connection: one always-on websocket with a fixed client_id, status, queue view,
log stream, and process control. The job engine subscribes to raw events through ``listen``."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any, Callable

import websockets

from . import process as proc
from .client import ComfyClient, ComfyError

log = logging.getLogger("h3wb.comfy")

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
TQDM = re.compile(r"(\d+)%\|.*?\|\s*(\d+)/(\d+)\s*\[(\S+?)<(\S+?),\s*([\d.]+)\s*(s/it|it/s)")
NOISE = re.compile(r"ProactorBasePipeTransport|ConnectionResetError|_call_connection_lost|WinError 10054")


def _tqdm(line: str) -> dict | None:
    m = TQDM.search(line)
    if not m:
        return None
    rate = float(m.group(6))
    s_per_it = rate if m.group(7) == "s/it" else (1.0 / rate if rate else None)
    return {"pct": int(m.group(1)), "step": int(m.group(2)), "steps": int(m.group(3)),
            "elapsed": m.group(4), "remaining": m.group(5), "s_per_it": s_per_it}


class ComfyService:
    """One ComfyUI. backend_id "local" is this PC; any other id is a cloud machine reached through a tunnel
    (``remote=True``): no local process to inspect or kill, no local log file, start/stop go through
    ``controller`` (SSH)."""

    def __init__(self, ctx, url: str, demo: bool = False, backend_id: str = "local", remote: bool = False,
                 label: str | None = None):
        self.ctx = ctx
        self.settings = ctx.settings
        self.url = url
        self.demo = demo
        self.backend_id = backend_id
        self.remote = remote
        self.label = label or ("本机" if backend_id == "local" else backend_id)
        self.controller = None            # remote: object with async start() / stop()
        self.on_status: Callable[[], None] | None = None
        self.client = ComfyClient(url)
        cid = self.settings.get("comfy", "client_id")
        if not cid or demo:
            cid = ("h3wb-demo-" if demo else "h3wb-") + uuid.uuid4().hex[:16]
            if not demo:
                self.settings.update({"comfy": {"client_id": cid}})
        # stable per machine, so after a restart we receive the events of jobs still running there
        self.client_id: str = cid if backend_id == "local" else f"{cid}-{backend_id}"
        self.state = "offline"
        self.ws_connected = False
        self.queue_remaining = 0
        self.stats: dict | None = None
        self.proc_info: dict | None = None
        self.pid: int | None = None
        self.running: list = []
        self.pending: list = []
        self.message: str | None = None
        self.starting_since: float | None = None
        self.stopping = False
        self.listeners: list[Callable[[str, Any], None]] = []
        self.binary_listeners: list[Callable[[int, bytes, dict | None], None]] = []
        self.connect_listeners: list[Callable[[bool], Any]] = []
        self.log_lines: deque = deque(maxlen=3000)
        self.live_line: str | None = None
        self.log_mode: str | None = None
        self.ext_progress: dict[str, dict] = {}
        self.ext_seen_running: dict[str, float] = {}
        self.owns: Callable[[str], str | None] = lambda pid: None
        self.describe_graph: Callable[[dict], dict] | None = None
        self.estimate_graph: Callable[[dict], float | None] | None = None
        self._last_pub: str | None = None
        self._queue_dirty = asyncio.Event()
        self._file_pos: int | None = None
        self._file_path: Path | None = None
        self.port = proc.port_of(url)
        self.restart_counter = 0

    # ---- wiring ------------------------------------------------------------------------------------
    def listen(self, fn: Callable[[str, Any], None]) -> None:
        self.listeners.append(fn)

    def listen_binary(self, fn: Callable[[int, bytes, dict | None], None]) -> None:
        self.binary_listeners.append(fn)

    def on_connect(self, fn: Callable[[bool], Any]) -> None:
        self.connect_listeners.append(fn)

    async def start(self) -> None:
        tag = self.backend_id
        self._tasks = [
            self.ctx.spawn(self._ws_loop(), f"comfy-ws-{tag}"),
            self.ctx.spawn(self._poll_loop(), f"comfy-poll-{tag}"),
            self.ctx.spawn(self._queue_loop(), f"comfy-queue-{tag}"),
        ]
        if not self.remote:
            self._tasks.append(self.ctx.spawn(self._file_tail_loop(), "comfy-logfile"))

    async def close(self) -> None:
        for t in getattr(self, "_tasks", []):
            t.cancel()
        await self.client.close()

    # ---- status ------------------------------------------------------------------------------------
    @property
    def online(self) -> bool:
        return self.ws_connected

    def idle(self) -> bool:
        return self.ws_connected and self.queue_remaining == 0 and not self.running and not self.pending

    def missing_flags(self) -> list[str]:
        if self.demo or self.remote or not self.stats:
            return []
        argv = self.stats.get("system", {}).get("argv") or []
        need = self.settings.get("comfy", "required_flags", default=[])
        return [f for f in need if f not in argv]

    def status(self) -> dict:
        running = None
        if self.running:
            pid = self.running[0][1]
            job = self.owns(pid)
            running = {"prompt_id": pid, "ours": bool(job), "job_id": job}
        dev = (self.stats or {}).get("devices") or [{}]
        sysinfo = (self.stats or {}).get("system") or {}
        state = self.state
        if self.demo and state in ("online", "busy"):
            pass
        return {
            "backend": self.backend_id,
            "remote": self.remote,
            "state": state,
            "url": self.url,
            "pid": self.pid,
            "install": (self.proc_info or {}).get("install"),
            "install_ok": (self.proc_info or {}).get("install_ok"),
            "version": sysinfo.get("comfyui_version"),
            "missing_flags": self.missing_flags(),
            "queue_remaining": self.queue_remaining,
            "running": running,
            "external": self.external_jobs(),
            "vram_free": dev[0].get("vram_free"),
            "vram_total": dev[0].get("vram_total"),
            "gpu_name": dev[0].get("name"),
            "message": self.message,
            "can_control": (not self.demo) if not self.remote else self.controller is not None,
            "demo": self.demo,
            "log_mode": self.log_mode,
        }

    def publish(self, force: bool = False) -> None:
        st = self.status()
        blob = json.dumps(st, sort_keys=True, default=str)
        if force or blob != self._last_pub:
            self._last_pub = blob
            if self.backend_id == "local":           # the original single-ComfyUI message stays as it was
                self.ctx.hub.publish("comfy", "comfy.status", st, key="comfy.status")
            if self.on_status:
                try:
                    self.on_status()
                except Exception:
                    log.exception("status hook failed")

    def _set_state(self, s: str, message: str | None = None) -> None:
        if s != self.state or message != self.message:
            self.state = s
            self.message = message
            self.publish()

    def external_jobs(self) -> list[dict]:
        out = []
        for running, items in ((True, self.running), (False, self.pending)):
            for it in items:
                try:
                    number, pid, graph = it[0], it[1], it[2]
                except (IndexError, TypeError):
                    continue
                if self.owns(pid):
                    continue
                info = {"prompt_id": pid, "number": number, "running": running}
                if self.describe_graph:
                    try:
                        info.update(self.describe_graph(graph))
                    except Exception:
                        pass
                if self.estimate_graph:
                    try:
                        info["eta_s"] = self.estimate_graph(graph)
                    except Exception:
                        info["eta_s"] = None
                if running:
                    seen = self.ext_seen_running.get(pid)
                    info["elapsed_s"] = round(time.time() - seen) if seen else None
                    p = self.ext_progress.get(pid)
                    if p:
                        info["step"], info["steps_total"] = p.get("step"), p.get("steps")
                        if p.get("s_per_it") and p.get("steps"):
                            info["eta_s"] = round((p["steps"] - p["step"]) * p["s_per_it"] + 60)
                out.append(info)
        return out

    # ---- websocket -----------------------------------------------------------------------------------
    async def _ws_loop(self) -> None:
        backoff = 1.0
        while True:
            try:
                self.stats = await self.client.system_stats(timeout=1.5)
            except ComfyError:
                self.stats = None
                if self.starting_since and time.time() - self.starting_since > 300:
                    self.starting_since = None
                    self._set_state("offline", "ComfyUI 启动超时（5 分钟），请看日志")
                elif not self.starting_since and not self.stopping:
                    self._set_state("offline", self.message if self.state == "offline" else None)
                await asyncio.sleep(2.0 if self.starting_since else 3.0)
                continue
            try:
                async with websockets.connect(self.client.ws_url(self.client_id), proxy=None,
                                              max_size=64 * 1024 * 1024, ping_interval=20,
                                              ping_timeout=60, open_timeout=5, close_timeout=2) as ws:
                    self.ws_connected = True
                    self.starting_since = None
                    backoff = 1.0
                    self._set_state("busy" if self.queue_remaining else "online", None)
                    self.ctx.spawn(self._after_connect(), "comfy-after-connect")
                    async for msg in ws:
                        if isinstance(msg, (bytes, bytearray)):
                            self._on_binary(bytes(msg))
                        else:
                            try:
                                self._on_json(json.loads(msg))
                            except ValueError:
                                pass
            except (OSError, websockets.WebSocketException, asyncio.TimeoutError) as e:
                log.info("comfy ws closed: %s", e)
            except Exception:
                log.exception("comfy ws loop error")
            finally:
                if self.ws_connected:
                    self.ws_connected = False
                    self.running, self.pending = [], []
                    if not self.stopping:
                        self._set_state("offline")
                    for fn in self.connect_listeners:
                        try:
                            r = fn(False)
                            if asyncio.iscoroutine(r):
                                await r
                        except Exception:
                            log.exception("disconnect listener failed")
            await asyncio.sleep(backoff)
            backoff = min(5.0, backoff * 1.6)

    async def _after_connect(self) -> None:
        ok = await self.client.logs_subscribe(self.client_id, True)
        self.log_mode = "internal" if ok else "file"
        if ok:
            raw = await self.client.logs_raw()
            if raw and isinstance(raw.get("entries"), list):
                self._ingest_logs(raw["entries"][-400:], publish=False)
        await self.refresh_queue()
        await self._refresh_proc()
        for fn in self.connect_listeners:
            try:
                r = fn(True)
                if asyncio.iscoroutine(r):
                    await r
            except Exception:
                log.exception("connect listener failed")
        self.publish(force=True)

    def _on_json(self, m: dict) -> None:
        t = m.get("type")
        d = m.get("data") or {}
        if t == "status":
            try:
                self.queue_remaining = int(d["status"]["exec_info"]["queue_remaining"])
            except (KeyError, TypeError, ValueError):
                pass
            self._queue_dirty.set()
            self._set_state("busy" if self.queue_remaining else "online", None)
        elif t == "logs":
            self._ingest_logs(d.get("entries") or [])
            return
        elif t == "execution_start":
            self._queue_dirty.set()
        for fn in self.listeners:
            try:
                fn(t, d)
            except Exception:
                log.exception("comfy listener failed for %s", t)

    def _on_binary(self, b: bytes) -> None:
        if len(b) < 8:
            return
        etype = int.from_bytes(b[0:4], "big")
        meta = None
        if etype == 1:
            img = b[8:]
            fmt = int.from_bytes(b[4:8], "big")
        elif etype == 4:
            jl = int.from_bytes(b[4:8], "big")
            try:
                meta = json.loads(b[8:8 + jl].decode("utf-8"))
            except ValueError:
                meta = None
            img = b[8 + jl:]
            fmt = 1 if (meta or {}).get("image_type", "image/jpeg").endswith("jpeg") else 2
        else:
            return
        for fn in self.binary_listeners:
            try:
                fn(fmt, img, meta)
            except Exception:
                log.exception("binary listener failed")

    def _ingest_logs(self, entries: list, publish: bool = True) -> None:
        new = []
        for e in entries:
            m = ANSI.sub("", str(e.get("m", "")))
            t = e.get("t")
            for part in re.split(r"[\r\n]+", m):
                part = part.rstrip()
                if not part.strip():
                    continue
                if NOISE.search(part):
                    continue
                tq = _tqdm(part)
                if tq:
                    self.live_line = part.strip()
                    pid = self.running[0][1] if self.running else None
                    if pid and not self.owns(pid):
                        self.ext_progress[pid] = tq
                    if tq["step"] != tq["steps"]:
                        continue
                new.append({"t": t, "m": part})
        if new:
            self.log_lines.extend(new)
        if publish and (new or self.live_line):
            self.ctx.hub.publish("log", "log.lines", {"backend": self.backend_id, "lines": new[-200:], "live": self.live_line},
                                 key=None if new else f"log.live:{self.backend_id}")

    # ---- polling -------------------------------------------------------------------------------------
    async def _poll_loop(self) -> None:
        tick = 0
        while True:
            await asyncio.sleep(2.0)
            tick += 1
            if tick % 3 == 0 or (self.pid is None and self.ws_connected):
                await self._refresh_proc()
            if self.ws_connected and tick % 5 == 0:
                try:
                    self.stats = await self.client.system_stats(timeout=3.0)
                except ComfyError:
                    pass
            self.publish()

    async def _refresh_proc(self) -> None:
        if self.remote:
            self.pid = None
            self.proc_info = {"install": self.label, "install_ok": True}
            return
        if self.demo:
            self.pid = None
            self.proc_info = {"install": "演示用假 ComfyUI", "install_ok": True}
            return
        pid = await asyncio.to_thread(proc.find_listener, self.port)
        if pid != self.pid:
            old = self.pid
            self.pid = pid
            if pid:
                root = self.settings.get("comfy", "root")
                others = self.settings.get("comfy", "other_installs", default=[])
                self.proc_info = await asyncio.to_thread(proc.describe, pid, root, others)
            else:
                self.proc_info = None
            if old and pid and old != pid:
                self.restart_counter += 1

    async def _queue_loop(self) -> None:
        while True:
            await self._queue_dirty.wait()
            self._queue_dirty.clear()
            await asyncio.sleep(0.3)
            await self.refresh_queue()

    async def refresh_queue(self) -> None:
        if not self.ws_connected:
            return
        try:
            q = await self.client.queue()
        except ComfyError:
            return
        self.running = q.get("queue_running") or []
        self.pending = sorted(q.get("queue_pending") or [], key=lambda it: it[0])
        now = time.time()
        live = set()
        for it in self.running:
            pid = it[1]
            live.add(pid)
            self.ext_seen_running.setdefault(pid, now)
        for pid in list(self.ext_seen_running):
            if pid not in live:
                self.ext_seen_running.pop(pid, None)
                self.ext_progress.pop(pid, None)
        self.publish()

    async def _file_tail_loop(self) -> None:
        """Fallback when the internal log stream is unavailable (only 100% lines reach the file)."""
        while True:
            await asyncio.sleep(1.5)
            if self.demo or self.log_mode != "file":
                continue
            path = Path(self.settings.get("comfy", "main_dir")) / "user" / f"comfyui_{self.port}.log"
            try:
                size = path.stat().st_size
            except OSError:
                continue
            if self._file_path != path or self._file_pos is None or size < self._file_pos:
                self._file_path = path
                self._file_pos = max(0, size - 20000)
            if size == self._file_pos:
                continue

            def read() -> str:
                with open(path, "rb") as f:
                    f.seek(self._file_pos or 0)
                    data = f.read(size - (self._file_pos or 0))
                return data.decode("utf-8", errors="replace")
            text = await asyncio.to_thread(read)
            self._file_pos = size
            self._ingest_logs([{"t": None, "m": text}])

    # ---- control ---------------------------------------------------------------------------------------
    async def start_comfy(self) -> dict:
        if self.remote:
            if not self.controller:
                raise PermissionError("这台云端机器不能从工作台启动")
            self.starting_since = time.time()
            self._set_state("starting", "正在云端启动 ComfyUI（首次加载会比较久）")
            try:
                return await self.controller.start()
            except Exception:
                self.starting_since = None
                self._set_state("offline")
                raise
        if self.demo:
            raise PermissionError("演示模式不能启动真实的 ComfyUI")
        if self.ws_connected or await asyncio.to_thread(proc.find_listener, self.port):
            return {"ok": True, "message": "ComfyUI 已经在运行"}
        for other in self.settings.get("comfy", "other_installs", default=[]):
            pass
        py = self.settings.get("comfy", "python")
        main = self.settings.get("comfy", "main_dir")
        flags = self.settings.get("comfy", "flags")
        pid = await asyncio.to_thread(proc.start, py, main, flags)
        self.starting_since = time.time()
        self._set_state("starting", "正在启动 ComfyUI（首次加载会比较久）")
        return {"ok": True, "pid": pid}

    async def stop_comfy(self) -> dict:
        if self.remote:
            if not self.controller:
                raise PermissionError("这台云端机器不能从工作台停止")
            self.stopping = True
            self._set_state("stopping", "正在停止云端 ComfyUI")
            try:
                r = await self.controller.stop()
            finally:
                self.stopping = False
            self._set_state("offline")
            return r
        if self.demo:
            raise PermissionError("演示模式不能停止 ComfyUI")
        pid = self.pid or await asyncio.to_thread(proc.find_listener, self.port)
        if not pid:
            self._set_state("offline")
            return {"ok": True, "message": "ComfyUI 没有在运行"}
        self.stopping = True
        self._set_state("stopping", "正在停止 ComfyUI")
        try:
            ok = await asyncio.to_thread(proc.stop, pid)
            await asyncio.to_thread(proc.wait_port_free, self.port, 20.0)
        finally:
            self.stopping = False
        self.pid = None
        self.proc_info = None
        self._set_state("offline", None if ok else "进程没有完全退出")
        return {"ok": ok}

    async def restart_comfy(self) -> dict:
        await self.stop_comfy()
        await asyncio.sleep(1.0)
        return await self.start_comfy()

    async def free(self) -> None:
        await self.client.free(True)
