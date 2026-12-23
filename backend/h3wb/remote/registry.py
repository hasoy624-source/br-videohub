"""Every compute backend the workbench can send jobs to: "local" (this PC) plus cloud machines.

A cloud backend is a ComfyUI reached through an SSH tunnel (kind "ssh"), or, in demo mode, a second fake
ComfyUI reached directly by URL (kind "url"). To the job engine they all look the same: a ComfyService plus
a few extra operations (download an output, delete the cloud copy).

Cloud configs live in settings ``compute.remotes``; private keys are files under data\\ssh (never in settings).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from ..comfy.client import DownloadMismatch
from ..comfy.objectinfo import ObjectInfo
from ..comfy.service import ComfyService
from ..config import ROOT
from ..core.proc import run_tool, tool_path
from ..db import now_ms
from .providers import PROVIDERS, preset
from .ssh import Link, SshError, Target, Tunnel, free_port, install_key, parse_command

log = logging.getLogger("h3wb.compute")

ID_RE = re.compile(r"^[a-z0-9][a-z0-9\-]{1,31}$")
REMOTE_PATH_RE = re.compile(r"^/[A-Za-z0-9._/\-]{1,200}$")
SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9._\-]{1,200}$")
SETUP_SCRIPT = ROOT / "scripts" / "remote" / "h3_setup.sh"

TEST_SCRIPT = r"""set +e
ROOT='{root}'
echo "H3WB_OK=1"
echo "H3WB_UNAME=$(uname -sr)"
echo "H3WB_GPU=$(nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader 2>/dev/null | head -n1)"
echo "H3WB_PY=$(python3 --version 2>&1)"
if [ -d "$ROOT" ]; then
  echo "H3WB_ROOT=exists"
  touch "$ROOT/.h3wb_w" 2>/dev/null && rm -f "$ROOT/.h3wb_w" && echo "H3WB_ROOTW=1"
  df -B1 --output=target,fstype,avail "$ROOT" 2>/dev/null | tail -n 1 | awk '{{print "H3WB_ROOTMNT="$1"|"$2"|"$3}}'
else
  echo "H3WB_ROOT=missing"
