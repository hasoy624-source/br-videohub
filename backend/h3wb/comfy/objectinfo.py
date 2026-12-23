"""Cached /object_info for the node classes the workbench uses (dropdown validation, LoRA presence)."""
from __future__ import annotations

import logging
import time

log = logging.getLogger("h3wb.objectinfo")

NEEDED = [
    "UNETLoader", "CLIPLoader", "VAELoader", "LoraLoaderModelOnly", "ModelAttentionBackend",
    "BlockSparseAttention", "ResolutionSelector", "MiniMaxH3ReferenceToVideo", "MiniMaxH3ImageToVideo",
    "KSamplerSelect", "BasicScheduler", "LoadImage", "LoadAudio", "SaveVideo", "CreateVideo",
    "SamplerCustomAdvanced", "BasicGuider", "RandomNoise", "ComfyMathExpression", "PrimitiveFloat",
    "PrimitiveStringMultiline", "ComfySwitchNode", "VAEDecode", "VAEDecodeAudio",
]


class ObjectInfo:
    def __init__(self) -> None:
        self.data: dict[str, dict] = {}
        self.fetched_at = 0.0

    async def refresh(self, client) -> None:
        got = {}
        for cls in NEEDED:
            try:
                d = await client.object_info(cls)
                if isinstance(d, dict) and cls in d:
                    got[cls] = d[cls]
            except Exception as e:
                log.debug("object_info %s failed: %s", cls, e)
        if got:
            self.data = got
            self.fetched_at = time.time()

    def has(self, cls: str) -> bool:
        return cls in self.data

    def _input(self, cls: str, name: str):
        node = self.data.get(cls) or {}
        inputs = node.get("input") or {}
        for section in ("required", "optional"):
            sec = inputs.get(section) or {}
            if name in sec:
                return sec[name]
        return None

    def options(self, cls: str, name: str) -> list[str] | None:
        spec = self._input(cls, name)
        if not spec:
            return None
        first = spec[0] if isinstance(spec, (list, tuple)) and spec else None
        if isinstance(first, list):
            return [str(x) for x in first]
        if first == "COMBO" and len(spec) > 1 and isinstance(spec[1], dict):
            opts = spec[1].get("options")
            if isinstance(opts, list):
                return [str(x) for x in opts]
        return None

    def summary(self) -> dict:
        return {
            "unets": self.options("UNETLoader", "unet_name") or [],
            "clips": self.options("CLIPLoader", "clip_name") or [],
            "vaes": self.options("VAELoader", "vae_name") or [],
            "loras": self.options("LoraLoaderModelOnly", "lora_name") or [],
            "attention": self.options("ModelAttentionBackend", "attention") or [],
            "aspects": self.options("ResolutionSelector", "aspect_ratio") or [],
            "samplers": self.options("KSamplerSelect", "sampler_name") or [],
            "schedulers": self.options("BasicScheduler", "scheduler") or [],
            "h3_nodes": [c for c in ("MiniMaxH3ReferenceToVideo", "MiniMaxH3ImageToVideo") if c in self.data],
            "fetched_at": int(self.fetched_at * 1000) if self.fetched_at else None,
        }
