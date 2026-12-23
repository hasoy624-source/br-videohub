"""Time estimates for H3 jobs.

Per-step time  s = kappa * a_f * (T / T0) ** p_f
  T     = tokens (video latent tokens + reference-image tokens, see graphs.canvas.tokens)
  T0    = 124_740 (10 s at 864x480 with 5 references, the A/B job)
  f     = family: unet x attention (x turbo)
  a, p  = fitted on this PC's history (log space, weighted, pulled toward the seed values)
  kappa = machine-state factor: recent observed / predicted (VRAM pressure from other apps etc.)
Overheads: prep (text + reference encode), cold load (other UNet or ComfyUI just started),
decode (linear in frames x pixels), save.
"""
from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass

from ..db import now_ms

log = logging.getLogger("h3wb.eta")

T0 = 124_740.0
SEED = {
    # family: (seconds per step at T0, exponent)
    "ref2va/dense": (45.9, 1.6),
    "ref2va/int8": (27.0, 1.3),
    "ref2va/int8_sparse": (22.8, 1.3),
    "fl2va/dense": (42.0, 1.6),
    "fl2va/int8": (24.7, 1.3),
    "fl2va/int8_sparse": (21.0, 1.3),
}
DECODE_AT_REF = 57.4          # seconds for 243 x 864 x 480
DECODE_REF_PIX = 243 * 864 * 480
DECODE_FIXED = 6.0            # VAE start-up: a 56-frame clip measured 18.9 s, far above the linear 13 s
SAVE_S = 3.0
PREP_S = 12.0
PREP_PER_REF = 0.6
COLD_UNET_S = 120.0
COLD_TE_S = 25.0
SIGMA_LOG = 0.10


def base_family(family: str) -> str:
    return family.replace("/turbo", "")


@dataclass
class Fit:
    a: float
    p: float
    n: int


