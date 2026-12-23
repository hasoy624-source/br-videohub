"""Paths and persistent settings.

Settings live in ``data/settings.json`` (UTF-8). Unknown keys are kept, missing keys fall back to
DEFAULTS, so older and newer files both load. Everything user-facing is Chinese; keys stay English.
"""
from __future__ import annotations

import copy
import json
import os
import threading
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB_DIST = ROOT / "web" / "dist"

COMFY_ROOT_DEFAULT = os.environ.get("H3WB_COMFY_ROOT", str(ROOT.parent / "ComfyUI-portable"))

DEFAULTS: dict = {
    "comfy": {
        "url": "http://127.0.0.1:8188",
        "root": COMFY_ROOT_DEFAULT,
        "python": COMFY_ROOT_DEFAULT + r"\python\python.exe",
        "main_dir": COMFY_ROOT_DEFAULT + r"\ComfyUI",
        # same flags as start-comfyui-h3.bat, minus --auto-launch
        "flags": ["--listen", "127.0.0.1", "--port", "8188", "--vram-headroom", "3",
                  "--reserve-vram", "2", "--disable-async-offload", "--disable-pinned-memory"],
        "required_flags": ["--disable-pinned-memory", "--vram-headroom", "--reserve-vram",
                           "--disable-async-offload"],
        "other_installs": [],
        "preview": True,
    },
    "library": {
        "roots": [COMFY_ROOT_DEFAULT + r"\ComfyUI\output"],
        "scan_interval_s": 60,
        "trash_roots": [COMFY_ROOT_DEFAULT + r"\ComfyUI\output"],
    },
    "defaults": {
        "mode": "ref2va",
        "seconds": 10.0,
        "aspect": "16:9 (Widescreen)",
        "megapixels": 0.4,
        "steps": 20,
        "attention": "int8",          # dense | int8 | int8_sparse
        "attention_t2v": "dense",     # INT8 on the fl2va base is untested
        "sampler": "res_multistep",
        "scheduler": "simple",
        "ref_image_size": "match",
        "seed_policy": "random",      # random | fixed
        "seed": 42,
        "count": 1,
        "turbo": False,
    },
    "guard": {
        "enabled": True,
        "game_processes": [],
        "detect_fullscreen": True,
        "detect_gpu_3d": True,          # another process using the GPU 3D engine heavily = a game
        "gpu_3d_threshold": 40.0,
        "min_commit_gb": 6.0,          # before a job that has to load its model
        "min_commit_warm_gb": 2.0,     # before a job that reuses the model ComfyUI already holds
        "min_vram_gb": 3.0,            # VRAM other programs leave for ComfyUI
        "emergency_enabled": True,
        "emergency_commit_gb": 1.0,
        "emergency_seconds": 30,
        "cooldown_s": 120,
        "cancel_on_game": False,
        "schedule": {"enabled": False, "start": "00:30", "end": "09:00"},
        "start_at": None,             # unix ms; one-off "从几点开始"
        "free_vram_idle_min": 0,      # 0 = off
    },
    "notify": {"desktop": True, "sound": True, "title_progress": True},
    # compute backends: "local" is this PC (the `comfy` section above); cloud machines are in `remotes`
    # (fields: see remote/backends.py RemoteConfig). Secrets never live here: keys are files under data\ssh.
    "compute": {"default": "local", "remotes": [], "idle_remind_min": 20},
    "lan": {"enabled": False, "access_code_hash": None},
    "ui": {"motion": "full", "density": "comfortable"},
    "exit": {"handoff_default": "ask"},
}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


@dataclass
class Paths:
    data: Path

    @property
    def db(self) -> Path: return self.data / "workbench.db"
    @property
    def settings(self) -> Path: return self.data / "settings.json"
    @property
    def cache(self) -> Path: return self.data / "cache"
    @property
    def assets(self) -> Path: return self.data / "assets"
    @property
    def exports(self) -> Path: return self.data / "exports"
    @property
    def logs(self) -> Path: return self.data / "logs"
    @property
    def tmp(self) -> Path: return self.data / "tmp"
    @property
    def run_file(self) -> Path: return self.data / "run.json"

    def ensure(self) -> None:
        for p in (self.data, self.cache, self.assets, self.exports, self.logs, self.tmp,
                  self.cache / "posters", self.cache / "sprites", self.cache / "peaks",
                  self.cache / "frames", self.cache / "previews", self.cache / "thumbs"):
            p.mkdir(parents=True, exist_ok=True)


class Settings:
    """Thread-safe JSON settings with defaults."""

    def __init__(self, path: Path, overrides: dict | None = None):
        self.path = path
        self._lock = threading.RLock()
        self._overrides = overrides or {}
        self._data = _merge(DEFAULTS, {})
        self.load()

    def load(self) -> None:
        with self._lock:
            stored = {}
            if self.path.exists():
                try:
                    stored = json.loads(self.path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    stored = {}
            self._data = _merge(_merge(DEFAULTS, stored), self._overrides)

    def get(self, *keys, default=None):
        with self._lock:
            cur = self._data
            for k in keys:
                if not isinstance(cur, dict) or k not in cur:
                    return default
                cur = cur[k]
            return copy.deepcopy(cur)

    def all(self) -> dict:
        with self._lock:
            return copy.deepcopy(self._data)

    def update(self, patch: dict) -> dict:
        with self._lock:
            stored = {}
            if self.path.exists():
                try:
                    stored = json.loads(self.path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    stored = {}
            stored = _merge(stored, patch)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(stored, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)
            self._data = _merge(_merge(DEFAULTS, stored), self._overrides)
            return copy.deepcopy(self._data)

    def public(self) -> dict:
        """Settings safe to send to the browser (no secrets)."""
        d = self.all()
        d["lan"] = {"enabled": d["lan"]["enabled"], "code_set": bool(d["lan"].get("access_code_hash"))}
        return d
