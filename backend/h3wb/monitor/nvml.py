"""NVIDIA GPU readings through NVML (nvml.dll ships with the driver). Fails soft."""
from __future__ import annotations

import logging
import threading

log = logging.getLogger("h3wb.nvml")

_THROTTLE = {
    0x0000000000000001: "空闲降频",
    0x0000000000000002: "应用时钟限制",
    0x0000000000000004: "功耗墙",
    0x0000000000000008: "硬件降频",
    0x0000000000000020: "温度墙(软件)",
    0x0000000000000040: "温度墙(硬件)",
    0x0000000000000080: "电源制动",
}


class Nvml:
    def __init__(self) -> None:
        self.ok = False
        self.handle = None
        self.name = None
        self.error = None
        self._lock = threading.Lock()
        try:
            import pynvml as n
            self.n = n
            n.nvmlInit()
            self.handle = n.nvmlDeviceGetHandleByIndex(0)
            name = n.nvmlDeviceGetName(self.handle)
            self.name = name.decode() if isinstance(name, bytes) else name
            self.ok = True
        except Exception as e:   # no driver, no GPU, DLL missing
            self.error = str(e)
            log.warning("NVML unavailable: %s", e)

    def sample(self) -> dict | None:
        if not self.ok:
            return None
        n, h = self.n, self.handle
        out: dict = {"name": self.name}
        with self._lock:
            try:
                u = n.nvmlDeviceGetUtilizationRates(h)
                out["util"] = float(u.gpu)
                out["mem_util"] = float(u.memory)
                m = n.nvmlDeviceGetMemoryInfo(h)
                out["vram_used"] = int(m.used)
                out["vram_total"] = int(m.total)
                out["temp"] = float(n.nvmlDeviceGetTemperature(h, n.NVML_TEMPERATURE_GPU))
            except Exception as e:
                log.debug("nvml core read failed: %s", e)
                return None
            for key, fn in (
                ("power", lambda: n.nvmlDeviceGetPowerUsage(h) / 1000.0),
                ("power_limit", lambda: n.nvmlDeviceGetEnforcedPowerLimit(h) / 1000.0),
                ("fan", lambda: float(n.nvmlDeviceGetFanSpeed(h))),
                ("clock_sm", lambda: int(n.nvmlDeviceGetClockInfo(h, n.NVML_CLOCK_SM))),
                ("clock_mem", lambda: int(n.nvmlDeviceGetClockInfo(h, n.NVML_CLOCK_MEM))),
                ("energy_mj", lambda: int(n.nvmlDeviceGetTotalEnergyConsumption(h))),
            ):
                try:
                    out[key] = fn()
                except Exception:
                    out[key] = None
            try:
                mask = n.nvmlDeviceGetCurrentClocksEventReasons(h)
            except Exception:
                try:
                    mask = n.nvmlDeviceGetCurrentClocksThrottleReasons(h)
                except Exception:
                    mask = 0
            out["throttle"] = [v for k, v in _THROTTLE.items() if mask & k and k != 0x1]
        return out
