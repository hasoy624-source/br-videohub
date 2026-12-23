"""H3 canvas math, identical to the ComfyUI nodes (Python round = banker's rounding, same as ComfyUI).

- frames: the ComfyMathExpression in the proven graphs:
  ``max(5, round(a * 24)) + (5 - (max(5, round(a * 24)) % 17)) % 17``  (10 s -> 243, 5 s -> 124, 1.7 s -> 56)
- ResolutionSelector: scale = sqrt(mp*1024*1024/(wr*hr)); w = round(wr*scale/m)*m ...
- latent frames for H3: ((F - 5) // 17) * 5 + 2
"""
from __future__ import annotations

import math

FPS = 24

ASPECTS: dict[str, tuple[int, int]] = {
    "1:1 (Square)": (1, 1),
    "2:3 (Portrait Photo)": (2, 3),
    "3:2 (Photo)": (3, 2),
    "3:4 (Portrait Standard)": (3, 4),
    "4:3 (Standard)": (4, 3),
    "9:16 (Portrait Widescreen)": (9, 16),
    "16:9 (Widescreen)": (16, 9),
    "21:9 (Ultrawide)": (21, 9),
}

ASPECT_SHORT = {
    "16:9 (Widescreen)": "16:9", "9:16 (Portrait Widescreen)": "9:16", "1:1 (Square)": "1:1",
    "4:3 (Standard)": "4:3", "3:4 (Portrait Standard)": "3:4", "3:2 (Photo)": "3:2",
    "2:3 (Portrait Photo)": "2:3", "21:9 (Ultrawide)": "21:9",
}


def frames_for_seconds(seconds: float) -> int:
    a = round(seconds * FPS)
    base = max(5, a)
    return base + (5 - (base % 17)) % 17


def seconds_for_frames(frames: int) -> float:
    return frames / FPS


def resolution(aspect: str, megapixels: float, multiple: int = 32) -> tuple[int, int]:
    wr, hr = ASPECTS.get(aspect, (16, 9))
    total = megapixels * 1024 * 1024
    scale = math.sqrt(total / (wr * hr))
    w = round(wr * scale / multiple) * multiple
    h = round(hr * scale / multiple) * multiple
    return int(w), int(h)


def latent_frames(frames: int) -> int:
    return ((frames - 5) // 17) * 5 + 2


def tokens(frames: int, width: int, height: int, ref_sizes: list[tuple[int, int]] | None = None) -> float:
    """Sequence length the DiT attends over: video latent tokens + reference-image tokens."""
    t = latent_frames(frames) * (width / 16) * (height / 16)
    for (rw, rh) in ref_sizes or []:
        t += (rw / 16) * (rh / 16)
    return float(t)


def ref_match_size(img_w: int, img_h: int, width: int, height: int) -> tuple[int, int]:
    """ref_image_size=match scales each reference to the generation's pixel area."""
    if not img_w or not img_h:
        return width, height
    area = width * height
    s = math.sqrt(area / (img_w * img_h))
    return max(16, int(img_w * s)), max(16, int(img_h * s))
