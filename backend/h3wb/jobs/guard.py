"""Resource guard: decide whether a new job may start, and whether the running one must stop.

Games: configured process names, a full-screen Direct3D app, or another process using the GPU
3D engine heavily for 20 s. Memory: free commit charge and the VRAM other programs leave for ComfyUI
(less commit is needed when the next job reuses the loaded model). Schedule: an allowed time window
and/or a one-off start time. After a game is gone there is a cooldown; after a memory dip only a short settle.
"""
from __future__ import annotations

import datetime as dt
import time

import psutil

from ..core import win

GB = 1024 ** 3
MEM_SETTLE_S = 10.0     # after a memory shortage clears, wait this long (not the game cooldown)


class Guard:
    def __init__(self, ctx):
        self.ctx = ctx
        self._names_at = 0.0
        self._names: set[str] = set()
        self._gpu3d_since: float | None = None
        self._game_seen: float | None = None
        self._mem_seen: float | None = None
        self._last_reasons: list[str] = []
        self._last_codes: list[str] = []
        self._emergency_since: float | None = None
        self.game_detected: str | None = None

    def _cfg(self) -> dict:
        return self.ctx.settings.get("guard", default={}) or {}

    def _running_names(self) -> set[str]:
        if time.time() - self._names_at > 4:
            names = set()
            for p in psutil.process_iter(["name"]):
                n = p.info.get("name")
                if n:
                    names.add(n.lower())
            self._names = names
            self._names_at = time.time()
        return self._names

    def detect_game(self) -> str | None:
        cfg = self._cfg()
        names = self._running_names()
        for g in cfg.get("game_processes", []):
            if g.lower() in names:
                return g
        if cfg.get("detect_fullscreen", True) and win.fullscreen_state() == "d3d":
            return "全屏游戏"
        if cfg.get("detect_gpu_3d", True) and self.ctx.sampler:
            heavy = [x for x in self.ctx.sampler.gpu_3d_others() if x[2] >= float(cfg.get("gpu_3d_threshold", 40))]
            if heavy:
                if self._gpu3d_since is None:
                    self._gpu3d_since = time.time()
                if time.time() - self._gpu3d_since >= 20:
                    return heavy[0][1]
            else:
                self._gpu3d_since = None
        return None

    def _in_schedule(self, cfg: dict) -> tuple[bool, str | None]:
        sch = cfg.get("schedule") or {}
        start_at = cfg.get("start_at")
        now = dt.datetime.now()
        if start_at and time.time() * 1000 < start_at:
            t = dt.datetime.fromtimestamp(start_at / 1000)
            return False, f"定时 {t:%H:%M} 开始"
        if not sch.get("enabled"):
            return True, None
        try:
            s = dt.time.fromisoformat(sch.get("start", "00:00"))
            e = dt.time.fromisoformat(sch.get("end", "23:59"))
        except ValueError:
            return True, None
        cur = now.time()
        inside = (s <= cur < e) if s <= e else (cur >= s or cur < e)
        return inside, None if inside else f"只在 {sch.get('start')}–{sch.get('end')} 运行"

    def check_dispatch(self, warm: bool = False) -> dict:
        """warm: the next job uses the model ComfyUI already holds, so the memory ComfyUI occupies is
        reused instead of needed on top (a just-finished job leaves commit memory low for a moment)."""
        cfg = self._cfg()
        reasons: list[str] = []
        codes: list[str] = []
        ok_sched, why = self._in_schedule(cfg)
        if not ok_sched:
            reasons.append(why or "不在允许运行的时间段")
            codes.append("schedule")
        if cfg.get("enabled", True):
            game = self.detect_game()
            self.game_detected = game
            if game:
                reasons.append(f"检测到游戏：{game}")
                codes.append("game")
            s = self.ctx.sampler.latest if self.ctx.sampler else None
            if s:
                need_commit = float(cfg.get("min_commit_warm_gb", 2) if warm else cfg.get("min_commit_gb", 6))
                commit_free = s["commit_limit"] - s["commit_used"]
                if commit_free < need_commit * GB:
                    reasons.append(f"可用提交内存只有 {commit_free / GB:.1f} GB（需要 {need_commit:g} GB）")
                    codes.append("commit")
                g = s.get("gpu")
                if g:
                    split = s.get("vram_split") or {}
                    # VRAM ComfyUI already holds is VRAM it can use: only other programs count against it
                    other = split.get("other") if split else None
                    usable = g["vram_total"] - (other if other is not None else g["vram_used"])
                    if usable < float(cfg.get("min_vram_gb", 3)) * GB:
                        reasons.append(f"别的程序占着显存，ComfyUI 只能用 {usable / GB:.1f} GB")
                        codes.append("vram")
        now = time.time()
        resume_at = None
        # games: the full cooldown after the last sighting (launchers restart, players come back)
        if "game" in codes:
            self._game_seen = now
        elif self._game_seen is not None:
            cooldown = float(cfg.get("cooldown_s", 120))
            left = cooldown - (now - self._game_seen)
            if left > 0:
                reasons.append(f"游戏已关闭，冷却中（约 {int(left)} 秒后继续）")
                codes.append("cooldown")
                resume_at = int((self._game_seen + cooldown) * 1000)
            else:
                self._game_seen = None
        # memory: only a short settle, so a dip right after a job does not stall the queue for minutes
        if "commit" in codes or "vram" in codes:
            self._mem_seen = now
        elif self._mem_seen is not None:
            left = MEM_SETTLE_S - (now - self._mem_seen)
            if left > 0:
                reasons.append("内存刚恢复，稍等几秒")
                codes.append("settle")
                resume_at = max(resume_at or 0, int((self._mem_seen + MEM_SETTLE_S) * 1000))
            else:
                self._mem_seen = None
        self._last_reasons, self._last_codes = reasons, codes
        return {"blocked": bool(codes), "reasons": reasons, "codes": codes, "resume_at": resume_at}

    def check_running(self) -> str | None:
        """'emergency' when free commit memory stays critically low; 'game' if configured to cancel on games."""
        cfg = self._cfg()
        if not cfg.get("enabled", True):
            return None
        s = self.ctx.sampler.latest if self.ctx.sampler else None
        if s and cfg.get("emergency_enabled", True):
            free = s["commit_limit"] - s["commit_used"]
            if free < float(cfg.get("emergency_commit_gb", 1.0)) * GB:
                self._emergency_since = self._emergency_since or time.time()
                if time.time() - self._emergency_since >= float(cfg.get("emergency_seconds", 30)):
                    self._emergency_since = None
                    return "emergency"
            else:
                self._emergency_since = None
        if cfg.get("cancel_on_game") and self.detect_game():
            return "game"
        return None

    def last(self) -> dict:
        return {"blocked": bool(self._last_codes), "reasons": self._last_reasons, "codes": self._last_codes}