fi
df -B1 --output=target,fstype,size,avail 2>/dev/null | sed 1d | while read t f s a; do
  case "$f" in tmpfs|devtmpfs|proc|sysfs|cgroup|cgroup2|mqueue|devpts|shm|nsfs|autofs|overlay) [ "$t" = "/" ] || continue;; esac
  case "$t" in /proc*|/sys*|/dev*|/etc/*|/run*) continue;; esac
  echo "H3WB_DF=$t|$f|$s|$a"
done
[ -f "$ROOT/.h3wb_deployed" ] && [ -f "$ROOT/start.sh" ] && echo "H3WB_DEPLOYED=1"
P="$(cat {stage}/setup.pid 2>/dev/null)"; [ -n "$P" ] && kill -0 "$P" 2>/dev/null && echo "H3WB_SETUP=running"
echo "H3WB_COMFY=$(curl -s -m 3 -o /dev/null -w '%{{http_code}}' http://127.0.0.1:{port}/system_stats 2>/dev/null)"
"""

STAGE = "/tmp/h3wb-setup"          # the setup script, its source package and log (system disk: transient is fine)
SOURCE_SKIP = ("tests/", "tests-unit/", ".github/", ".ci/")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")


# ---- verified downloads ----------------------------------------------------------------------------------
# 2026-11-21: three cloud videos arrived damaged although their size was right. Inside each, one 16 KiB block
# was repeated over the real bytes (starting near 4.4 MiB), so the picture broke up from there to the end.
# Every download is now compared with the cloud file's SHA-256, fetched again when it differs, and the cloud copy
# is only deleted once the local copy matches and decodes cleanly.
@dataclass
class CloudFile:
    """A cloud output downloaded into data\\cloud, and how sure we are that it is intact."""
    path: Path
    sha256: str
    verified: bool                 # equal to the SHA-256 the cloud machine computed for its own copy
    via: str = "tunnel"            # tunnel: ComfyUI /view through the SSH tunnel | ssh: ``cat`` over the SSH session
    attempts: int = 1              # downloads made, damaged ones included
    damaged: int = 0               # downloads whose bytes differed from the cloud file (thrown away)
    decode_errors: int = -1        # ffmpeg errors decoding the kept file (0 = clean, -1 = not checked)

    @property
    def clean(self) -> bool:
        """Safe to delete the cloud copy: same bytes, and no decode errors (a cloud file that is itself broken is
        kept, in case the cloud storage hands out the right bytes on a later read)."""
        return self.verified and self.decode_errors <= 0


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def decode_errors(path: Path, timeout: float = 300) -> int:
    """How many errors ffmpeg reports while decoding every stream of the file: 0 = clean, -1 = could not check."""
    try:
        cp = run_tool([tool_path("ffmpeg"), "-v", "error", "-nostdin", "-i", str(path), "-f", "null", "-"],
                      timeout=timeout)
    except Exception:                       # ffmpeg missing, or it hung
        return -1
    if cp.returncode != 0 and not (cp.stderr or "").strip():
        return -1
    return len([ln for ln in (cp.stderr or "").splitlines() if ln.strip()])


async def download_verified(client, name: str, sub: str, dest: Path, kind: str, want: str | None,
                            link: Link | None = None, remote_path: str | None = None, attempts: int = 3) -> CloudFile:
    """Download through the tunnel and compare with ``want`` (the cloud file's SHA-256). A damaged copy is thrown
    away and fetched again, up to ``attempts`` times; then once more over the SSH session itself when there is one.
    Raises DownloadMismatch when no copy matches; the caller then keeps the cloud file.
    Without ``want`` (the cloud machine could not be asked) the first complete copy is returned, unverified."""
    damaged = 0
    for n in range(1, attempts + 1):
        try:
            _, digest = await client.download(name, sub, dest, kind, expect_sha256=want)
            return CloudFile(dest, digest, bool(want), "tunnel", n, damaged)
        except DownloadMismatch as e:
            damaged += 1
            log.warning("cloud download of %s came back damaged (%d/%d): %s", name, n, attempts, e)
    if link is not None and remote_path and want:
        tmp = await asyncio.to_thread(link.fetch, remote_path, dest)
        digest = await asyncio.to_thread(sha256_file, tmp)
        if digest == want:
            tmp.replace(dest)
            log.warning("cloud download of %s: intact over the SSH session after %d damaged tunnel copies", name, damaged)
            return CloudFile(dest, digest, True, "ssh", attempts + 1, damaged)
        tmp.unlink(missing_ok=True)
        raise DownloadMismatch(f"下载了 {attempts + 1} 次（{attempts} 次走隧道，1 次直接走 ssh），内容都和云端的原文件对不上")
    raise DownloadMismatch(f"下载了 {attempts} 次，内容都和云端的原文件对不上")


def comfy_source_package(main_dir: Path) -> tuple[bytes, str]:
    """This PC's ComfyUI core as a .tar.gz (git-tracked files only: no models, outputs, custom nodes or venv),
    plus an id that changes whenever the code does. The cloud then runs exactly the version this PC runs."""
    import hashlib
    import io
    import shutil
    import subprocess
    import tarfile
    files: list[str] = []
    commit = ""
    git = shutil.which("git")
    if git and (main_dir / ".git").exists():
        base = [git, "-c", "safe.directory=*", "-C", str(main_dir)]
        cp = subprocess.run(base + ["ls-files", "-z"], capture_output=True, timeout=60, creationflags=0x08000000)
        if cp.returncode == 0:
            files = [f for f in cp.stdout.decode("utf-8", "replace").split("\0") if f]
        cp = subprocess.run(base + ["rev-parse", "HEAD"], capture_output=True, timeout=30, creationflags=0x08000000)
        commit = cp.stdout.decode().strip()[:12] if cp.returncode == 0 else ""
    if not files:
        skip = {"models", "custom_nodes", "input", "output", "user", "temp", ".git", "__pycache__", "venv", ".venv"}
        for p in main_dir.rglob("*"):
            rel = p.relative_to(main_dir).as_posix()
            if p.is_file() and not (set(rel.split("/")[:-1]) & skip) and not p.name.endswith((".pyc", ".log")) \
                    and p.name != "extra_model_paths.yaml":
                files.append(rel)
    files = sorted(f for f in files if not f.startswith(SOURCE_SKIP))
    if "main.py" not in files or "comfyui_version.py" not in files:
        raise ValueError(f"本机 ComfyUI 目录不完整：{main_dir}")
    h = hashlib.sha1()
    buf = io.BytesIO()
    total = 0
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=6) as tar:
        for rel in files:
            p = main_dir / rel
            if not p.is_file():
                continue
            data = p.read_bytes()
            total += len(data)
            if total > 400 * 1024 * 1024:
                raise ValueError("本机 ComfyUI 目录太大，不像是干净的源码")
            h.update(rel.encode("utf-8") + b"\0" + data)
            ti = tarfile.TarInfo(rel)
            ti.size = len(data)
            ti.mtime = int(p.stat().st_mtime)
            ti.mode = 0o755 if rel.endswith(".sh") else 0o644
            tar.addfile(ti, io.BytesIO(data))
    return buf.getvalue(), (commit + "-" if commit else "") + h.hexdigest()[:12]


class RemoteController:
    """Start/stop the cloud ComfyUI with the scripts the setup script wrote."""

    def __init__(self, be: "Backend"):
        self.be = be

    def _link(self) -> Link:
        self.be.link = self.be.link or self.be.make_link()
        return self.be.link

    async def start(self) -> dict:
        if self.be.kind != "ssh":
            return {"ok": True}
        cp = await asyncio.to_thread(self._link().run, f"bash '{self.be.root}/start.sh'", None, 260)
        if cp.returncode != 0:
            tail = (cp.stdout + cp.stderr).strip().splitlines()[-3:]
            raise RuntimeError("云端 ComfyUI 没有启动成功：" + " / ".join(tail)[-300:] if tail else "云端 ComfyUI 没有启动成功（还没部署？）")
        return {"ok": True}

    async def stop(self) -> dict:
        if self.be.kind != "ssh":
            return {"ok": True}
        cp = await asyncio.to_thread(self._link().run, f"bash '{self.be.root}/stop.sh'", None, 60)
        return {"ok": cp.returncode == 0}


class Backend:
    def __init__(self, compute: "Compute", bid: str, kind: str, cfg: dict):
        self.compute = compute
        self.ctx = compute.ctx
        self.id = bid
        self.kind = kind                     # local | ssh | url
        self.cfg = cfg
        self.objinfo = ObjectInfo()
        self.comfy: ComfyService | None = None
        self.link: Link | None = None
        self.tunnel: Tunnel | None = None
        self.gpu: dict | None = None
        self.gpu_hist: deque = deque(maxlen=4000)
        self.session_row: int | None = None
        self.test_result: dict | None = None
        self.deploy: dict = {"state": "idle"}
        self.deploy_log: deque = deque(maxlen=400)
        self._deploy_stop: threading.Event | None = None
        self.idle_since: float | None = None
        self.reminded = False

    # ---- config ----------------------------------------------------------------------------------------
    @property
    def remote(self) -> bool:
        return self.kind != "local"

    @property
    def name(self) -> str:
        return self.cfg.get("name") or ("本机" if self.kind == "local" else self.id)

    @property
    def root(self) -> str:
        return self.cfg.get("root") or preset(self.cfg.get("provider", "ssh"))["root"]

    @property
    def price(self) -> float:
        return float(self.cfg.get("price") or 0.0)

    @property
    def speed(self) -> float:
        return float(self.cfg.get("speed") or 1.0) if self.remote else 1.0

    def key_path(self) -> Path | None:
        k = self.cfg.get("key")
        return (self.ctx.paths.data / k) if k else None

    def target(self) -> Target | None:
        if not self.cfg.get("host"):
            return None
        return Target(self.cfg["host"], int(self.cfg.get("port") or 22), self.cfg.get("user") or "root")

    def make_link(self) -> Link:
        t, k = self.target(), self.key_path()
        if not t:
            raise SshError("还没有填 SSH 连接命令", "other")
        if not k or not k.exists():
            raise SshError("还没有选择私钥文件", "auth")
        return Link(t, k, self.ctx.paths.data / "ssh")

    # ---- cost ------------------------------------------------------------------------------------------
    def connected_seconds_today(self) -> float:
        start = int(time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1)) * 1000)
        rows = self.ctx.db.q("SELECT started_at, ended_at FROM backend_sessions WHERE backend=? AND (ended_at IS NULL OR ended_at>=?)",
                             (self.id, start))
        now = now_ms()
        total = 0
        for r in rows:
            a = max(r["started_at"], start)
            b = r["ended_at"] or now
            total += max(0, b - a)
        return total / 1000

    # ---- status ----------------------------------------------------------------------------------------
    def status(self) -> dict:
        if self.kind=="api":
            v=self.compute.video
            ready=bool(v.models)
            return {"id":self.id,"kind":"api","name":v.name,"provider":v.profile.get("protocol"),"price":0,"speed":1,
                    "demo":self.ctx.demo,"online":ready,"comfy":{"state":"online" if ready else "offline"},
                    "today_s":0,"today_cost":0,"deploy":{},"gpu":None,"tunnel":None}
        c = self.comfy.status() if self.comfy else {"state": "offline"}
        tunnel = None
        if self.kind == "ssh":
            tunnel = {"state": self.tunnel.state if self.tunnel else "down",
                      "error": self.tunnel.error if self.tunnel else None,
                      "error_kind": self.tunnel.error_kind if self.tunnel else None,
                      "since": int(self.tunnel.since * 1000) if self.tunnel and self.tunnel.since else None,
                      "local_port": self.cfg.get("local_port")}
        p = preset(self.cfg.get("provider", "ssh")) if self.remote else {}
        today = self.connected_seconds_today() if self.remote else 0.0
        gpu = self.gpu if self.gpu and time.time() - self.gpu.get("t", 0) < 30 else None
        return {
            "id": self.id,
            "kind": self.kind,
            "name": self.name,
            "provider": self.cfg.get("provider") if self.remote else None,
            "provider_label": p.get("label") if self.remote else None,
            "console": p.get("console") if self.remote else None,
            "host": self.cfg.get("host"),
            "port": self.cfg.get("port"),
            "user": self.cfg.get("user"),
            "root": self.root if self.remote else None,
            "has_key": bool(self.key_path() and self.key_path().exists()) if self.kind == "ssh" else None,
            "price": self.price if self.remote else 0.0,
            "speed": self.speed,
            "gpu_name": (gpu or {}).get("name") or self.cfg.get("gpu") or c.get("gpu_name"),
            "gpu": gpu,
            "tunnel": tunnel,
            "comfy": c,
            "online": bool(self.comfy and self.comfy.online),
            "today_s": round(today),
            "today_cost": round(today / 3600 * self.price, 2) if self.remote else 0.0,
            "test": self.test_result,
            "deploy": self.deploy,
            "delete_remote_output": bool(self.cfg.get("delete_remote_output", True)),
            "models": self.cfg.get("models", "ref2va"),
            "demo": bool(self.cfg.get("demo")),
        }

    # ---- tunnel callbacks ------------------------------------------------------------------------------
    def _on_tunnel(self, state: str, error: str | None) -> None:
        loop = self.compute.loop
        if loop:
            loop.call_soon_threadsafe(self._tunnel_changed, state)

    def _tunnel_changed(self, state: str) -> None:
        db = self.ctx.db
        if state == "up" and self.session_row is None:
            with db.lock:
                cur = db.conn.execute("INSERT INTO backend_sessions(backend, started_at) VALUES(?, ?)", (self.id, now_ms()))
                self.session_row = cur.lastrowid
            self.idle_since, self.reminded = time.time(), False
        elif state != "up" and self.session_row is not None:
            db.x("UPDATE backend_sessions SET ended_at=? WHERE id=?", (now_ms(), self.session_row))
            self.session_row = None
        self.compute.publish()

    def _on_gpu(self, stats: dict) -> None:
        self.gpu = stats
        self.gpu_hist.append((stats["t"], stats.get("util"), stats.get("vram_used"), stats.get("temp"), stats.get("power")))

    def resources_between(self, t0: float, t1: float) -> dict | None:
        """Cloud GPU figures for a finished job (what the local sampler gives for local jobs)."""
        pts = [p for p in self.gpu_hist if t0 <= p[0] <= t1]
        if not pts:
            return None
        util = [p[1] for p in pts if p[1] is not None]
        vram = [p[2] for p in pts if p[2] is not None]
        temp = [p[3] for p in pts if p[3] is not None]
        energy = 0.0
        for a, b in zip(pts, pts[1:]):
            if a[4] is not None:
                energy += a[4] * (b[0] - a[0]) / 3600
        return {"samples": len(pts), "peak_vram": max(vram) if vram else None, "gpu_util_avg": round(sum(util) / len(util), 1) if util else None,
                "gpu_util_max": max(util) if util else None, "max_temp": max(temp) if temp else None, "energy_wh": round(energy, 2),
                "machine": self.name}


class Compute:
    def __init__(self, ctx):
        self.ctx = ctx
        self.backends: dict[str, Backend] = {}
        self.added_hooks: list = []
        self.loop: asyncio.AbstractEventLoop | None = None
        self._last_pub = ""

    # ---- lifecycle -------------------------------------------------------------------------------------
    async def start(self, local: ComfyService, demo_cloud_url: str | None = None) -> None:
        self.loop = asyncio.get_running_loop()
        be = Backend(self, "local", "local", {"name": "本机"})
        be.comfy = local
        be.objinfo = self.ctx.objinfo
        local.on_status = self.publish
        self.backends["local"] = be
        for hook in self.added_hooks:
            r = hook(be)
            if asyncio.iscoroutine(r):
                await r
        from ..providers.video import Video
        self.video=Video(self.ctx)
        self.backends["video-api"]=Backend(self,"video-api","api",{"name":"视频 API","demo":self.ctx.demo})
        for row in self.ctx.engine._active("video-api"):
            self.video.start(row)
        self.publish(force=True)

    async def _add(self, be: Backend) -> None:
        if be.kind == "url":
            url = be.cfg["url"]
        else:
            port = int(be.cfg.get("local_port") or 0)
            if not port:
                port = free_port(18188, {b.cfg.get("local_port") for b in self.backends.values()})
                be.cfg["local_port"] = port
                self._save(be)
            url = f"http://127.0.0.1:{port}"
        svc = ComfyService(self.ctx, url, demo=False, backend_id=be.id, remote=True, label=f"云端 · {be.name}")
        svc.controller = RemoteController(be)
        svc.on_status = self.publish

        async def _oi(connected: bool, be=be):
            if connected:
                await be.objinfo.refresh(be.comfy.client)
        svc.on_connect(_oi)
        be.comfy = svc
        self.backends[be.id] = be
        for hook in self.added_hooks:
            r = hook(be)
            if asyncio.iscoroutine(r):
                await r
        await svc.start()
        if be.kind == "ssh" and be.cfg.get("auto_connect") and be.target() and be.key_path() and be.key_path().exists():
            self._start_tunnel(be)

    async def stop(self) -> None:
        for be in list(self.backends.values()):
            if be.tunnel:
                await be.tunnel.stop()
            if be.remote and be.comfy:
                await be.comfy.close()
            if be.session_row is not None:
                self.ctx.db.x("UPDATE backend_sessions SET ended_at=? WHERE id=?", (now_ms(), be.session_row))

    # ---- lookup ----------------------------------------------------------------------------------------
    def get(self, bid: str | None) -> Backend | None:
        return self.backends.get(bid or "local")

    def default_id(self) -> str:
        d = self.ctx.settings.get("compute", "default", default="local")
        return d if d in self.backends else "local"

    def all_status(self) -> dict:
        return {"default": self.default_id(), "backends": [b.status() for b in self.backends.values()],
                "providers": {}, "setup_script":False}

    def publish(self, force: bool = False) -> None:
        if not self.backends:
            return
        st = self.all_status()
        blob = json.dumps(st, sort_keys=True, default=str)
        if force or blob != self._last_pub:
            self._last_pub = blob
            self.ctx.hub.publish("compute", "compute.status", st, key="compute.status")

    # ---- settings --------------------------------------------------------------------------------------
    def _save(self, be: Backend | None = None, remove: str | None = None) -> None:
        remotes = [r for r in (self.ctx.settings.get("compute", "remotes", default=[]) or []) if r.get("id") != remove]
        if be is not None and be.kind == "ssh":
            remotes = [r for r in remotes if r.get("id") != be.id] + [{k: v for k, v in be.cfg.items() if k != "demo"}]
        self.ctx.settings.update({"compute": {"remotes": remotes}})

    def set_default(self, bid: str) -> None:
        if bid not in self.backends:
            raise ValueError("没有这台算力")
        self.ctx.settings.update({"compute": {"default": bid}})
        self.publish()

    def _clean(self, data: dict, provider: str) -> dict:
        p = preset(provider)
        out: dict = {}
        if "command" in data and data["command"]:
            t = parse_command(data["command"])
            out.update(t.as_dict())
        for k in ("host", "user"):
            if data.get(k):
                out[k] = str(data[k]).strip()
        if data.get("port"):
            out["port"] = int(data["port"])
        if "name" in data and data["name"] is not None:
            out["name"] = str(data["name"]).strip()[:40] or p["label"]
        if "root" in data and data["root"]:
            r = str(data["root"]).strip().rstrip("/")
            if not REMOTE_PATH_RE.match(r) or ".." in r:
                raise ValueError("云端目录要是 /开头 的路径，只能有字母、数字、点、横线和斜线")
            out["root"] = r
        for k, cast in (("price", float), ("speed", float), ("comfy_port", int)):
            if data.get(k) is not None and data.get(k) != "":
                out[k] = cast(data[k])
        if "delete_remote_output" in data:
            out["delete_remote_output"] = bool(data["delete_remote_output"])
        if data.get("models") in ("ref2va", "ref2va,t2v"):
            out["models"] = data["models"]
        return out

    async def add_remote(self, data: dict) -> Backend:
        provider = data.get("provider") if data.get("provider") in PROVIDERS else "ssh"
        p = preset(provider)
        base = provider if provider != "ssh" else "cloud"
        n = 1
        while f"{base}-{n}" in self.backends:
            n += 1
        cfg = {"id": f"{base}-{n}", "provider": provider, "name": p["label"], "user": p["user"], "root": p["root"],
               "comfy_port": 8188, "price": p["price"], "speed": p["speed"], "delete_remote_output": True,
               "models": "ref2va", "auto_connect": False}
        cfg.update(self._clean(data, provider))
        be = Backend(self, cfg["id"], "ssh", cfg)
        self._save(be)
        await self._add(be)
        self.publish()
        return be

    async def update_remote(self, bid: str, data: dict) -> Backend:
        be = self._remote(bid)
        changed = self._clean(data, be.cfg.get("provider", "ssh"))
        moved = any(k in changed and changed[k] != be.cfg.get(k) for k in ("host", "port", "user"))
        be.cfg.update(changed)
        self._save(be)
        if moved and be.tunnel:                      # a new connection command: reconnect to the new address
            await be.tunnel.stop()
            be.tunnel = None
            if be.cfg.get("auto_connect"):
                self._start_tunnel(be)
        be.test_result = None if moved else be.test_result
        self.publish()
        return be

    async def remove_remote(self, bid: str) -> None:
        be = self._remote(bid)
        busy = self.ctx.db.val("SELECT COUNT(*) FROM jobs WHERE backend=? AND state NOT IN ('succeeded','failed','cancelled','lost')", (bid,))
        if busy:
            raise ValueError(f"还有 {busy} 个任务排给这台算力，先删掉或改到本机再移除")
        if be.tunnel:
            await be.tunnel.stop()
        if be.comfy:
            await be.comfy.close()
        k = be.key_path()
        if k and k.exists():
            try:
                import subprocess
                subprocess.run(["icacls", str(k), "/grant", "*S-1-1-0:F"], capture_output=True, timeout=20, creationflags=0x08000000)
                k.unlink()
            except OSError:
                pass
        self.backends.pop(bid, None)
        self._save(remove=bid)
        if self.default_id() == bid:
            self.ctx.settings.update({"compute": {"default": "local"}})
        self.publish()

    def _remote(self, bid: str) -> Backend:
        be = self.backends.get(bid)
        if not be or be.kind == "local":
            raise ValueError("没有这台云端算力")
        if be.kind == "url":
            raise ValueError("模拟云端不能修改")
        return be

    # ---- keys ------------------------------------------------------------------------------------------
    async def set_key(self, bid: str, data: bytes) -> dict:
        be = self._remote(bid)
        dest = self.ctx.paths.data / "ssh" / f"{bid}.key"
        kind = await asyncio.to_thread(install_key, data, dest)
        be.cfg["key"] = f"ssh/{bid}.key"
        self._save(be)
        self.publish()
        return {"ok": True, "type": kind}

    async def use_local_key(self, bid: str, name: str) -> dict:
        if name not in ("id_ed25519", "id_rsa", "id_ecdsa"):
            raise ValueError("只能选 ~/.ssh 里的 id_ed25519 / id_rsa / id_ecdsa")
        src = Path.home() / ".ssh" / name
        if not src.exists():
            raise ValueError(f"本机没有 ~/.ssh/{name}")
        return await self.set_key(bid, src.read_bytes())

    def local_keys(self) -> list[dict]:
        out = []
        for n in ("id_ed25519", "id_rsa", "id_ecdsa"):
            p = Path.home() / ".ssh" / n
            if p.exists():
                pub = p.with_suffix(".pub")
                out.append({"name": n, "pub": pub.read_text(encoding="utf-8", errors="replace").strip() if pub.exists() else None})
        return out

    # ---- connection ------------------------------------------------------------------------------------
    def _start_tunnel(self, be: Backend) -> None:
        link = be.make_link()
        be.link = link
        if be.tunnel:
            be.tunnel._want = False
        be.tunnel = Tunnel(link, int(be.cfg["local_port"]), int(be.cfg.get("comfy_port") or 8188), be._on_tunnel, be._on_gpu)
        be.tunnel.start(self.ctx.spawn)

    async def connect(self, bid: str) -> dict:
        be = self._remote(bid)
        self._start_tunnel(be)
        if not be.cfg.get("auto_connect"):
            be.cfg["auto_connect"] = True
            self._save(be)
        self.publish()
        return {"ok": True}

    async def disconnect(self, bid: str) -> dict:
        be = self._remote(bid)
        if be.tunnel:
            await be.tunnel.stop()
        be.cfg["auto_connect"] = False
        self._save(be)
        self.publish()
        return {"ok": True}

    async def trust_host(self, bid: str) -> dict:
        be = self._remote(bid)
        await asyncio.to_thread(be.make_link().forget_host)
        return {"ok": True}

    async def test(self, bid: str) -> dict:
        be = self._remote(bid)
        link = be.make_link()
        be.link = be.link or link
        t0 = time.time()
        try:
            script = TEST_SCRIPT.format(root=be.root, port=int(be.cfg.get("comfy_port") or 8188), stage=STAGE)
            cp = await asyncio.to_thread(link.run, "bash -s", script.encode(), 45)
        except SshError as e:
            be.test_result = {"ok": False, "error": str(e), "kind": e.kind, "at": now_ms()}
            self.publish()
            return be.test_result
        vals: dict = {"df": []}
        for line in cp.stdout.splitlines():
            if not line.startswith("H3WB_") or "=" not in line:
                continue
            k, v = line[5:].split("=", 1)
            if k == "DF":
                parts = v.split("|")
                if len(parts) == 4:
                    vals["df"].append({"target": parts[0], "fstype": parts[1], "size": _int(parts[2]), "avail": _int(parts[3])})
            else:
                vals[k.lower()] = v.strip()
        gpu = (vals.get("gpu") or "").split(",")
        mnt = (vals.get("rootmnt") or "").split("|")
        root_on_system = (mnt[0] == "/") if mnt and mnt[0] else None
        res = {
            "ok": vals.get("ok") == "1", "at": now_ms(), "ms": round((time.time() - t0) * 1000),
            "uname": vals.get("uname"), "gpu": gpu[0].strip() if gpu and gpu[0] else None,
            "vram_mib": _int(gpu[1].split()[0]) if len(gpu) > 1 and gpu[1].strip() else None,
            "driver": gpu[2].strip() if len(gpu) > 2 else None, "python": vals.get("py"),
            "root": be.root, "root_exists": vals.get("root") == "exists", "root_writable": vals.get("rootw") == "1",
            "root_mount": mnt[0] if mnt and mnt[0] else None, "root_avail": _int(mnt[2]) if len(mnt) > 2 else None,
            "root_on_system_disk": root_on_system, "disks": vals["df"],
            "deployed": vals.get("deployed") == "1", "comfy_up": vals.get("comfy") == "200",
            "setup_running": vals.get("setup") == "running",
        }
        if res["gpu"]:
            be.cfg["gpu"] = f"{res['gpu'].replace('NVIDIA ', '').replace('GeForce ', '')}"
            self._save(be)
        be.test_result = res
        self.publish()
        return res

    # ---- deploy ----------------------------------------------------------------------------------------
    async def start_deploy(self, bid: str, models: str = "ref2va", start: bool = True) -> dict:
        be = self._remote(bid)
        if be.deploy.get("state") == "running":
            raise ValueError("正在部署中")
        if not SETUP_SCRIPT.exists():
            raise ValueError("部署脚本还没准备好（scripts/remote/h3_setup.sh）")
        if models not in ("ref2va", "ref2va,t2v"):
            raise ValueError("模型选择不对")
        link = be.make_link()
        be.link = be.link or link
        be.deploy = {"state": "running", "step": "upload", "msg": "正在连接云端…", "pct": 0, "started_at": now_ms()}
        be.deploy_log.clear()
        be._deploy_stop = threading.Event()
        be.cfg["models"] = models
        self._save(be)
        self.publish()
        self.ctx.spawn(self._deploy(be, link, models, start), f"deploy-{bid}")
        return {"ok": True}

    async def _deploy(self, be: Backend, link: Link, models: str, start: bool) -> None:
        """Upload the script + this PC's ComfyUI source, start the script detached on the cloud machine, then follow
        its log. If the SSH link drops, the script keeps running there and we re-attach."""
        stop = be._deploy_stop
        port = int(be.cfg.get("comfy_port") or 8188)
        p = preset(be.cfg.get("provider", "ssh"))
        try:
            st = await self._ssh(link, f"P=$(cat {STAGE}/setup.pid 2>/dev/null); [ -n \"$P\" ] && kill -0 \"$P\" 2>/dev/null && echo RUNNING", None, 40)
            if "RUNNING" in st.stdout:
                self._dep(be, msg="云端已经在部署了，接着看进度…")
            else:
                self._dep(be, msg="正在打包本机的 ComfyUI（和本机同一版本）…")
                main_dir = Path(self.ctx.settings.get("comfy", "main_dir"))
                pkg, sid = await asyncio.to_thread(comfy_source_package, main_dir)
                self._dep(be, msg=f"上传部署脚本和 ComfyUI 源码（{len(pkg) / 1e6:.0f} MB）…")
                script = SETUP_SCRIPT.read_bytes().replace(b"\r\n", b"\n")
                cp = await self._ssh(link, f"mkdir -p {STAGE} && cat > {STAGE}/h3_setup.sh", script, 120)
                if cp.returncode != 0:
                    raise SshError("上传部署脚本失败：" + (cp.stderr.strip()[-200:] or f"退出码 {cp.returncode}"))
                cp = await self._ssh(link, f"cat > {STAGE}/comfyui-src.tar.gz.part && mv -f {STAGE}/comfyui-src.tar.gz.part {STAGE}/comfyui-src.tar.gz",
                                     pkg, 900)
                if cp.returncode != 0:
                    raise SshError("上传 ComfyUI 源码失败：" + (cp.stderr.strip()[-200:] or f"退出码 {cp.returncode}"))
                if stop.is_set():
                    raise SshError("部署被取消")
                args = (f"--root '{be.root}' --models {models} --port {port} --src {sid}" + (" --start" if start else "")
                        + (" --allow-system-disk" if p.get("system_disk_ok") else ""))
                # safe to repeat: if a script is already running (an earlier try did start it), attach instead
                launch = (f"cd {STAGE} && P=$(cat setup.pid 2>/dev/null); "
                          f"if [ -n \"$P\" ] && kill -0 \"$P\" 2>/dev/null; then echo \"$P\"; else "
                          f"rm -f setup.log && S=$(command -v setsid || true) && "
                          f"($S nohup bash h3_setup.sh {args} > setup.log 2>&1 < /dev/null & echo $! > setup.pid) && sleep 1 && cat setup.pid; fi")
                cp = await self._ssh(link, launch, None, 60)
                if cp.returncode != 0 or not cp.stdout.strip():
                    raise SshError("在云端启动部署脚本失败：" + (cp.stderr.strip()[-200:] or f"退出码 {cp.returncode}"))
                self._dep(be, step="check", msg="部署脚本已在云端运行…", pct=1)
            await self._follow_deploy(be, link)
        except SshError as e:
            log.warning("deploy on %s stopped: %s", be.id, e)
            be.deploy.update({"state": "cancelled" if stop.is_set() else "failed", "error": str(e), "finished_at": now_ms()})
        except Exception as e:                         # packaging the local source, unexpected errors
            log.exception("deploy failed")
            be.deploy.update({"state": "failed", "error": str(e), "finished_at": now_ms()})
        else:
            ok = be.deploy.get("step") == "done"
            be.deploy.update({"state": "done" if ok else ("cancelled" if stop.is_set() else "failed"), "finished_at": now_ms()})
            if ok:
                be.test_result = None                  # the next test shows the deployed state
            elif not be.deploy.get("error"):
                tail = [ln for ln in list(be.deploy_log)[-3:] if ln.strip()]
                be.deploy["error"] = "部署没有完成：" + (" / ".join(tail)[-300:] if tail else "云端脚本意外退出")
        self._pub_deploy(be)
        self.publish()

    def _dep(self, be: Backend, **fields) -> None:
        be.deploy.update(fields)
        self._pub_deploy(be)

    async def _ssh(self, link: Link, command: str, stdin: bytes | None = None, timeout: float = 60, tries: int = 4):
        """link.run with a few retries for network hiccups. Only used for commands that are safe to repeat."""
        for i in range(tries):
            try:
                return await asyncio.to_thread(link.run, command, stdin, timeout)
            except SshError as e:
                if e.kind != "network" or i == tries - 1:
                    raise
                log.info("ssh hiccup (%s), retry %d", e, i + 1)
                await asyncio.sleep(4 * (i + 1))

    async def _follow_deploy(self, be: Backend, link: Link) -> None:
        loop = asyncio.get_running_loop()
        stop = be._deploy_stop
        last_pub = [0.0]
        seen = [0]
        exited: list[int] = []

        def on_line(line: str) -> None:
            seen[0] += 1
            if line.startswith("H3WB_EXIT="):
                try:
                    exited.append(int(line.split("=", 1)[1]))
                except ValueError:
                    exited.append(-1)
                return
            if line.startswith("##H3WB "):
                try:
                    ev = json.loads(line[7:])
                except ValueError:
                    return
                be.deploy.update({k: ev.get(k) for k in ("step", "msg", "pct", "file", "done", "total", "speed", "gpu", "torch") if k in ev})
                if ev.get("step") == "error":
                    be.deploy["error"] = ev.get("msg")
            else:
                be.deploy_log.append(line)
            if time.time() - last_pub[0] > 0.7:
                last_pub[0] = time.time()
                loop.call_soon_threadsafe(self._pub_deploy, be)

        drops = 0
        while not stop.is_set():
            cmd = (f"cd {STAGE} && P=$(cat setup.pid 2>/dev/null); "
                   f"if [ -n \"$P\" ] && kill -0 \"$P\" 2>/dev/null; then tail -n +{seen[0] + 1} -F setup.log --pid=\"$P\" 2>/dev/null; "
                   f"else tail -n +{seen[0] + 1} setup.log 2>/dev/null; fi")
            try:
                await asyncio.to_thread(link.stream, cmd, None, on_line, 8 * 3600, stop)
            except SshError as e:
                if e.kind in ("auth", "hostkey") or drops >= 40:
                    raise
                drops += 1
                log.info("deploy log link to %s dropped (%s), reattaching", be.id, e)
                self._dep(be, msg="和云端的连接断了：部署还在云端继续，正在重新连接…")
                for _ in range(min(60, 5 * drops)):
                    if stop.is_set():
                        return
                    await asyncio.sleep(1)
                continue
            if exited or be.deploy.get("step") in ("done", "error"):
                return
            # the log ended without an exit line: still running (tail hiccup) or killed (machine stopped)?
            st = await self._ssh(link, f"P=$(cat {STAGE}/setup.pid 2>/dev/null); [ -n \"$P\" ] && kill -0 \"$P\" 2>/dev/null && echo RUNNING", None, 40)
            if "RUNNING" not in st.stdout:
                be.deploy["error"] = be.deploy.get("error") or "云端的部署脚本中途停了（开发机关机或重启了？）。再点一次部署会接着装"
                return

    def _pub_deploy(self, be: Backend) -> None:
        self.ctx.hub.publish("compute", "compute.deploy", {"id": be.id, "deploy": be.deploy, "log": list(be.deploy_log)[-60:]},
                             key=f"compute.deploy:{be.id}")

    async def cancel_deploy(self, bid: str) -> None:
        be = self._remote(bid)
        if be._deploy_stop:
            be._deploy_stop.set()
        try:                                           # stop the script (and its curl / pip) on the cloud machine too
            link = be.link or be.make_link()
            await asyncio.to_thread(link.run, f"P=$(cat {STAGE}/setup.pid 2>/dev/null); [ -n \"$P\" ] && "
                                              f"{{ kill -TERM -- -\"$P\" 2>/dev/null || {{ pkill -TERM -P \"$P\"; kill -TERM \"$P\"; }}; }}", None, 30)
        except SshError as e:
            log.info("could not stop the cloud setup script: %s", e)

    # ---- outputs ---------------------------------------------------------------------------------------
    @staticmethod
    def _output_name(item: dict) -> tuple[str, str]:
        """(subfolder, filename) of a ComfyUI output item, refused unless both are plain safe names."""
        sub = (item.get("subfolder") or "").replace("\\", "/").strip("/")
        name = item["filename"]
        if not SAFE_NAME_RE.match(name) or ".." in sub or not all(SAFE_NAME_RE.match(s) for s in sub.split("/") if s):
            raise ValueError("云端输出文件名不安全")
        return sub, name

    @staticmethod
    def _remote_output_path(be: Backend, sub: str, name: str) -> str | None:
        path = f"{be.root}/ComfyUI/output/{sub + '/' if sub else ''}{name}"
        return path if REMOTE_PATH_RE.match(path) and ".." not in path else None

    async def remote_sha256(self, be: Backend, sub: str, name: str) -> str | None:
        """SHA-256 of the cloud copy, computed on the cloud machine itself; None when it cannot be asked."""
        try:
            if be.kind == "ssh":
                path = self._remote_output_path(be, sub, name)
                link = be.link or be.make_link()
                if not path:
                    return None
                cp = await asyncio.to_thread(link.run, f"sha256sum -- '{path}'", None, 120)
                digest = (cp.stdout or "").split(" ", 1)[0].strip().lower()
                return digest if cp.returncode == 0 and SHA_RE.match(digest) else None
            if be.kind == "url":                                 # demo / tests: the fake cloud ComfyUI answers
                r = await be.comfy.client.http.get("/fake/sha256", params={"filename": name, "subfolder": sub,
                                                                            "type": "output"}, timeout=30.0)
                digest = str((r.json() or {}).get("sha256") or "").lower() if r.status_code == 200 else ""
                return digest if SHA_RE.match(digest) else None
        except Exception as e:                      # no checksum: the download is kept but marked unverified
            log.info("could not get the cloud checksum of %s: %s", name, e)
        return None

    async def download_output(self, be: Backend, item: dict) -> CloudFile:
        """Download a cloud output into data\\cloud\\<machine>, compared with the cloud machine's own SHA-256 and
        then decoded once with ffmpeg. Raises DownloadMismatch when no copy matched (the cloud file stays)."""
        sub, name = self._output_name(item)
        base = self.ctx.paths.data / "cloud" / be.id
        dest = base / Path(*sub.split("/")) / name if sub else base / name
        want = await self.remote_sha256(be, sub, name)
        link, remote_path = None, None
        if be.kind == "ssh":
            remote_path = self._remote_output_path(be, sub, name)
            try:
                link = be.link or be.make_link()
            except SshError:
                link = None
        res = await download_verified(be.comfy.client, name, sub, dest, item.get("type") or "output", want,
                                      link, remote_path)
        res.decode_errors = await asyncio.to_thread(decode_errors, res.path)
        if res.decode_errors > 0:
            log.warning("cloud output %s has %d decode errors (verified=%s)", name, res.decode_errors, res.verified)
        return res

    async def delete_output(self, be: Backend, item: dict) -> None:
        if not be.cfg.get("delete_remote_output", True):
            return
        sub = (item.get("subfolder") or "").replace("\\", "/").strip("/")
        name = item["filename"]
        if not SAFE_NAME_RE.match(name) or ".." in sub or not all(SAFE_NAME_RE.match(s) for s in sub.split("/") if s):
            return
        try:
            if be.kind == "ssh" and be.link:
                rel = f"{sub}/{name}" if sub else name
                await asyncio.to_thread(be.link.run, f"rm -f -- '{be.root}/ComfyUI/output/{rel}'", None, 30)
            elif be.kind == "url":
                await be.comfy.client.http.post("/fake/delete_output", json={"subfolder": sub, "filename": name})
        except Exception as e:                       # the local copy is safe; a leftover cloud file is harmless
            log.info("could not delete cloud copy %s: %s", name, e)

    # ---- idle reminder ---------------------------------------------------------------------------------
    async def _idle_loop(self) -> None:
        while True:
            await asyncio.sleep(30)
            mins = float(self.ctx.settings.get("compute", "idle_remind_min", default=20) or 0)
            for be in list(self.backends.values()):
                if be.kind != "ssh":
                    continue
                if not be.tunnel or be.tunnel.state != "up":
                    if be.reminded and self.ctx.alerts:
                        self.ctx.alerts.clear(f"cloud_idle:{be.id}")
                    be.idle_since, be.reminded = None, False
                    continue
                busy = self.ctx.db.val("SELECT COUNT(*) FROM jobs WHERE backend=? AND state IN ('queued','preparing','submitting','submitted','running','finalizing','cancelling')", (be.id,))
                if busy or (be.deploy.get("state") == "running"):
                    if be.reminded and self.ctx.alerts:
                        self.ctx.alerts.clear(f"cloud_idle:{be.id}")
                    be.idle_since, be.reminded = time.time(), False
                    continue
                be.idle_since = be.idle_since or time.time()
                if mins > 0 and not be.reminded and time.time() - be.idle_since >= mins * 60 and self.ctx.alerts:
                    be.reminded = True
                    self.ctx.alerts.raise_(f"cloud_idle:{be.id}", "warn", f"{be.name} 已经空闲 {int(mins)} 分钟",
                                           f"云端按开机时长计费（约 ¥{be.price:g}/小时）。不用的话，记得去供应商后台关机。")
            self.publish()


def _int(x) -> int | None:
    try:
        return int(str(x).strip())
    except (TypeError, ValueError):
        return None
