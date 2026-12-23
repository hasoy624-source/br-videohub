"""1 Hz system sampler on its own thread (fixed monotonic schedule).

Publishes ``sys.sample`` to the hub, keeps one hour in memory, accumulates per-job resource
summaries, evaluates alert rules with hysteresis, and holds off system sleep while jobs run.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field

import psutil

from ..core import win
from .nvml import Nvml
from .pdh import Pdh
from .winmem import memory

log = logging.getLogger("h3wb.sampler")
GB = 1024 ** 3
HISTORY = 3600


@dataclass
class JobAcc:
    job_id: str
    started: float
    energy_start_mj: int | None = None
    energy_last_mj: int | None = None
    power_integral_j: float = 0.0
    last_ts: float = 0.0
    peak_vram: int = 0
    peak_comfy_ded: int = 0
    peak_comfy_shared: int = 0
    min_commit_avail: int | None = None
    min_ram_avail: int | None = None
    gpu_util_sum: float = 0.0
    gpu_util_max: float = 0.0
    n: int = 0
    max_temp: float = 0.0
    cpu_sum: float = 0.0
    series: list = field(default_factory=list)

    def add(self, s: dict) -> None:
        g = s.get("gpu") or {}
        split = s.get("vram_split") or {}
        self.n += 1
        if g:
            self.peak_vram = max(self.peak_vram, int(g.get("vram_used") or 0))
            u = float(g.get("util") or 0)
            self.gpu_util_sum += u
            self.gpu_util_max = max(self.gpu_util_max, u)
            self.max_temp = max(self.max_temp, float(g.get("temp") or 0))
            e = g.get("energy_mj")
            if e is not None:
                if self.energy_start_mj is None:
                    self.energy_start_mj = e
                self.energy_last_mj = e
            p = g.get("power")
            now = s["ts"] / 1000
            if p is not None and self.last_ts:
                self.power_integral_j += float(p) * max(0.0, now - self.last_ts)
            self.last_ts = now
        if split:
            self.peak_comfy_ded = max(self.peak_comfy_ded, int(split.get("comfy") or 0))
            self.peak_comfy_shared = max(self.peak_comfy_shared, int(split.get("comfy_shared") or 0))
        ca = s["commit_limit"] - s["commit_used"]
        ra = s["ram_total"] - s["ram_used"]
        self.min_commit_avail = ca if self.min_commit_avail is None else min(self.min_commit_avail, ca)
        self.min_ram_avail = ra if self.min_ram_avail is None else min(self.min_ram_avail, ra)
        self.cpu_sum += s.get("cpu", 0)
        if self.n % 2 == 1:   # 2 s series
            self.series.append([s["ts"], round(s.get("cpu", 0), 1),
                                round((g.get("util") or 0), 1) if g else None,
                                int(g.get("vram_used") or 0) if g else None,
                                int(split.get("comfy_shared") or 0) if split else None,
                                int(ca), round(g.get("temp") or 0, 1) if g else None,
                                round(g.get("power") or 0, 1) if g else None])

    def summary(self) -> dict:
        energy_wh = None
        if self.energy_start_mj is not None and self.energy_last_mj is not None and self.energy_last_mj > self.energy_start_mj:
            energy_wh = (self.energy_last_mj - self.energy_start_mj) / 3.6e6
        elif self.power_integral_j:
            energy_wh = self.power_integral_j / 3600
        return {
            "samples": self.n,
            "peak_vram": self.peak_vram,
            "peak_comfy_vram": self.peak_comfy_ded,
            "peak_comfy_shared": self.peak_comfy_shared,
            "min_commit_avail": self.min_commit_avail,
            "min_ram_avail": self.min_ram_avail,
            "gpu_util_avg": round(self.gpu_util_sum / self.n, 1) if self.n else None,
            "gpu_util_max": round(self.gpu_util_max, 1),
            "cpu_avg": round(self.cpu_sum / self.n, 1) if self.n else None,
            "max_temp": round(self.max_temp, 1),
            "energy_wh": round(energy_wh, 2) if energy_wh is not None else None,
        }


class Rule:
    def __init__(self, code: str, level: str, title: str, hold_s: float = 0, clear_s: float = 10):
        self.code, self.level, self.title = code, level, title
        self.hold_s, self.clear_s = hold_s, clear_s
        self.since: float | None = None
        self.clear_since: float | None = None
        self.active = False

    def step(self, cond: bool, now: float) -> str | None:
        if cond:
            self.clear_since = None
            if self.since is None:
                self.since = now
            if not self.active and now - self.since >= self.hold_s:
                self.active = True
                return "raise"
        else:
            self.since = None
            if self.active:
                if self.clear_since is None:
                    self.clear_since = now
                if now - self.clear_since >= self.clear_s:
                    self.active = False
                    self.clear_since = None
                    return "clear"
        return None


class Sampler(threading.Thread):
    def __init__(self, hub, settings, comfy_pid_fn, on_alert=None, data_drive: str = "C:"):
        super().__init__(name="h3wb-sampler", daemon=True)
        self.hub = hub
        self.settings = settings
        self.comfy_pid_fn = comfy_pid_fn
        self.on_alert = on_alert
        self.data_drive = data_drive
        self.history: deque = deque(maxlen=HISTORY)
        self.latest: dict | None = None
        self.jobs: dict[str, JobAcc] = {}
        self._lock = threading.Lock()
        self._halt = threading.Event()
        self.nvml = Nvml()
        self.pdh = Pdh()
        self.ncpu = psutil.cpu_count() or 1
        self._proc_cache: dict[int, psutil.Process] = {}
        self._gpu_mem: dict = {"by_pid": {}, "adapter_dedicated": 0}
        self._gpu3d: dict[int, float] = {}
        self._disk_free: dict[str, tuple[int, int]] = {}
        self._disk_free_at: dict[str, float] = {}
        self._awake = False
        self.rules = {
            "commit_low": Rule("commit_low", "warn", "可用提交内存不足 2 GB", hold_s=5),
            "commit_critical": Rule("commit_critical", "bad", "可用提交内存不足 1 GB（可能卡死）", hold_s=10),
            "vram_full": Rule("vram_full", "warn", "显存几乎占满，可能开始换页变慢", hold_s=15),
            "comfy_shared": Rule("comfy_shared", "warn", "ComfyUI 在用共享显存（内存充当显存），会明显变慢", hold_s=20),
            "gpu_hot": Rule("gpu_hot", "warn", "显卡温度超过 83 °C", hold_s=20),
            "disk_low": Rule("disk_low", "warn", f"{data_drive} 剩余空间不足 20 GB", hold_s=0, clear_s=60),
        }
        psutil.cpu_percent(percpu=True)     # prime

    # ---- public --------------------------------------------------------------------------------
    def stop(self) -> None:
        self._halt.set()

    def snapshot(self, seconds: int = 300) -> list[dict]:
        with self._lock:
            return list(self.history)[-seconds:]

    def history_since(self, minutes: int) -> list[dict]:
        with self._lock:
            return list(self.history)[-minutes * 60:]

    def begin_job(self, job_id: str) -> None:
        with self._lock:
            self.jobs[job_id] = JobAcc(job_id, time.time())

    def end_job(self, job_id: str) -> tuple[dict | None, list | None]:
        with self._lock:
            acc = self.jobs.pop(job_id, None)
        if not acc:
            return None, None
        return acc.summary(), acc.series

    def job_live(self, job_id: str) -> dict | None:
        with self._lock:
            acc = self.jobs.get(job_id)
            return acc.summary() if acc else None

    def gpu_3d_others(self) -> list[tuple[int, str, float]]:
        """Processes (other than ComfyUI and system ones) using the 3D engine heavily."""
        comfy = self._comfy_pids()
        skip = {"dwm.exe", "explorer.exe", "msedgewebview2.exe", "claude.exe", "nvidia overlay.exe",
                "nvcontainer.exe", "wallpaper64.exe", "wallpaper32.exe"}
        out = []
        for pid, v in self._gpu3d.items():
            if pid in comfy or v < 5:
                continue
            name = self._proc_name(pid)
            if name.lower() in skip:
                continue
            out.append((pid, name, v))
        return sorted(out, key=lambda x: -x[2])

    def gpu_processes(self) -> list[dict]:
        """For the 'who uses my VRAM' list. Windows counters can over-count shared allocations."""
        by = dict(self._gpu_mem.get("by_pid", {}))
        cap = int((self.latest or {}).get("gpu", {}).get("vram_total") or 0) if self.latest and self.latest.get("gpu") else 0
        comfy = self._comfy_pids()
        rows = []
        for pid, (ded, shr) in by.items():
            if ded < 64 * 1024 ** 2 and shr < 64 * 1024 ** 2:
                continue
            name = self._proc_name(pid)
            rows.append({"pid": pid, "name": name, "dedicated": int(min(ded, cap) if cap else ded),
                         "shared": int(shr), "comfy": pid in comfy,
                         "inflated": bool(cap and ded > cap),
                         "gpu3d": round(self._gpu3d.get(pid, 0.0), 1)})
        return sorted(rows, key=lambda r: -r["dedicated"])

    def disk_free(self, drive: str) -> tuple[int, int] | None:
        return self._disk_free.get(drive.upper())

    # ---- loop ------------------------------------------------------------------------------------
    def run(self) -> None:
        nxt = time.monotonic()
        tick = 0
        while not self._halt.is_set():
            try:
                s = self._sample(tick)
                with self._lock:
                    self.history.append(s)
                    self.latest = s
                    for acc in self.jobs.values():
                        acc.add(s)
                    busy = bool(self.jobs)
                self._keep_awake(busy)
                self._rules(s)
                self.hub.publish("sys", "sys.sample", s, key="sys.sample")
            except Exception:
                log.exception("sample failed")
            tick += 1
            nxt += 1.0
            delay = nxt - time.monotonic()
            if delay < -5:      # we fell far behind (sleep/hibernate): resync
                nxt = time.monotonic()
                delay = 0
            self._halt.wait(max(0.0, delay))
        self._keep_awake(False)
        self.pdh.close()

    def _keep_awake(self, on: bool) -> None:
        if on != self._awake:
            win.keep_awake(on)
            self._awake = on

    def _proc_name(self, pid: int) -> str:
        p = self._proc_cache.get(pid)
        try:
            if p is None:
                p = psutil.Process(pid)
                self._proc_cache[pid] = p
            return p.name()
        except (psutil.Error, OSError):
            self._proc_cache.pop(pid, None)
            return f"pid {pid}"

    def _comfy_pids(self) -> set[int]:
        pid = self.comfy_pid_fn() if self.comfy_pid_fn else None
        if not pid:
            return set()
        out = {pid}
        try:
            out.update(c.pid for c in psutil.Process(pid).children(recursive=True))
        except (psutil.Error, OSError):
            pass
        return out

    def _sample(self, tick: int) -> dict:
        now_ms = int(time.time() * 1000)
        cores = psutil.cpu_percent(percpu=True)
        cpu = sum(cores) / len(cores) if cores else 0.0
        try:
            freq = psutil.cpu_freq()
            cpu_freq = round(freq.current) if freq else None
        except Exception:
            cpu_freq = None
        m = memory()
        s: dict = {
            "ts": now_ms,
            "cpu": round(cpu, 1),
            "cores": [round(c) for c in cores],
            "cpu_freq": cpu_freq,
            "ram_used": m["ram_total"] - m["ram_avail"],
            "ram_total": m["ram_total"],
            "commit_used": m["commit_limit"] - m["commit_avail"],
            "commit_limit": m["commit_limit"],
        }
        g = self.nvml.sample()
        s["gpu"] = g
        if self.pdh.ok and self.pdh.collect():
            s["disks"] = {k: {"r": round(v["r"]), "w": round(v["w"])} for k, v in self.pdh.disks().items()}
            if tick % 2 == 0:
                self._gpu_mem = self.pdh.gpu_memory()
                self._gpu3d = self.pdh.gpu_3d_by_pid()
        comfy_pids = self._comfy_pids()
        if g:
            used, total = int(g["vram_used"]), int(g["vram_total"])
            ded = shr = 0.0
            for pid in comfy_pids:
                d, sh = self._gpu_mem.get("by_pid", {}).get(pid, (0.0, 0.0))
                ded += d
                shr += sh
            comfy = int(min(ded, used))
            s["vram_split"] = {"comfy": comfy, "other": max(0, used - comfy), "free": max(0, total - used),
                               "comfy_shared": int(shr), "total": total}
        if comfy_pids:
            main = min(comfy_pids)
            pid = self.comfy_pid_fn()
            try:
                p = self._proc_cache.get(pid) or psutil.Process(pid)
                self._proc_cache[pid] = p
                with p.oneshot():
                    mi = p.memory_info()
                    s["comfy_proc"] = {"pid": pid, "cpu": round(p.cpu_percent(None) / self.ncpu, 1),
                                       "private": int(getattr(mi, "private", mi.vms)), "rss": int(mi.rss)}
            except (psutil.Error, OSError):
                s["comfy_proc"] = None
            _ = main
        # free space: data drive every 30 s, others every 5 min (some disks may be asleep)
        for drv, every in ((self.data_drive, 30), ("C:", 300), ("F:", 300), ("E:", 300)):
            last = self._disk_free_at.get(drv, 0)
            if time.time() - last >= every:
                self._disk_free_at[drv] = time.time()
                df = win.disk_free(drv + "\\")
                if df:
                    self._disk_free[drv] = df
        return s

    def _rules(self, s: dict) -> None:
        now = time.time()
        ca = s["commit_limit"] - s["commit_used"]
        g = s.get("gpu") or {}
        split = s.get("vram_split") or {}
        busy = bool(self.jobs)
        free_data = self._disk_free.get(self.data_drive)
        checks = {
            "commit_low": ca < 2 * GB,
            "commit_critical": ca < 1 * GB,
            "vram_full": bool(g) and busy and g.get("vram_used", 0) / max(1, g.get("vram_total", 1)) > 0.97,
            "comfy_shared": busy and (split.get("comfy_shared") or 0) > 1 * GB,
            "gpu_hot": bool(g) and (g.get("temp") or 0) > 83,
            "disk_low": bool(free_data) and free_data[0] < 20 * GB,
        }
        for code, cond in checks.items():
            r = self.rules[code]
            ev = r.step(cond, now)
            if ev and self.on_alert:
                try:
                    self.on_alert(code, r.level, r.title, ev, s)
                except Exception:
                    log.exception("alert callback failed")