class Eta:
    """One per machine. "local" learns from this PC's history; a cloud machine learns from its own runs and,
    until it has some, starts from this PC's fit divided by its speed factor (``base`` / ``speed``)."""

    def __init__(self, db, backend: str = "local", speed: float = 1.0, base: "Eta | None" = None,
                 label: str | None = None):
        self.db = db
        self.backend = backend
        self.speed = max(0.2, float(speed or 1.0))
        self.base = base
        self.label = label or ("这台电脑" if backend == "local" else backend)
        self.fits: dict[str, Fit] = {}
        self.kappa = 1.0
        s = self.speed
        self.overheads = {"prep": PREP_S / s, "cold_unet": (COLD_UNET_S / s) if backend == "local" else 30.0,
                          "decode_0": DECODE_FIXED / s, "decode_k": (DECODE_AT_REF - DECODE_FIXED) / DECODE_REF_PIX / s,
                          "save": SAVE_S}
        if base is not None:
            for k in ("prep", "decode_0", "decode_k"):
                self.overheads[k] = base.overheads[k] / s
        self.refit()

    def _seed(self) -> dict[str, tuple[float, float]]:
        if self.base is None:
            return SEED
        out = {}
        for fam, (a0, p0) in SEED.items():
            f = self.base.fits.get(fam)
            out[fam] = ((f.a if f else a0) / self.speed, f.p if f else p0)
        return out

    # ---- fitting ------------------------------------------------------------------------------------
    def refit(self) -> None:
        rows = self.db.q("SELECT * FROM eta_samples WHERE step_median IS NOT NULL AND backend=? ORDER BY created_at DESC LIMIT 400",
                         (self.backend,))
        now = time.time() * 1000
        fits: dict[str, Fit] = {}
        by_fam: dict[str, list] = {}
        for r in rows:
            by_fam.setdefault(base_family(r["family"]), []).append(r)
        for fam, (a0, p0) in self._seed().items():
            data = by_fam.get(fam, [])
            fits[fam] = self._fit(data, a0, p0, now)
        for fam, data in by_fam.items():
            if fam not in fits:
                fits[fam] = self._fit(data, 30.0, 1.4, now)
        self.fits = fits
        # kappa: recent jobs observed vs. fitted prediction (fast-moving machine state)
        recent = [r for r in rows if r["source"] == "job"][:6]
        if recent:
            num = den = 0.0
            for i, r in enumerate(recent):
                f = self.fits.get(base_family(r["family"]))
                if not f or not r["tokens"]:
                    continue
                pred = f.a * (r["tokens"] / T0) ** f.p
                w = 0.5 ** (i / 6)
                num += w * math.log(max(1e-3, r["step_median"]) / max(1e-3, pred))
                den += w
            # shrink toward 1: one short test job must not shift every estimate by 20%
            self.kappa = min(2.5, max(0.6, math.exp(num / (den + 2.0)))) if den else 1.0
        self._fit_decode([r for r in rows if r["decode_s"] and r["frames"] and r["width"] and r["height"]][:20])
        preps = sorted(r["prep_s"] for r in rows[:30] if r["prep_s"] and r["prep_s"] > 2)
        if preps:
            self.overheads["prep"] = preps[len(preps) // 2]
        # the "load" phase runs until the first step is done, so it contains one ordinary step: only the rest is loading
        colds = sorted([max(0.0, r["load_s"] - (r["step_median"] or 0.0))
                        for r in rows if r["cold"] and r["load_s"]][:10])     # rows are newest first
        if colds:
            self.overheads["cold_unet"] = colds[len(colds) // 2]

    def _fit_decode(self, dec: list) -> None:
        """decode_s = d0 + k * frames*width*height. Two-parameter least squares once the clip sizes differ
        enough; otherwise keep d0 and take the median k."""
        if not dec:
            return
        xs = [r["frames"] * r["width"] * r["height"] for r in dec]
        ys = [r["decode_s"] for r in dec]
        if len(dec) >= 3 and max(xs) / max(1, min(xs)) > 1.5:
            n = len(xs)
            mx, my = sum(xs) / n, sum(ys) / n
            sxx = sum((x - mx) ** 2 for x in xs)
            if sxx > 0:
                k = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
                d0 = my - k * mx
                if k > 0 and 0.0 <= d0 <= 40.0:
                    self.overheads["decode_0"], self.overheads["decode_k"] = d0, k
                    return
        d0 = self.overheads["decode_0"]
        ks = sorted(max(0.0, y - d0) / x for x, y in zip(xs, ys))
        self.overheads["decode_k"] = ks[len(ks) // 2]

    @staticmethod
    def _fit(data: list, a0: float, p0: float, now: float) -> Fit:
        """Weighted least squares on log s = alpha + p * x, pulled toward (log a0, p0)."""
        alpha0 = math.log(a0)
        lam_a, lam_p = 2.0, 6.0
        S = Sx = Sxx = Sy = Sxy = 0.0
        n = 0
        for r in data:
            if not r["tokens"] or not r["step_median"]:
                continue
            age_days = max(0.0, (now - r["created_at"]) / 86400_000)
            w = 0.5 ** (age_days / 30) * (0.5 if r["source"] == "log" else 1.0)
            x = math.log(r["tokens"] / T0)
            y = math.log(r["step_median"])
            # robust: a run 2.5x off the prior (VRAM paging while gaming, a stall) barely counts
            if abs(y - (alpha0 + p0 * x)) > 0.9:
                w *= 0.05
            S += w; Sx += w * x; Sxx += w * x * x; Sy += w * y; Sxy += w * x * y
            n += 1
        # normal equations with ridge toward the prior
        A11, A12, A22 = S + lam_a, Sx, Sxx + lam_p
        b1, b2 = Sy + lam_a * alpha0, Sxy + lam_p * p0
        det = A11 * A22 - A12 * A12
        if det <= 1e-9:
            return Fit(a0, p0, n)
        alpha = (b1 * A22 - b2 * A12) / det
        p = (A11 * b2 - A12 * b1) / det
        p = min(2.2, max(0.8, p))
        return Fit(math.exp(alpha), p, n)

    # ---- estimates ------------------------------------------------------------------------------------
    def step_seconds(self, family: str, tokens: float) -> float:
        f = self.fits.get(base_family(family)) or Fit(*SEED["ref2va/int8"], 0)
        return self.kappa * f.a * (max(1.0, tokens) / T0) ** f.p

    def decode_seconds(self, frames: int, width: int, height: int) -> float:
        return self.overheads["decode_0"] + self.overheads["decode_k"] * frames * width * height

    def estimate(self, derived: dict, cold_unet: bool = False, cached_prep: bool = False) -> dict:
        fam = derived.get("family") or "ref2va/int8"
        step = self.step_seconds(fam, derived.get("tokens") or T0)
        steps = int(derived.get("steps") or 20)
        prep = 0.5 if cached_prep else self.overheads["prep"] + PREP_PER_REF * int(derived.get("n_images") or 0)
        load = self.overheads["cold_unet"] if cold_unet else 0.0
        sample = steps * step
        decode = self.decode_seconds(int(derived.get("frames") or 243), int(derived.get("width") or 864), int(derived.get("height") or 480))
        save = self.overheads["save"]
        total = prep + load + sample + decode + save
        f = self.fits.get(base_family(fam))
        sig = SIGMA_LOG * (1.6 if (not f or f.n < 3) else 1.0)
        lo = (prep + load) * 0.7 + sample * math.exp(-1.28 * sig) + decode * 0.8 + save
        hi = (prep + load) * 1.3 + sample * math.exp(1.28 * sig) + decode * 1.25 + save
        return {"p50": round(total, 1), "p10": round(lo, 1), "p90": round(hi, 1), "step_s": round(step, 2),
                "parts": {"prep": round(prep, 1), "load": round(load, 1), "sample": round(sample, 1),
                          "decode": round(decode, 1), "save": round(save, 1)},
                "family": fam, "kappa": round(self.kappa, 3), "samples": f.n if f else 0}

    def why(self, est: dict, cold_unet: bool) -> list[str]:
        out = []
        load = est["parts"]["load"]
        if cold_unet and load >= 5:
            out.append(f"要换模型（加载约 {round(load)} 秒）" if load < 90 else f"要换模型（加载约 {round(load / 60, 1)} 分钟）")
        if self.kappa > 1.2:
            if self.backend == "local":
                out.append(f"最近这台电脑比平时慢 {round((self.kappa - 1) * 100)}%（可能是别的程序占了显存）")
            else:
                out.append(f"最近{self.label}比平时慢 {round((self.kappa - 1) * 100)}%")
        if est.get("samples", 0) < 3:
            out.append("这种设置的历史样本还少，估计会更粗" if self.backend == "local" or est.get("samples", 0) else
                       f"{self.label}还没跑过这种设置，先按本机速度的 {self.speed:g} 倍估算")
        return out

    # ---- samples --------------------------------------------------------------------------------------
    def add_sample(self, key: str, source: str, family: str, derived: dict, phases: dict, step_median: float | None,
                   total_s: float | None, cold: bool) -> None:
        self.db.upsert("eta_samples", {
            "sample_key": key, "source": source, "family": family, "tokens": float(derived.get("tokens") or 0),
            "frames": derived.get("frames"), "width": derived.get("width"), "height": derived.get("height"),
            "n_refs": derived.get("n_images"), "steps": derived.get("steps"), "step_median": step_median,
            "prep_s": phases.get("prep"), "load_s": phases.get("load"), "decode_s": phases.get("decode"),
            "save_s": phases.get("save"), "total_s": total_s, "cold": 1 if cold else 0, "created_at": now_ms(),
            "backend": self.backend,
        }, "sample_key")
        self.refit()
