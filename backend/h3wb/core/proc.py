"""Subprocess helpers for Windows: no console windows, low priority, UTF-8 decoding,
and a retry for the sporadic 0xC0000142 start failure (more likely when commit memory is tight).
Always called from worker threads, never through asyncio subprocesses (which depend on the
event-loop flavour)."""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
IDLE_PRIORITY_CLASS = 0x00000040

_DLL_INIT_FAILED = {0xC0000142, -1073741502, 3221225794}

_PRIORITY = {
    "normal": 0,
    "below_normal": BELOW_NORMAL_PRIORITY_CLASS,
    "idle": IDLE_PRIORITY_CLASS,
}


def tool_path(name: str) -> str:
    """Find ffmpeg / ffprobe: env override, PATH, then the WinGet links folder."""
    env = os.environ.get(f"{name.upper()}_BIN")
    if env and Path(env).exists():
        return env
    found = shutil.which(name)
    if found:
        return found
    links = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links" / f"{name}.exe"
    if links.exists():
        return str(links)
    pkgs = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    if pkgs.exists():
        for p in pkgs.glob(f"Gyan.FFmpeg*/**/bin/{name}.exe"):
            return str(p)
    return name


def run_tool(args: list[str], timeout: float = 120, priority: str = "below_normal",
             input_bytes: bytes | None = None, cwd: str | None = None, binary: bool = False) -> subprocess.CompletedProcess:
    """binary=True keeps stdout as bytes (e.g. raw PCM); stderr is always decoded."""
    flags = CREATE_NO_WINDOW | _PRIORITY.get(priority, 0)
    last = None

    def _decode(cp: subprocess.CompletedProcess) -> subprocess.CompletedProcess:
        if not binary and isinstance(cp.stdout, bytes):
            cp.stdout = cp.stdout.decode("utf-8", errors="replace")
        if isinstance(cp.stderr, bytes):
            cp.stderr = cp.stderr.decode("utf-8", errors="replace")
        return cp

    for attempt in range(3):
        try:
            cp = subprocess.run(args, input=input_bytes, capture_output=True, timeout=timeout,
                                creationflags=flags, cwd=cwd)
        except FileNotFoundError as e:
            raise RuntimeError(f"找不到程序：{args[0]}") from e
        if cp.returncode in _DLL_INIT_FAILED and attempt < 2:
            last = cp
            time.sleep(0.5 * (attempt + 1))
            continue
        return _decode(cp)
    assert last is not None
    return _decode(last)


def popen_tool(args: list[str], priority: str = "below_normal", cwd: str | None = None,
               stdout=subprocess.PIPE, stderr=subprocess.PIPE) -> subprocess.Popen:
    flags = CREATE_NO_WINDOW | _PRIORITY.get(priority, 0)
    for attempt in range(3):
        p = subprocess.Popen(args, stdout=stdout, stderr=stderr, creationflags=flags, cwd=cwd)
        time.sleep(0.05)
        rc = p.poll()
        if rc in _DLL_INIT_FAILED and attempt < 2:
            time.sleep(0.5 * (attempt + 1))
            continue
        return p
    return p


class Spawned:
    def __init__(self, pid: int):
        self.pid = pid


_WMI_PS = r"""
$p = Get-Content -Raw -Encoding UTF8 -LiteralPath $args[0] | ConvertFrom-Json
$si = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ ShowWindow = [uint16]0; EnvironmentVariables = [string[]]$p.env }
$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = [string]$p.cmd; CurrentDirectory = [string]$p.cwd; ProcessStartupInformation = $si }
Write-Output ("{0} {1}" -f $r.ReturnValue, $r.ProcessId)
"""


def _spawn_via_wmi(args: list[str], cwd: str, env: dict) -> Spawned | None:
    """Let the WMI service create the process: it is then nobody's child, so no job object or
    process-tree kill of whatever launched the workbench (a terminal, an IDE, a preview tool) can reach it."""
    import json
    import tempfile
    tmp = Path(tempfile.gettempdir())
    spec = tmp / f"h3wb_spawn_{os.getpid()}_{time.monotonic_ns()}.json"
    script = tmp / "h3wb_spawn.ps1"
    try:
        spec.write_text(json.dumps({"cmd": subprocess.list2cmdline(args), "cwd": cwd,
                                    "env": [f"{k}={v}" for k, v in env.items()]}), encoding="utf-8")
        script.write_text(_WMI_PS, encoding="utf-8-sig")
        cp = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                             "-File", str(script), str(spec)], capture_output=True, timeout=60,
                            creationflags=CREATE_NO_WINDOW)
        parts = cp.stdout.decode("utf-8", errors="replace").split()
        if cp.returncode == 0 and len(parts) >= 2 and parts[-2] == "0" and parts[-1].isdigit():
            return Spawned(int(parts[-1]))
    except (OSError, subprocess.SubprocessError):
        pass
    finally:
        try:
            spec.unlink(missing_ok=True)
        except OSError:
            pass
    return None


def spawn_detached(args: list[str], cwd: str, env: dict | None = None):
    """Start a process that outlives us (ComfyUI): through WMI when possible, else detached with a
    job-object breakaway. Returns something with a ``pid``."""
    base = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
    full_env = dict(os.environ)
    # ComfyUI runs its own embedded Python: never hand it our interpreter's environment
    for k in ("__PYVENV_LAUNCHER__", "VIRTUAL_ENV", "PYTHONHOME", "PYTHONPATH"):
        full_env.pop(k, None)
    if env:
        full_env.update(env)
    via_wmi = _spawn_via_wmi(args, cwd, full_env)
    if via_wmi:
        return via_wmi
    try:
        return subprocess.Popen(args, cwd=cwd, env=full_env, creationflags=base | CREATE_BREAKAWAY_FROM_JOB,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, close_fds=True)
    except OSError:
        return subprocess.Popen(args, cwd=cwd, env=full_env, creationflags=base,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, close_fds=True)
