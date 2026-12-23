"""Windows performance counters through PDH (ctypes).

Uses PdhAddEnglishCounterW so the English counter paths work on a Chinese-language Windows.
Gives per-process GPU memory (dedicated + shared, i.e. "VRAM spilling into RAM"), per-process
3D-engine utilisation (game detection) and per-drive read/write rates.
"""
from __future__ import annotations

import ctypes
import logging
import re
import sys
from collections import defaultdict
from ctypes import wintypes

log = logging.getLogger("h3wb.pdh")

PDH_FMT_DOUBLE = 0x00000200
PDH_FMT_LARGE = 0x00000400
PDH_FMT_NOCAP100 = 0x00008000
PDH_MORE_DATA = 0x800007D2
ERROR_SUCCESS = 0


class _U(ctypes.Union):
    _fields_ = [("longValue", ctypes.c_long), ("doubleValue", ctypes.c_double),
                ("largeValue", ctypes.c_longlong), ("AnsiStringValue", ctypes.c_char_p),
                ("WideStringValue", ctypes.c_wchar_p)]


class PDH_FMT_COUNTERVALUE(ctypes.Structure):
    _fields_ = [("CStatus", wintypes.DWORD), ("u", _U)]


class PDH_FMT_COUNTERVALUE_ITEM_W(ctypes.Structure):
    _fields_ = [("szName", ctypes.c_wchar_p), ("FmtValue", PDH_FMT_COUNTERVALUE)]


_PID_RE = re.compile(r"pid_(\d+)_luid_(0x[0-9A-Fa-f]+_0x[0-9A-Fa-f]+)")
_ENGTYPE_RE = re.compile(r"engtype_(\w+)$")


class Pdh:
    COUNTERS = {
        "gpu_ded": r"\GPU Process Memory(*)\Dedicated Usage",
        "gpu_shr": r"\GPU Process Memory(*)\Shared Usage",
        "gpu_eng": r"\GPU Engine(*)\Utilization Percentage",
        "adapter_ded": r"\GPU Adapter Memory(*)\Dedicated Usage",
        "disk_r": r"\LogicalDisk(*)\Disk Read Bytes/sec",
        "disk_w": r"\LogicalDisk(*)\Disk Write Bytes/sec",
    }

    def __init__(self) -> None:
        self.ok = False
        self.query = wintypes.HANDLE()
        self.handles: dict[str, wintypes.HANDLE] = {}
        if sys.platform != "win32":
            return
        try:
            self.pdh = ctypes.WinDLL("pdh")
            if self.pdh.PdhOpenQueryW(None, 0, ctypes.byref(self.query)) != ERROR_SUCCESS:
                return
            for key, path in self.COUNTERS.items():
                h = wintypes.HANDLE()
                rc = self.pdh.PdhAddEnglishCounterW(self.query, ctypes.c_wchar_p(path), 0, ctypes.byref(h))
                if rc == ERROR_SUCCESS:
                    self.handles[key] = h
                else:
                    log.info("PDH counter not available: %s (0x%08x)", path, rc & 0xFFFFFFFF)
            self.pdh.PdhCollectQueryData(self.query)   # prime rate counters
            self.ok = bool(self.handles)
        except OSError as e:
            log.warning("PDH unavailable: %s", e)

    def _array(self, key: str, fmt: int) -> list[tuple[str, float]]:
        h = self.handles.get(key)
        if h is None:
            return []
        size = wintypes.DWORD(0)
        count = wintypes.DWORD(0)
        rc = self.pdh.PdhGetFormattedCounterArrayW(h, fmt, ctypes.byref(size), ctypes.byref(count), None)
        if (rc & 0xFFFFFFFF) != PDH_MORE_DATA or size.value == 0:
            return []
        buf = (ctypes.c_byte * size.value)()
        rc = self.pdh.PdhGetFormattedCounterArrayW(h, fmt, ctypes.byref(size), ctypes.byref(count), buf)
        if rc != ERROR_SUCCESS:
            return []
        items = ctypes.cast(buf, ctypes.POINTER(PDH_FMT_COUNTERVALUE_ITEM_W))
        out = []
        for i in range(count.value):
            it = items[i]
            if it.FmtValue.CStatus not in (0, 1):   # PDH_CSTATUS_VALID_DATA / NEW_DATA
                continue
            v = it.FmtValue.u.doubleValue if fmt & PDH_FMT_DOUBLE else float(it.FmtValue.u.largeValue)
            out.append((it.szName or "", v))
        return out

    def collect(self) -> bool:
        if not self.ok:
            return False
        return self.pdh.PdhCollectQueryData(self.query) == ERROR_SUCCESS

    def gpu_memory(self) -> dict:
        """{'by_pid': {pid: (dedicated, shared)}, 'adapter': luid_of_discrete_gpu, 'adapter_dedicated': bytes}."""
        ded = defaultdict(float)
        shr = defaultdict(float)
        adapters: dict[str, float] = {}
        for name, v in self._array("adapter_ded", PDH_FMT_LARGE):
            m = re.search(r"luid_(0x[0-9A-Fa-f]+_0x[0-9A-Fa-f]+)", name)
            if m:
                adapters[m.group(1)] = adapters.get(m.group(1), 0) + v
        main = max(adapters, key=adapters.get) if adapters else None
        for name, v in self._array("gpu_ded", PDH_FMT_LARGE):
            m = _PID_RE.search(name)
            if m and (main is None or m.group(2) == main):
                ded[int(m.group(1))] += v
        for name, v in self._array("gpu_shr", PDH_FMT_LARGE):
            m = _PID_RE.search(name)
            if m and (main is None or m.group(2) == main):
                shr[int(m.group(1))] += v
        by_pid = {pid: (ded.get(pid, 0.0), shr.get(pid, 0.0)) for pid in set(ded) | set(shr)}
        return {"by_pid": by_pid, "adapter": main, "adapter_dedicated": adapters.get(main, 0.0) if main else 0.0}

    def gpu_3d_by_pid(self) -> dict[int, float]:
        util = defaultdict(float)
        for name, v in self._array("gpu_eng", PDH_FMT_DOUBLE | PDH_FMT_NOCAP100):
            m = _PID_RE.search(name)
            e = _ENGTYPE_RE.search(name)
            if m and e and e.group(1).lower() in ("3d", "compute_0", "compute_1", "cuda"):
                util[int(m.group(1))] += v
        return dict(util)

    def disks(self) -> dict[str, dict[str, float]]:
        out: dict[str, dict[str, float]] = {}
        for name, v in self._array("disk_r", PDH_FMT_DOUBLE):
            if re.fullmatch(r"[A-Za-z]:", name):
                out.setdefault(name.upper(), {"r": 0.0, "w": 0.0})["r"] = v
        for name, v in self._array("disk_w", PDH_FMT_DOUBLE):
            if re.fullmatch(r"[A-Za-z]:", name):
                out.setdefault(name.upper(), {"r": 0.0, "w": 0.0})["w"] = v
        return out

    def close(self) -> None:
        if self.ok:
            try:
                self.pdh.PdhCloseQuery(self.query)
            except OSError:
                pass
            self.ok = False
