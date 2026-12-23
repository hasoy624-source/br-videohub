"""A fake ComfyUI 0.41 for demo mode and tests. It never touches the GPU.

Implements the endpoints the workbench uses with the same semantics as the real server
(prompt_id validation, per-client websocket routing, /api/jobs, cancel at step boundaries,
upload naming) and renders a small real MP4 per job with ffmpeg, embedding the ``prompt`` and
``extra_pnginfo`` keys as MP4 tags exactly like SaveVideo.

Magic markers in the prompt text (for demos and tests):
  #fake:oom@3     execution_error "CUDA out of memory" at step 3
  #fake:reject    POST /prompt returns 400 with node errors
  #fake:slow      steps take 3x longer
  #fake:stall@2   no progress for 90 s after step 2
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import socket
import struct
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

from ..core.proc import run_tool, tool_path
from ..graphs.canvas import FPS
from ..graphs.resolve import nodes_of, value

log = logging.getLogger("h3wb.fake")

UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

OBJECT_INFO_COMBOS = {
    "UNETLoader": {"unet_name": ["minimax_h3_ref2va_pruned_int8_convrot.safetensors",
                                 "minimax_h3_fl2va_pruned_int8_convrot.safetensors"],
                   "weight_dtype": ["default", "fp8_e4m3fn"]},
    "CLIPLoader": {"clip_name": ["qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"], "type": ["minimax"]},
    "VAELoader": {"vae_name": ["minimax_h3_video_vae_fp16.safetensors", "minimax_h3_audio_vae_fp32.safetensors"]},
    "LoraLoaderModelOnly": {"lora_name": ["minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors",
                                          "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors"]},
    "ModelAttentionBackend": {"attention": ["pytorch attention", "comfy kitchen attention"]},
    "ResolutionSelector": {"aspect_ratio": ["1:1 (Square)", "2:3 (Portrait Photo)", "3:2 (Photo)",
                                            "3:4 (Portrait Standard)", "4:3 (Standard)",
                                            "9:16 (Portrait Widescreen)", "16:9 (Widescreen)", "21:9 (Ultrawide)"]},
    "KSamplerSelect": {"sampler_name": ["euler", "res_multistep", "dpmpp_2m"]},
    "BasicScheduler": {"scheduler": ["simple", "beta", "normal", "karras"]},
}
OTHER_NODES = ["MiniMaxH3ReferenceToVideo", "MiniMaxH3ImageToVideo", "LoadImage", "LoadAudio", "SaveVideo",
               "CreateVideo", "SamplerCustomAdvanced", "BasicGuider", "RandomNoise", "ComfyMathExpression",
               "PrimitiveFloat", "PrimitiveStringMultiline", "ComfySwitchNode", "VAEDecode", "VAEDecodeAudio",
               "BlockSparseAttention"]


@dataclass
class Item:
    number: int
    prompt_id: str
    graph: dict
    extra: dict
    client_id: str | None
    create_time: int
    cancel: bool = False
    started: float = 0.0


@dataclass
class FakeState:
    root: Path
    speed: float = 1.0
    step_s: float = 1.6
    pending: list[Item] = field(default_factory=list)
    running: Item | None = None
    history: dict[str, dict] = field(default_factory=dict)
    clients: dict[str, WebSocket] = field(default_factory=dict)
    number: int = 0
    loaded_unet: str | None = None
    logs: deque = field(default_factory=lambda: deque(maxlen=500))
    log_subs: set = field(default_factory=set)
    previews: list[bytes] = field(default_factory=list)
    wake: asyncio.Event | None = None
    loop: asyncio.AbstractEventLoop | None = None


def _jpeg_previews(root: Path) -> list[bytes]:
    d = root / "_previews"
    d.mkdir(parents=True, exist_ok=True)
    files = sorted(d.glob("p_*.jpg"))
    if len(files) < 12:
        try:
            run_tool([tool_path("ffmpeg"), "-y", "-v", "error", "-f", "lavfi", "-i",
                      "mandelbrot=s=96x54:rate=12", "-frames:v", "12", "-q:v", "6", str(d / "p_%02d.jpg")],
                     timeout=30)
        except Exception as e:
            log.warning("preview frames failed: %s", e)
        files = sorted(d.glob("p_*.jpg"))
    return [f.read_bytes() for f in files]


def _damage(data: bytes) -> bytes:
    """The damage real cloud downloads showed (2026-11-21): one block written again over the bytes after it,
    three times, the length unchanged, so only a checksum (or the decoder) notices."""
    n = len(data)
    blk = max(1, min(16384, n // 8))
    a = n // 2
    out = bytearray(data)
    for k in range(1, 4):
        s = a + k * blk
        if s + blk > n:
            break
        out[s:s + blk] = data[a:a + blk]
    if bytes(out) == data and n:                 # tiny or repetitive file: still make it differ
        out[n // 2] ^= 0xFF
    return bytes(out)


class FakeComfy:
    def __init__(self, root: Path, speed: float = 1.0, step_s: float = 1.6, port: int = 0):
        self.st = FakeState(root=root, speed=speed, step_s=step_s)
        (root / "input").mkdir(parents=True, exist_ok=True)
        (root / "output").mkdir(parents=True, exist_ok=True)
        self.port = port or _free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.thread: threading.Thread | None = None
        self.server = None
        self.ready = threading.Event()
        self.corrupt_views = 0      # tests: the next N /view answers carry a damaged copy (see _damage)
        self.views = 0              # /view requests served

    # ---- lifecycle ---------------------------------------------------------------------------------
    def start(self) -> "FakeComfy":
        import uvicorn

        app = self.app()
        config = uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="warning", ws="websockets-sansio",
                                lifespan="on", access_log=False)
        self.server = uvicorn.Server(config)

        def run():
            asyncio.run(self.server.serve())

        self.thread = threading.Thread(target=run, name="fake-comfy", daemon=True)
        self.thread.start()
        self.ready.wait(15)
        return self

    def stop(self) -> None:
        if self.server:
            self.server.should_exit = True
        if self.thread:
            self.thread.join(5)

    def app(self) -> Starlette:
        st = self.st

        from contextlib import asynccontextmanager

        @asynccontextmanager
        async def lifespan(app):
            st.loop = asyncio.get_running_loop()
            st.wake = asyncio.Event()
            st.previews = await asyncio.to_thread(_jpeg_previews, st.root)
            task = asyncio.create_task(self._worker())
            self._log("Starting server\n\nTo see the GUI go to: " + self.url)
            self.ready.set()
            yield
            task.cancel()

        return Starlette(lifespan=lifespan, routes=[
            Route("/system_stats", self.system_stats),
            Route("/object_info", self.object_info),
            Route("/object_info/{cls}", self.object_info),
            Route("/prompt", self.prompt, methods=["POST"]),
            Route("/queue", self.queue, methods=["GET", "POST"]),
            Route("/interrupt", self.interrupt, methods=["POST"]),
            Route("/free", self.free, methods=["POST"]),
            Route("/history/{pid}", self.history_one),
            Route("/history", self.history_all),
            Route("/api/jobs", self.jobs),
            Route("/api/jobs/{pid}", self.job),
            Route("/api/jobs/{pid}/cancel", self.cancel, methods=["POST"]),
            Route("/upload/image", self.upload, methods=["POST"]),
            Route("/view", self.view),
            Route("/fake/delete_output", self.delete_output, methods=["POST"]),
            Route("/fake/sha256", self.sha256),
            Route("/internal/logs/raw", self.logs_raw),
            Route("/internal/logs/subscribe", self.logs_subscribe, methods=["PATCH"]),
            WebSocketRoute("/ws", self.ws),
        ])

    # ---- helpers -------------------------------------------------------------------------------------
    def _log(self, m: str) -> None:
        entry = {"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "m": m if m.endswith("\n") else m + "\n"}
        self.st.logs.append(entry)
        for cid in list(self.st.log_subs):
            self._send_json(cid, "logs", {"entries": [entry], "size": {"cols": 120, "rows": 30}})

    def _send_json(self, cid: str | None, t: str, d: dict) -> None:
        targets = [self.st.clients[cid]] if cid and cid in self.st.clients else (list(self.st.clients.values()) if cid is None else [])
        for ws in targets:
            asyncio.ensure_future(_safe_send_text(ws, json.dumps({"type": t, "data": d})))

    def _send_bytes(self, cid: str | None, data: bytes) -> None:
        if cid and cid in self.st.clients:
            asyncio.ensure_future(_safe_send_bytes(self.st.clients[cid], data))

    def _status(self) -> None:
        q = len(self.st.pending) + (1 if self.st.running else 0)
        self._send_json(None, "status", {"status": {"exec_info": {"queue_remaining": q}}})

    def _queue_tuple(self, it: Item) -> list:
        return [it.number, it.prompt_id, it.graph, it.extra, list(_outputs(it.graph))]

    # ---- http ----------------------------------------------------------------------------------------
    async def system_stats(self, request: Request):
        return JSONResponse({
            "system": {"os": "win32", "ram_total": 33457922048, "ram_free": 12000000000,
                       "comfyui_version": "0.41.0 (演示)", "python_version": "3.13.11", "pytorch_version": "2.13.0+cu130",
                       "embedded_python": False,
                       "argv": ["main.py", "--listen", "127.0.0.1", "--port", "8188", "--vram-headroom", "3",
                                "--reserve-vram", "2", "--disable-async-offload", "--disable-pinned-memory"]},
            "devices": [{"name": "cuda:0 演示显卡", "type": "cuda", "index": 0, "vram_total": 10737418240,
                         "vram_free": 6200000000, "torch_vram_total": 0, "torch_vram_free": 0}],
        })

    async def object_info(self, request: Request):
        cls = request.path_params.get("cls")

        def node(c: str) -> dict:
            req = {k: [v] for k, v in OBJECT_INFO_COMBOS.get(c, {}).items()}
            return {"input": {"required": req}, "name": c, "display_name": c, "output": []}

        if cls:
            if cls not in OBJECT_INFO_COMBOS and cls not in OTHER_NODES:
                return JSONResponse({})
            return JSONResponse({cls: node(cls)})
        return JSONResponse({c: node(c) for c in [*OBJECT_INFO_COMBOS, *OTHER_NODES]})

    async def prompt(self, request: Request):
        body = await request.json()
        graph = body.get("prompt")
        if not isinstance(graph, dict):
            return JSONResponse({"error": {"type": "invalid_prompt", "message": "Cannot execute because prompt is missing"},
                                 "node_errors": {}}, status_code=400)
        pid = body.get("prompt_id") or str(uuid.uuid4())
        if not UUID_RE.match(pid):
            return JSONResponse({"error": {"type": "invalid_prompt", "message": "invalid prompt_id"}}, status_code=400)
        if pid in self.st.history or any(i.prompt_id == pid for i in self.st.pending) or (self.st.running and self.st.running.prompt_id == pid):
            return JSONResponse({"error": {"type": "invalid_prompt", "message": "prompt_id already exists"}}, status_code=400)
        text = _prompt_text(graph)
        if "#fake:reject" in text:
            nid = (nodes_of(graph, "UNETLoader") or ["1"])[0]
            return JSONResponse({"error": {"type": "prompt_outputs_failed_validation", "message": "Prompt outputs failed validation"},
                                 "node_errors": {nid: {"class_type": "UNETLoader", "errors": [
                                     {"type": "value_not_in_list", "message": "Value not in list",
                                      "details": "unet_name: 'missing.safetensors' not in [...]"}]}}}, status_code=400)
        self.st.number += 1
        extra = dict(body.get("extra_data") or {})
        extra["create_time"] = int(time.time() * 1000)
        cid = body.get("client_id")
        if cid:
            extra["client_id"] = cid
        it = Item(self.st.number, pid, graph, extra, cid, extra["create_time"])
        if body.get("front"):
            self.st.pending.insert(0, it)
        else:
            self.st.pending.append(it)
        self._log(f"got prompt")
        self._status()
        self.st.wake.set()
        return JSONResponse({"prompt_id": pid, "number": it.number, "node_errors": {}})

    async def queue(self, request: Request):
        if request.method == "POST":
            body = await request.json()
            if body.get("clear"):
                self.st.pending.clear()
            for pid in body.get("delete", []) or []:
                self.st.pending = [i for i in self.st.pending if i.prompt_id != pid]
            self._status()
            return JSONResponse({})
        running = [self._queue_tuple(self.st.running)] if self.st.running else []
        return JSONResponse({"queue_running": running, "queue_pending": [self._queue_tuple(i) for i in self.st.pending]})

    async def interrupt(self, request: Request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        pid = body.get("prompt_id")
        if self.st.running and (not pid or pid == self.st.running.prompt_id):
            self.st.running.cancel = True
        return Response(status_code=200)

    async def free(self, request: Request):
        self.st.loaded_unet = None
        self._log("Unloading models")
        return Response(status_code=200)

    async def history_one(self, request: Request):
        pid = request.path_params["pid"]
        h = self.st.history.get(pid)
        return JSONResponse({pid: h} if h else {})

    async def history_all(self, request: Request):
        return JSONResponse(self.st.history)

    def _job_dict(self, pid: str) -> dict | None:
        h = self.st.history.get(pid)
        if h:
            msgs = h["status"]["messages"]
            start = end = None
            err = None
            interrupted = False
            for name, data in msgs:
                if name == "execution_start":
                    start = data.get("timestamp")
                elif name in ("execution_success", "execution_error", "execution_interrupted"):
                    end = data.get("timestamp")
                    if name == "execution_error":
                        err = data
                    if name == "execution_interrupted":
                        interrupted = True
            st = h["status"]["status_str"]
            status = "completed" if st == "success" else ("cancelled" if interrupted else "failed")
            return {"id": pid, "status": status, "priority": h["prompt"][0], "create_time": h["prompt"][3].get("create_time"),
                    "execution_start_time": start, "execution_end_time": end, "execution_error": err,
                    "outputs": h["outputs"], "execution_status": h["status"],
                    "workflow": {"prompt": h["prompt"][2], "extra_data": h["prompt"][3]}}
        if self.st.running and self.st.running.prompt_id == pid:
            it = self.st.running
            return {"id": pid, "status": "in_progress", "priority": it.number, "create_time": it.create_time}
        for it in self.st.pending:
            if it.prompt_id == pid:
                return {"id": pid, "status": "pending", "priority": it.number, "create_time": it.create_time}
        return None

    async def job(self, request: Request):
        d = self._job_dict(request.path_params["pid"])
        if not d:
            return JSONResponse({"error": "Job not found"}, status_code=404)
        return JSONResponse(d)

    async def jobs(self, request: Request):
        items = []
        if self.st.running:
            items.append(self._job_dict(self.st.running.prompt_id))
        items += [self._job_dict(i.prompt_id) for i in self.st.pending]
        items += [self._job_dict(pid) for pid in list(self.st.history)[-50:]]
        return JSONResponse({"jobs": [i for i in items if i], "pagination": {"offset": 0, "limit": 50, "total": len(items)}})

    async def cancel(self, request: Request):
        pid = request.path_params["pid"]
        if self.st.running and self.st.running.prompt_id == pid:
            self.st.running.cancel = True
            return JSONResponse({"cancelled": True})
        before = len(self.st.pending)
        self.st.pending = [i for i in self.st.pending if i.prompt_id != pid]
        if len(self.st.pending) != before:
            self._status()
            return JSONResponse({"cancelled": True})
        if pid in self.st.history:
            return JSONResponse({"cancelled": False})
        return JSONResponse({"error": "Job not found"}, status_code=404)

    async def upload(self, request: Request):
        form = await request.form()
        f = form.get("image")
        if f is None:
            return Response(status_code=400)
        sub = str(form.get("subfolder") or "")
        name = Path(f.filename).name
        data = await f.read()
        d = self.st.root / "input" / sub
        d.mkdir(parents=True, exist_ok=True)
        target = d / name
        overwrite = str(form.get("overwrite") or "").lower() in ("true", "1")
        if target.exists() and not overwrite and target.read_bytes() != data:
            i = 1
            while (d / f"{target.stem} ({i}){target.suffix}").exists():
                i += 1
            target = d / f"{target.stem} ({i}){target.suffix}"
        target.write_bytes(data)
        return JSONResponse({"name": target.name, "subfolder": sub, "type": "input"})

    async def view(self, request: Request):
        q = request.query_params
        base = self.st.root / (q.get("type") or "output")
        p = (base / (q.get("subfolder") or "") / (q.get("filename") or "")).resolve()
        if base.resolve() not in p.parents or not p.is_file():
            return Response(status_code=404)
        self.views += 1
        if self.corrupt_views > 0:
            self.corrupt_views -= 1
            return Response(_damage(p.read_bytes()), media_type="video/mp4")
        return FileResponse(p)

    async def sha256(self, request: Request):
        """Demo only: what ``sha256sum`` prints on a real cloud machine, so downloads can be checked."""
        import hashlib
        q = request.query_params
        base = (self.st.root / (q.get("type") or "output")).resolve()
        p = (base / (q.get("subfolder") or "") / (q.get("filename") or "")).resolve()
        if base not in p.parents or not p.is_file():
            return JSONResponse({"sha256": None}, status_code=404)
        return JSONResponse({"sha256": hashlib.sha256(p.read_bytes()).hexdigest()})

    async def delete_output(self, request: Request):
        """Demo only: lets the workbench remove the "cloud" copy after downloading it."""
        body = await request.json()
        base = (self.st.root / "output").resolve()
        p = (base / (body.get("subfolder") or "") / (body.get("filename") or "")).resolve()
        if base not in p.parents or not p.is_file():
            return JSONResponse({"deleted": False}, status_code=404)
        p.unlink()
        return JSONResponse({"deleted": True})

    async def logs_raw(self, request: Request):
        return JSONResponse({"entries": list(self.st.logs), "size": {"cols": 120, "rows": 30}})

    async def logs_subscribe(self, request: Request):
        body = await request.json()
        cid = body.get("clientId")
        if body.get("enabled"):
            self.st.log_subs.add(cid)
        else:
            self.st.log_subs.discard(cid)
        return Response(status_code=200)

    async def ws(self, ws: WebSocket):
        cid = ws.query_params.get("clientId") or uuid.uuid4().hex
        old = self.st.clients.get(cid)
        await ws.accept()
        if old:
            try:
                await old.close()
            except Exception:
                pass
        self.st.clients[cid] = ws
        q = len(self.st.pending) + (1 if self.st.running else 0)
        await ws.send_text(json.dumps({"type": "status", "data": {"status": {"exec_info": {"queue_remaining": q}}, "sid": cid}}))
        if self.st.running and self.st.running.client_id == cid:
            await ws.send_text(json.dumps({"type": "executing", "data": {"node": None}}))
        try:
            while True:
                await ws.receive_text()
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            if self.st.clients.get(cid) is ws:
                self.st.clients.pop(cid, None)

    # ---- worker ----------------------------------------------------------------------------------------
    async def _worker(self) -> None:
        while True:
            if not self.st.pending:
                self.st.wake.clear()
                await self.st.wake.wait()
                continue
            it = self.st.pending.pop(0)
            self.st.running = it
            self._status()
            try:
                await self._run(it)
            except Exception:
                log.exception("fake job crashed")
            finally:
                self.st.running = None
                self._status()

    async def _sleep(self, it: Item, seconds: float) -> bool:
        end = time.monotonic() + seconds / max(0.01, self.st.speed)
        while time.monotonic() < end:
            if it.cancel:
                return False
            await asyncio.sleep(min(0.05, end - time.monotonic()) if end > time.monotonic() else 0)
        return not it.cancel

    async def _run(self, it: Item) -> None:
        g, cid, pid = it.graph, it.client_id, it.prompt_id
        msgs: list = []

        def add(name: str, data: dict) -> None:
            data = {**data, "prompt_id": pid, "timestamp": int(time.time() * 1000)}
            msgs.append([name, data])
            self._send_json(cid, name, data)

        def executing(node: str | None) -> None:
            self._send_json(cid, "executing", {"node": node, "display_node": node, "prompt_id": pid})
            if node:
                self._send_json(cid, "progress_state", {"prompt_id": pid, "nodes": {node: {
                    "value": 0, "max": 1, "state": "running", "node_id": node, "prompt_id": pid,
                    "display_node_id": node, "parent_node_id": None, "real_node_id": node}}})

        text = _prompt_text(g)
        p = _params(g)
        steps = p["steps"] or 20
        sampler = (nodes_of(g, "SamplerCustomAdvanced") or ["0"])[0]
        unet = p["unet"]
        cold = self.st.loaded_unet != unet
        self.st.loaded_unet = unet
        oom = re.search(r"#fake:oom@(\d+)", text)
        stall = re.search(r"#fake:stall@(\d+)", text)
        slow = 3.0 if "#fake:slow" in text else 1.0
        it.started = time.time()
        add("execution_start", {})
        cached = [] if cold else nodes_of(g, "UNETLoader") + nodes_of(g, "CLIPLoader") + nodes_of(g, "VAELoader")
        add("execution_cached", {"nodes": cached})
        for loader in nodes_of(g, "UNETLoader") + nodes_of(g, "CLIPLoader") + nodes_of(g, "VAELoader"):
            if loader in cached:
                continue
            executing(loader)
            if not await self._sleep(it, 0.4):
                return self._interrupted(it, msgs, loader, add)
        for c in ("MiniMaxH3ReferenceToVideo", "MiniMaxH3ImageToVideo"):
            for nid in nodes_of(g, c):
                executing(nid)
                self._log(f"Requested to load MiniMaxH3TEModel_\nloaded completely; MiniMaxH3TEModel_ prepared")
                if not await self._sleep(it, 2.5):
                    return self._interrupted(it, msgs, nid, add)
        for extra in nodes_of(g, "ModelAttentionBackend") + nodes_of(g, "BlockSparseAttention"):
            executing(extra)
        executing(sampler)
        self._log("Requested to load MiniMaxH3\nMiniMaxH3 prepared")
        if cold and not await self._sleep(it, 4.0):
            return self._interrupted(it, msgs, sampler, add)
        rnd = random.Random(p.get("seed") or 1)
        t_start = time.time()
        for k in range(1, steps + 1):
            dur = self.st.step_s * slow * (1.0 + rnd.uniform(-0.12, 0.12)) * (1.1 if k == 1 else 1.0)
            if not await self._sleep(it, dur):
                return self._interrupted(it, msgs, sampler, add)
            if oom and k == int(oom.group(1)):
                err = {"node_id": sampler, "node_type": "SamplerCustomAdvanced", "executed": [],
                       "exception_message": "CUDA out of memory. Tried to allocate 2.81 GiB. GPU 0 has a total capacity of 10.00 GiB of which 412.00 MiB is free.",
                       "exception_type": "torch.OutOfMemoryError", "traceback": ["  File \"comfy/ldm/minimax/model.py\" ..."],
                       "current_inputs": {}, "current_outputs": []}
                add("execution_error", err)
                self._finish(it, msgs, "error", {})
                return
            self._send_json(cid, "progress", {"value": k, "max": steps, "prompt_id": pid, "node": sampler})
            self._send_json(cid, "progress_state", {"prompt_id": pid, "nodes": {sampler: {
                "value": k, "max": steps, "state": "running", "node_id": sampler, "prompt_id": pid,
                "display_node_id": sampler, "parent_node_id": None, "real_node_id": sampler}}})
            if self.st.previews and it.extra.get("preview_method") not in (None, "none"):
                img = self.st.previews[(k - 1) % len(self.st.previews)]
                self._send_bytes(cid, struct.pack(">II", 1, 1) + img)
            el = time.time() - t_start
            rate = el / k
            bar = "█" * int(10 * k / steps)
            self._log(f"{int(100 * k / steps):3d}%|{bar:<10}| {k}/{steps} [{_mmss(el)}<{_mmss(rate * (steps - k))}, {rate:.2f}s/it]")
            if stall and k == int(stall.group(1)):
                if not await self._sleep(it, 90):
                    return self._interrupted(it, msgs, sampler, add)
        for c in ("VAEDecodeAudio", "VAEDecode"):
            for nid in nodes_of(g, c):
                executing(nid)
                if not await self._sleep(it, 1.2):
                    return self._interrupted(it, msgs, nid, add)
        create = (nodes_of(g, "CreateVideo") or [None])[0]
        save = (nodes_of(g, "SaveVideo") or [None])[0]
        if create:
            executing(create)
        out = None
        if save:
            executing(save)
            out = await asyncio.to_thread(self._render, it, p)
        outputs = {}
        if save and out:
            rel = out.parent.relative_to(self.st.root / "output")
            sub = "" if str(rel) in (".", "") else rel.as_posix()
            outputs[save] = {"images": [{"filename": out.name, "subfolder": sub, "type": "output"}], "animated": [True]}
            self._send_json(cid, "executed", {"node": save, "display_node": save, "output": outputs[save], "prompt_id": pid})
        add("execution_success", {})
        self._finish(it, msgs, "success", outputs)
        el = time.time() - it.started
        self._log(f"Prompt executed in {el:.2f} seconds")

    def _interrupted(self, it: Item, msgs: list, node: str, add) -> None:
        add("execution_interrupted", {"node_id": node, "node_type": it.graph.get(node, {}).get("class_type", ""), "executed": []})
        self._log("Processing interrupted")
        self._finish(it, msgs, "error", {})

    def _finish(self, it: Item, msgs: list, status_str: str, outputs: dict) -> None:
        self.st.history[it.prompt_id] = {
            "prompt": [it.number, it.prompt_id, it.graph, it.extra, list(outputs)],
            "outputs": outputs,
            "status": {"status_str": status_str, "completed": status_str == "success", "messages": msgs},
            "meta": {},
        }
        self._send_json(it.client_id, "executing", {"node": None, "prompt_id": it.prompt_id})

    def _render(self, it: Item, p: dict) -> Path | None:
        prefix = p["prefix"] or "video/ComfyUI"
        rel = Path(prefix)
        folder = self.st.root / "output" / rel.parent
        folder.mkdir(parents=True, exist_ok=True)
        stem = rel.name
        n = 1
        while (folder / f"{stem}_{n:05d}_.mp4").exists():
            n += 1
        target = folder / f"{stem}_{n:05d}_.mp4"
        frames = p["frames"] or 124
        dur = frames / FPS
        w, h = p["width"] or 864, p["height"] or 480
        meta = {"prompt": json.dumps(it.graph, ensure_ascii=False)}
        for k, v in (it.extra.get("extra_pnginfo") or {}).items():
            meta[k] = json.dumps(v, ensure_ascii=False)
        meta_file = folder / f".{stem}_{n:05d}.ffmeta"
        meta_file.write_text(";FFMETADATA1\n" + "".join(f"{k}={_ffesc(v)}\n" for k, v in meta.items()), encoding="utf-8")
        seed = int(p.get("seed") or 0)
        srcs = ["mandelbrot", "testsrc2", "life=mold=10:ratio=0.1:death_color=#203040:life_color=#ccff00", "cellauto=rule=110", "smptehdbars", "rgbtestsrc"]
        n_shots = 3 if dur >= 6 else 2
        cut = [dur * (i + 1) / n_shots for i in range(n_shots - 1)]
        parts, labels = [], []
        for i in range(n_shots):
            seg = (cut[i] if i < len(cut) else dur) - (cut[i - 1] if i > 0 else 0)
            src = srcs[(seed + i) % len(srcs)]
            parts.append(f"{src}:size={w}x{h}:rate={FPS}" if "=" in src else f"{src}=size={w}x{h}:rate={FPS}")
            labels.append(seg)
        vf = ";".join(f"{parts[i]},trim=duration={labels[i]:.3f},setpts=PTS-STARTPTS,format=yuv420p[v{i}]" for i in range(n_shots))
        vf += ";" + "".join(f"[v{i}]" for i in range(n_shots)) + f"concat=n={n_shots}:v=1:a=0[v]"
        aexpr = "0.25*sin(2*PI*(220+40*floor(t/3))*t)*between(mod(t\\,3.3)\\,0.6\\,2.4)"
        cmd = [tool_path("ffmpeg"), "-y", "-v", "error", "-filter_complex", vf + f";aevalsrc='{aexpr}':s=32000:d={dur:.3f}[a]",
               "-i", str(meta_file), "-map", "[v]", "-map", "[a]", "-map_metadata", "0",
               "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ac", "2",
               "-t", f"{dur:.3f}", "-movflags", "+use_metadata_tags+faststart", str(target)]
        cp = run_tool(cmd, timeout=120)
        try:
            meta_file.unlink()
        except OSError:
            pass
        if cp.returncode != 0 or not target.exists():
            log.warning("fake render failed: %s", cp.stderr[-800:])
            return None
        return target


def _ffesc(s: str) -> str:
    return re.sub(r"([=;#\\\n])", r"\\\1", s)


def _mmss(s: float) -> str:
    s = int(max(0, s))
    return f"{s // 60:02d}:{s % 60:02d}"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def _safe_send_text(ws: WebSocket, text: str) -> None:
    try:
        await ws.send_text(text)
    except Exception:
        pass


async def _safe_send_bytes(ws: WebSocket, data: bytes) -> None:
    try:
        await ws.send_bytes(data)
    except Exception:
        pass


def _outputs(graph: dict) -> list[str]:
    return nodes_of(graph, "SaveVideo")


def _prompt_text(graph: dict) -> str:
    for c in ("MiniMaxH3ReferenceToVideo", "MiniMaxH3ImageToVideo"):
        for nid in nodes_of(graph, c):
            v = value(graph, graph[nid]["inputs"].get("prompt"))
            if isinstance(v, str):
                return v
    return ""


def _params(graph: dict) -> dict:
    out: dict[str, Any] = {"steps": None, "frames": None, "width": None, "height": None, "seed": None,
                           "prefix": None, "unet": None}
    for nid in nodes_of(graph, "BasicScheduler"):
        out["steps"] = value(graph, graph[nid]["inputs"].get("steps"))
    for c in ("MiniMaxH3ReferenceToVideo", "MiniMaxH3ImageToVideo"):
        for nid in nodes_of(graph, c):
            ins = graph[nid]["inputs"]
            out["frames"] = value(graph, ins.get("length"))
            out["width"] = value(graph, ins.get("width"))
            out["height"] = value(graph, ins.get("height"))
    for nid in nodes_of(graph, "RandomNoise"):
        out["seed"] = value(graph, graph[nid]["inputs"].get("noise_seed"))
    for nid in nodes_of(graph, "SaveVideo"):
        out["prefix"] = graph[nid]["inputs"].get("filename_prefix")
    for nid in nodes_of(graph, "UNETLoader"):
        out["unet"] = graph[nid]["inputs"].get("unet_name")
    return out


def start_fake(root: Path, speed: float = 1.0, step_s: float = 1.6, port: int = 0) -> FakeComfy:
    return FakeComfy(root, speed=speed, step_s=step_s, port=port).start()
