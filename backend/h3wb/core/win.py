"""Small Windows helpers (ctypes, no extra dependencies)."""
from __future__ import annotations

import ctypes
import os
import socket
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path

IS_WIN = sys.platform == "win32"

if IS_WIN:
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _shell32 = ctypes.WinDLL("shell32", use_last_error=True)

ERROR_ALREADY_EXISTS = 183
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001

_mutex_handles: list = []


def single_instance(name: str) -> bool:
    """True if we are the first instance holding the named mutex."""
    if not IS_WIN:
        return True
    _k32.CreateMutexW.restype = wintypes.HANDLE
    h = _k32.CreateMutexW(None, False, name)
    err = ctypes.get_last_error()
    if not h:
        return True
    if err == ERROR_ALREADY_EXISTS:
        _k32.CloseHandle(h)
        return False
    _mutex_handles.append(h)
    return True


def keep_awake(on: bool) -> None:
    """Hold off system sleep while jobs are active. Must be called from a long-lived thread."""
    if not IS_WIN:
        return
    flags = ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0)
    _k32.SetThreadExecutionState(ctypes.c_uint(flags))


def reveal(path: str) -> None:
    """Open Explorer with the file selected (explorer.exe returns 1 even on success)."""
    p = os.path.normpath(path)
    if os.path.exists(p):
        subprocess.Popen(["explorer.exe", "/select,", p], creationflags=0x08000000)
    else:
        parent = os.path.dirname(p)
        if os.path.isdir(parent):
            os.startfile(parent)  # type: ignore[attr-defined]


def open_default(path: str) -> None:
    os.startfile(os.path.normpath(path))  # type: ignore[attr-defined]


class _QUNS:
    NOT_PRESENT = 1
    BUSY = 2
    RUNNING_D3D_FULL_SCREEN = 3
    PRESENTATION_MODE = 4
    ACCEPTS_NOTIFICATIONS = 5
    QUIET_TIME = 6
    APP = 7


def fullscreen_state() -> str:
    """'d3d' when a full-screen Direct3D app (a game) runs, 'busy' for other full-screen apps,
    'presentation' for presentation mode, else 'none'."""
    if not IS_WIN:
        return "none"
    state = ctypes.c_int(0)
    try:
        hr = _shell32.SHQueryUserNotificationState(ctypes.byref(state))
    except (AttributeError, OSError):
        return "none"
    if hr != 0:
        return "none"
    return {3: "d3d", 2: "busy", 4: "presentation"}.get(state.value, "none")


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def idle_seconds() -> float:
    if not IS_WIN:
        return 0.0
    lii = _LASTINPUTINFO()
    lii.cbSize = ctypes.sizeof(_LASTINPUTINFO)
    if not _user32.GetLastInputInfo(ctypes.byref(lii)):
        return 0.0
    tick = _k32.GetTickCount()
    return max(0.0, (tick - lii.dwTime) / 1000.0)


def lan_ipv4() -> list[str]:
    """IPv4 addresses of this PC usable from the LAN (no loopback / link-local / virtual 198.18)."""
    ips: list[str] = []
    try:
        import psutil
        for name, addrs in psutil.net_if_addrs().items():
            stats = psutil.net_if_stats().get(name)
            if stats and not stats.isup:
                continue
            for a in addrs:
                if a.family == socket.AF_INET:
                    ip = a.address
                    if ip.startswith(("127.", "169.254.", "198.18.", "198.19.")):
                        continue
                    ips.append(ip)
    except Exception:
        pass
    # prefer private ranges first
    def rank(ip: str) -> int:
        if ip.startswith("192.168."): return 0
        if ip.startswith("10."): return 1
        if ip.startswith("172."): return 2
        return 3
    return sorted(dict.fromkeys(ips), key=rank)


def hostname() -> str:
    try:
        return socket.gethostname()
    except OSError:
        return ""


def disk_free(path: str) -> tuple[int, int] | None:
    try:
        import shutil
        u = shutil.disk_usage(path)
        return u.free, u.total
    except OSError:
        return None


def drive_of(path: str) -> str:
    return Path(path).drive.upper() or "?"
