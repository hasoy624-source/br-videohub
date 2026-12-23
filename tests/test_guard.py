"""Resource guard: memory rules (cold vs warm model, VRAM other programs leave) and the short settle
after a memory dip, versus the long cooldown after a game."""
from __future__ import annotations

from types import SimpleNamespace

from h3wb.jobs import guard as G

GB = 1024 ** 3


class FakeSettings:
    def __init__(self, guard: dict):
        self.d = {"guard": guard}

    def get(self, *path, default=None):
        cur = self.d
        for k in path:
            if not isinstance(cur, dict) or k not in cur:
                return default
            cur = cur[k]
        return cur


class FakeSampler:
    def __init__(self):
        self.latest = None

    def set(self, commit_free_gb: float, vram_used_gb: float = 6.0, other_gb: float = 1.0):
        self.latest = {"commit_limit": 46 * GB, "commit_used": int((46 - commit_free_gb) * GB),
                       "gpu": {"vram_total": 10 * GB, "vram_used": int(vram_used_gb * GB)},
                       "vram_split": {"other": int(other_gb * GB)}}

    def gpu_3d_others(self):
        return []


def make(clock):
    cfg = {"enabled": True, "game_processes": [], "detect_fullscreen": False, "detect_gpu_3d": False,
           "min_commit_gb": 6.0, "min_commit_warm_gb": 2.0, "min_vram_gb": 3.0, "cooldown_s": 120}
    smp = FakeSampler()
    g = G.Guard(SimpleNamespace(settings=FakeSettings(cfg), sampler=smp))
    return g, smp, cfg


def test_warm_model_needs_less_commit(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(G.time, "time", lambda: now[0])
    g, smp, _ = make(now)
    smp.set(commit_free_gb=5.0)
    assert g.check_dispatch(warm=False)["codes"] == ["commit"]
    g2, smp2, _ = make(now)
    smp2.set(commit_free_gb=5.0)
    assert not g2.check_dispatch(warm=True)["blocked"]


def test_memory_dip_only_settles_briefly(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(G.time, "time", lambda: now[0])
    g, smp, _ = make(now)
    smp.set(commit_free_gb=5.0)
    assert g.check_dispatch()["blocked"]
    smp.set(commit_free_gb=7.0)
    now[0] += 1
    r = g.check_dispatch()
    assert r["codes"] == ["settle"] and r["resume_at"]
    now[0] += G.MEM_SETTLE_S + 0.5
    assert not g.check_dispatch()["blocked"]          # seconds, not the 2-minute game cooldown


def test_vram_counts_only_other_programs(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(G.time, "time", lambda: now[0])
    g, smp, _ = make(now)
    smp.set(commit_free_gb=10.0, vram_used_gb=8.5, other_gb=1.0)   # ComfyUI holds 7.5 GB: fine
    assert not g.check_dispatch(warm=True)["blocked"]
    smp.set(commit_free_gb=10.0, vram_used_gb=8.5, other_gb=8.0)   # a game holds 8 GB
    assert g.check_dispatch(warm=True)["codes"] == ["vram"]


def test_game_cooldown_still_long(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(G.time, "time", lambda: now[0])
    g, smp, cfg = make(now)
    smp.set(commit_free_gb=10.0)
    monkeypatch.setattr(g, "detect_game", lambda: "cs2.exe")
    assert g.check_dispatch()["codes"] == ["game"]
    monkeypatch.setattr(g, "detect_game", lambda: None)
    now[0] += 30
    assert g.check_dispatch()["codes"] == ["cooldown"]
    now[0] += 100
    assert not g.check_dispatch()["blocked"]
