"""Turn ComfyUI execution events into honest progress for one job.

Phases: queued -> submitted (in ComfyUI, waiting) -> prep (text + reference encode) -> load (sampler
node started, until step 1 finishes: model load + step 1) -> sample (steps 2..N) -> decode -> save.
Only sampling has real per-step events; the other phases use calibrated priors and say so.
"""
from __future__ import annotations

import time

PHASES = [
    ("submitted", "排队中"),
    ("prep", "准备（编码提示词和参考图）"),
    ("load", "加载模型 + 第 1 步"),
    ("sample", "采样"),
    ("decode", "解码视频"),
    ("save", "保存"),
]
PHASE_LABEL = dict(PHASES)
ORDER = [p for p, _ in PHASES]


class Tracker:
    def __init__(self, job_id: str, derived: dict, phase_map: dict, sampler_node: str, estimate: dict,
                 cold_unet: bool = False):
        self.job_id = job_id
        self.derived = derived
        self.phase_map = phase_map
        self.sampler = sampler_node
        self.est = estimate
        self.cold_unet = cold_unet
        self.steps = int(derived.get("steps") or 20)
        self.phase = "submitted"
        self.started_at: float | None = None      # execution_start (wall seconds)
        self.submitted_at = time.time()
        self.phase_t: dict[str, float] = {}
        self.phase_dur: dict[str, float] = {}
        self.step_t: list[float] = []             # wall time each step finished
        self.sampler_t: float | None = None
        self.cached: list[str] = []
        self.done = False
        self.preview_rev = 0
        self.warnings: list[dict] = []
        self._last_pct = 0.0

    # ---- events -----------------------------------------------------------------------------------
    def _enter(self, phase: str, t: float) -> None:
        if phase == self.phase:
            return
        if ORDER.index(phase) < ORDER.index(self.phase) and self.phase != "submitted":
            return            # never go back
        prev = self.phase
        if prev in self.phase_t:
            self.phase_dur[prev] = max(0.0, t - self.phase_t[prev])
        self.phase = phase
        self.phase_t[phase] = t

    def on_start(self, t: float) -> None:
        self.started_at = t
        self._enter("prep", t)

    def on_cached(self, nodes: list[str]) -> None:
        self.cached = list(nodes or [])

    def on_executing(self, node: str | None, t: float) -> None:
        if node is None:
            return
        ph = self.phase_map.get(node)
        if node == self.sampler:
            self.sampler_t = t
            self._enter("load", t)
        elif ph == "decode" and self.phase in ("sample", "load"):
            self._enter("decode", t)
        elif ph == "save" and self.phase in ("decode", "sample"):
            self._enter("save", t)
        elif ph in ("prep", "load") and self.phase == "submitted":
            self._enter("prep", t)

    def on_progress(self, value: int, mx: int, node: str | None, t: float) -> None:
        if node and node != self.sampler:
            return
        if mx and mx != self.steps:
            self.steps = int(mx)
        k = int(value)
        while len(self.step_t) < k:
            self.step_t.append(t)
        if k >= 1 and self.phase == "load":
            self._enter("sample", t)
        if self.started_at is None:
            self.started_at = t

    def on_finish(self, t: float) -> None:
        if self.phase in self.phase_t:
            self.phase_dur[self.phase] = max(0.0, t - self.phase_t[self.phase])
        self.done = True

    # ---- derived numbers ------------------------------------------------------------------------------
    def step_durations(self) -> list[float]:
        out = []
        prev = self.sampler_t
        for t in self.step_t:
            if prev is not None:
                out.append(max(0.0, t - prev))
            prev = t
        return out

    def step_estimate(self) -> tuple[float, float | None]:
        prior = float(self.est.get("step_s") or 27.0)
        d = self.step_durations()
        if not d:
            return prior, None
        last = d[-1]
        body = d[1:] if len(d) > 1 else []
        if len(d) == 1 and d[0] < 1.5 * prior:
            body = d[:1]
        if not body:
            return prior, last
        med = sorted(body)[len(body) // 2]
        m = body[0]
        for x in body[1:]:
            if x > 3 * med:
                continue
            m = 0.35 * x + 0.65 * m
        n = len(body)
        est = (1.5 * prior + n * m) / (1.5 + n)
        if len(body) >= 2 and body[-1] > 1.6 * m and body[-2] > 1.6 * m:
            est = (body[-1] + body[-2]) / 2
        return est, last

    def load_seconds(self) -> float | None:
        d = self.step_durations()
        if not d:
            return None
        s, _ = self.step_estimate()
        return max(0.0, d[0] - s)

    def remaining(self, now: float) -> float:
        parts = self.est.get("parts", {})
        s, _ = self.step_estimate()
        n = self.steps
        decode = float(parts.get("decode") or 60)
        save = float(parts.get("save") or 3)
        prep = float(parts.get("prep") or 12)
        load = float(parts.get("load") or 0)
        ph = self.phase
        t_in = now - self.phase_t.get(ph, now)
        if ph == "submitted":
            return float(self.est.get("p50") or (prep + load + n * s + decode + save))
        if ph == "prep":
            return max(0.1 * prep, prep - t_in) + load + n * s + decode + save
        if ph == "load":
            return max(0.2 * s, load + s - t_in) + (n - 1) * s + decode + save
        if ph == "sample":
            k = len(self.step_t)
            since = now - (self.step_t[-1] if self.step_t else now)
            return max(0.1 * s, s - since) + max(0, n - k - 1) * s + decode + save
        if ph == "decode":
            return max(0.1 * decode, decode - t_in) + save
        if ph == "save":
            return max(0.5, save - t_in)
        return 0.0

    def stall(self, now: float) -> dict | None:
        s, _ = self.step_estimate()
        if self.phase == "sample" and self.step_t:
            idle = now - self.step_t[-1]
            if idle > max(6 * s, 900):
                return {"level": "bad", "code": "stall", "text": f"已经 {int(idle // 60)} 分钟没有新的一步，可能卡住了（显存换页或内存不足）"}
            if idle > max(3 * s, s + 90):
                return {"level": "warn", "code": "slow_step", "text": f"这一步比平时慢很多（已 {int(idle)} 秒）"}
        if self.phase == "load":
            t_in = now - self.phase_t.get("load", now)
            budget = max(2 * (float(self.est.get('parts', {}).get('load') or 0) + s), 360)
            if t_in > budget:
                return {"level": "warn", "code": "stall_step0", "text": f"第 1 步还没完成（已 {int(t_in // 60)} 分钟）"}
        return None

    def snapshot(self, now: float | None = None, state: str = "running") -> dict:
        now = now or time.time()
        rem = self.remaining(now)
        base = self.started_at or self.submitted_at
        elapsed = max(0.0, now - (self.started_at or now)) if self.started_at else 0.0
        if self.phase == "submitted":
            pct = 0.0
        else:
            pct = elapsed / (elapsed + rem) if (elapsed + rem) > 0 else 0.0
        pct = max(self._last_pct, min(0.995, pct)) if not self.done else 1.0
        self._last_pct = pct
        s, last = self.step_estimate()
        unc = 0.25 if self.phase in ("submitted", "prep", "load") else max(0.04, 0.18 * (1 - len(self.step_t) / max(1, self.steps)))
        k = len(self.step_t)
        label = PHASE_LABEL.get(self.phase, self.phase)
        if self.phase == "sample":
            label = f"采样 {k}/{self.steps}"
        elif self.phase == "load" and self.cold_unet:
            label = "加载模型（冷启动）+ 第 1 步"
        phases = []
        for key, lab in PHASES[1:]:
            st = "done" if key in self.phase_dur else ("active" if key == self.phase else "pending")
            if key == "prep" and self.cached and self.phase_dur.get("prep", 1) < 1.5:
                st = "skipped" if st == "done" else st
            phases.append({"key": key, "label": lab, "state": st,
                           "seconds": round(self.phase_dur.get(key) if key in self.phase_dur else (now - self.phase_t[key] if key in self.phase_t else 0), 1) or None})
        warn = self.stall(now)
        warnings = list(self.warnings) + ([warn] if warn else [])
        return {
            "id": self.job_id, "state": state, "phase": self.phase, "phase_text": label,
            "step": k, "steps": self.steps, "pct": round(pct, 4),
            "eta_s": round(rem, 1), "eta_lo": round(rem * (1 - unc), 1), "eta_hi": round(rem * (1 + unc), 1),
            "finish_at": int((now + rem) * 1000), "elapsed_s": round(elapsed, 1),
            "since_submit_s": round(now - base, 1),
            "step_s_est": round(s, 2), "step_s_last": round(last, 2) if last is not None else None,
            "step_times": [round(x, 2) for x in self.step_durations()][-80:],
            "warnings": warnings, "preview_rev": self.preview_rev, "phases": phases,
        }

    def summary(self) -> dict:
        d = self.step_durations()
        body = d[1:] if len(d) > 1 else d
        med = sorted(body)[len(body) // 2] if body else None
        return {"phases": {k: round(v, 2) for k, v in self.phase_dur.items()}, "step_median": med,
                "step_times": [round(x, 2) for x in d], "load_s": self.load_seconds(),
                "sampling_s": round(self.step_t[-1] - self.sampler_t, 2) if (self.step_t and self.sampler_t) else None}
