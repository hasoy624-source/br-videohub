"""Find, start and stop the ComfyUI process.

ComfyUI started by the workbench runs detached (it survives a workbench restart, so a 15-minute
job is never killed by closing the browser or the workbench). Stopping kills the process tree of
whatever listens on the ComfyUI port, after the caller confirmed with the user.
"""
from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from urllib.parse import urlparse

import psutil

from ..core.proc import spawn_detached

log = logging.getLogger("h3wb.comfy.proc")


def port_of(url: str) -> int:
    p = urlparse(url)
    return p.port or (443 if p.scheme == "https" else 80)


def find_listener(port: int) -> int | None:
    try:
        for c in psutil.net_connections(kind="tcp"):
            if c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.port == port and c.pid:
                return c.pid
    except (psutil.Error, OSError) as e:
        log.debug("net_connections failed: %s", e)
    return None


def describe(pid: int, known_root: str, others: list[str]) -> dict:
    info: dict = {"pid": pid, "exe": None, "cwd": None, "install": None, "install_ok": None, "cmdline": []}
    try:
        p = psutil.Process(pid)
        info["exe"] = p.exe()
        try:
            info["cwd"] = p.cwd()
        except (psutil.Error, OSError):
            pass
        try:
            info["cmdline"] = p.cmdline()
        except (psutil.Error, OSError):
            pass
        info["started"] = int(p.create_time() * 1000)
    except (psutil.Error, OSError):
        return info
    norm = lambda s: os.path.normcase(os.path.abspath(s)) if s else ""
    exe, cwd = norm(info["exe"]), norm(info["cwd"])
    root = norm(known_root)
    if exe.startswith(root + os.sep) or cwd.startswith(root + os.sep):
        info["install"] = known_root
        info["install_ok"] = True
    else:
        for o in others:
            if exe.startswith(norm(o) + os.sep) or cwd.startswith(norm(o) + os.sep):
                info["install"] = o
                info["install_ok"] = False
                break
        else:
            info["install"] = info["exe"]
            info["install_ok"] = None
    return info


def start(python: str, main_dir: str, flags: list[str]) -> int:
    py = Path(python)
    main = Path(main_dir) / "main.py"
    if not py.exists():
        raise FileNotFoundError(f"找不到 ComfyUI 的 Python：{py}")
    if not main.exists():
        raise FileNotFoundError(f"找不到 ComfyUI 的 main.py：{main}")
    args = [str(py), "-s", "main.py", *[f for f in flags if f != "--auto-launch"]]
    proc = spawn_detached(args, cwd=str(main_dir), env={"PYTHONUTF8": "1"})
    log.info("started ComfyUI pid=%s args=%s", proc.pid, args)
    return proc.pid


def stop(pid: int, timeout: float = 15.0) -> bool:
    try:
        root = psutil.Process(pid)
    except psutil.NoSuchProcess:
        return True
    procs = [root]
    try:
        procs += root.children(recursive=True)
    except psutil.Error:
        pass
    for p in procs:
        try:
            p.terminate()
        except psutil.Error:
            pass
    _, alive = psutil.wait_procs(procs, timeout=timeout)
    for p in alive:
        try:
            p.kill()
        except psutil.Error:
            pass
    _, alive = psutil.wait_procs(alive, timeout=5)
    return not alive


def wait_port_free(port: int, timeout: float = 20.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if not find_listener(port):
            return True
        time.sleep(0.5)
    return False
