"""Physical memory and commit charge (the limit that actually kills big jobs on this PC)."""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def memory() -> dict:
    """ram_total/ram_avail and commit_limit/commit_avail in bytes."""
    if sys.platform != "win32":
        import psutil
        vm = psutil.virtual_memory()
        sw = psutil.swap_memory()
        return {"ram_total": vm.total, "ram_avail": vm.available,
                "commit_limit": vm.total + sw.total, "commit_avail": vm.available + sw.free}
    st = MEMORYSTATUSEX()
    st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
    return {
        "ram_total": st.ullTotalPhys,
        "ram_avail": st.ullAvailPhys,
        "commit_limit": st.ullTotalPageFile,     # = RAM + page files (the commit limit)
        "commit_avail": st.ullAvailPageFile,
    }
