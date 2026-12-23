"""Build local H3 workflows from parameterized graph templates."""
from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass, field
from importlib import resources
from typing import Any

from .canvas import ASPECTS, frames_for_seconds, latent_frames, ref_match_size, resolution, tokens
from .resolve import is_link
from .roles import Roles, find_roles

TEMPLATES = {"ref2va": "ref2va.json", "t2v": "t2v.json", "i2v": "t2v.json"}
UNET_FOR = {"ref2va": "minimax_h3_ref2va_pruned_int8_convrot", "t2v": "minimax_h3_fl2va_pruned_int8_convrot",
            "i2v": "minimax_h3_fl2va_pruned_int8_convrot"}
TURBO_LORA = {"ref2va": "minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors",
              "t2v": "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
              "i2v": "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors"}
TURBO_STEPS = {"ref2va": 4, "t2v": 8, "i2v": 8}
TURBO_SCHED = {"ref2va": "beta", "t2v": "simple", "i2v": "simple"}
SPARSE_INPUTS = {"selection": "sol-attn", "selection.tau": 1.3, "start_percent": 0.2, "end_percent": 1.0,
                 "dense_blocks": "", "min_tokens": 12288, "extra_tokens": 256,
                 "sink_conditioning": "exact_kv_and_rows", "verbose": False}
REF_PREFIXES = ("ref_images.", "ref_audios.", "ref_videos.", "ref_video_audios.")
LOADERS = ("LoadImage", "LoadAudio", "LoadVideo", "GetVideoComponents")


class BuildError(ValueError):
    pass


@dataclass
class BuildResult:
    graph: dict
    roles: Roles
    derived: dict
    phase_map: dict
    warnings: list = field(default_factory=list)


_cache: dict[str, dict] = {}


def template(mode: str) -> dict:
    name = TEMPLATES.get(mode)
    if not name:
        raise BuildError(f"不支持的模式：{mode}")
    if name not in _cache:
        text = resources.files("h3wb.graphs").joinpath("templates", name).read_text(encoding="utf-8")
        _cache[name] = json.loads(text)
    return copy.deepcopy(_cache[name])


def defaults() -> dict:
    return {"mode": "ref2va", "prompt": "", "seconds": 10.0, "aspect": "16:9 (Widescreen)", "megapixels": 0.4,
            "steps": 20, "attention": "int8", "turbo": False, "sampler": "res_multistep", "scheduler": "simple",
            "seed": 0, "ref_image_size": "match", "refs": [], "first_frame": None, "last_frame": None,
            "output_prefix": "workbench/ad-hoc", "preview": True}


def normalize(spec: dict) -> dict:
    s = {**defaults(), **{k: v for k, v in spec.items() if v is not None}}
    s["mode"] = str(s["mode"])
    if s["mode"] not in TEMPLATES:
        raise BuildError(f"不支持的模式：{s['mode']}")
    s["seconds"] = round(float(s["seconds"]), 3)
    if not (0.2 <= s["seconds"] <= 30):
        raise BuildError("时长要在 0.2–30 秒之间")
    if s["aspect"] not in ASPECTS:
        raise BuildError(f"不认识的画幅：{s['aspect']}")
    s["megapixels"] = round(float(s["megapixels"]), 2)
    if not (0.1 <= s["megapixels"] <= 2.0):
        raise BuildError("清晰度要在 0.1–2.0 MP 之间")
    s["steps"] = int(s["steps"])
    if not (1 <= s["steps"] <= 80):
        raise BuildError("步数要在 1–80 之间")
    if s["attention"] not in ("dense", "int8", "int8_sparse"):
        raise BuildError("加速方式只能是 dense / int8 / int8_sparse")
    s["seed"] = int(s["seed"]) & ((1 << 53) - 1)
    s["turbo"] = bool(s["turbo"])
    s["prompt"] = str(s["prompt"]).strip()
    return s


def _set_prompt(g: dict, r: Roles, text: str) -> None:
    if r.text:
        g[r.text]["inputs"]["value"] = text
    else:
        g[r.cond]["inputs"]["prompt"] = text


def build(spec: dict, available: dict | None = None) -> BuildResult:
    """spec: normalized fields + refs [{kind: image|audio, name, w?, h?}] with ComfyUI input names.
    available: optional object_info summary (loras/attention/aspects) to validate against."""
    s = normalize(spec)
    mode = s["mode"]
    g = template(mode)
    r = find_roles(g)
    warnings: list[dict] = []
    ins = g[r.cond]["inputs"]

    # ---- references ---------------------------------------------------------------------------------
    for k in [k for k, n in g.items() if n.get("class_type") in LOADERS]:
        del g[k]
    for k in [k for k in ins if k.startswith(REF_PREFIXES) or k in ("first_frame", "last_frame")]:
        del ins[k]
    images = [x for x in s["refs"] if x.get("kind", "image") == "image"]
    audios = [x for x in s["refs"] if x.get("kind") == "audio"]
    if mode == "ref2va":
        if len(images) > 9:
            raise BuildError("参考图最多 9 张")
        if len(audios) > 3:
            raise BuildError("参考音频最多 3 段")
        for j, a in enumerate(audios):
            nid = str(951 + j)
            g[nid] = {"class_type": "LoadAudio", "inputs": {"audio": a["name"]}}
            ins[f"ref_audios.ref_audio_{j}"] = [nid, 0]
        for i, im in enumerate(images):
            nid = str(901 + i)
            g[nid] = {"class_type": "LoadImage", "inputs": {"image": im["name"]}}
            ins[f"ref_images.ref_image_{i}"] = [nid, 0]
    else:
        if audios:
            raise BuildError("文生/图生视频不支持参考音频")
        if mode == "i2v":
            ff = s.get("first_frame") or (images[0] if images else None)
            if not ff:
                raise BuildError("图生视频需要一张首帧图")
            g["901"] = {"class_type": "LoadImage", "inputs": {"image": ff["name"]}}
            ins["first_frame"] = ["901", 0]
            lf = s.get("last_frame") or (images[1] if len(images) > 1 else None)
            if lf:
                g["902"] = {"class_type": "LoadImage", "inputs": {"image": lf["name"]}}
                ins["last_frame"] = ["902", 0]
        elif images:
            raise BuildError("文生视频不用参考图（要用图请选参考生视频或图生视频）")

    # ---- values ------------------------------------------------------------------------------------------
    g[r.noise]["inputs"]["noise_seed"] = s["seed"]
    if r.secs:
        g[r.secs]["inputs"]["value"] = s["seconds"]
    else:
        ins["length"] = frames_for_seconds(s["seconds"])
    _set_prompt(g, r, s["prompt"])
    prefix = re.sub(r"[^A-Za-z0-9_./-]", "_", s["output_prefix"]).replace("%", "_").strip("/")
    g[r.save]["inputs"]["filename_prefix"] = prefix
    if r.res:
        g[r.res]["inputs"]["megapixels"] = s["megapixels"]
        g[r.res]["inputs"]["aspect_ratio"] = s["aspect"]
    else:
        w, h = resolution(s["aspect"], s["megapixels"], 32)
        ins["width"], ins["height"] = w, h
    if mode == "ref2va":
        ins["ref_image_size"] = s["ref_image_size"]
    g[r.ksel]["inputs"]["sampler_name"] = s["sampler"]

    # ---- turbo / steps --------------------------------------------------------------------------------------
    steps = s["steps"]
    sched_name = s["scheduler"]
    if s["turbo"]:
        if not (r.steps_switch and r.model_switch and r.lora and r.turbo_bool and r.steps_turbo):
            raise BuildError("这个模板没有 Turbo 开关")
        lora_name = TURBO_LORA[mode]
        if available and available.get("loras") and lora_name not in available["loras"]:
            raise BuildError("ComfyUI 里没有 Turbo LoRA 文件，不能开 Turbo")
        g[r.lora]["inputs"]["lora_name"] = lora_name
        g[r.lora]["inputs"]["strength_model"] = 1.0
        g[r.model_switch]["inputs"]["on_true"] = [r.lora, 0]
        g[r.turbo_bool]["inputs"]["value"] = True
        steps = int(spec.get("turbo_steps") or TURBO_STEPS[mode])
        g[r.steps_turbo]["inputs"]["value"] = steps
        if spec.get("scheduler") in (None, "", "simple") and mode == "ref2va":
            sched_name = TURBO_SCHED[mode]
        warnings.append({"code": "turbo_unrated", "level": "info", "text": "Turbo 还没做过对照评估，画质好坏需要你自己判断。"})
    else:
        if r.turbo_bool:
            g[r.turbo_bool]["inputs"]["value"] = False
        if r.steps_full:
            g[r.steps_full]["inputs"]["value"] = steps
        else:
            g[r.sched]["inputs"]["steps"] = steps
    g[r.sched]["inputs"]["scheduler"] = sched_name

    # ---- attention --------------------------------------------------------------------------------------------
    att = s["attention"]
    if att != "dense":
        if available and available.get("attention") and "comfy kitchen attention" not in available["attention"]:
            warnings.append({"code": "int8_unavailable", "level": "warn", "text": "这台 ComfyUI 不支持 INT8 注意力，已改用原始注意力。"})
            att = "dense"
    if att in ("int8", "int8_sparse"):
        src = g[r.guider]["inputs"]["model"]
        g["9001"] = {"class_type": "ModelAttentionBackend", "inputs": {"model": src, "attention": "comfy kitchen attention"}}
        last = "9001"
        if att == "int8_sparse":
            g["9002"] = {"class_type": "BlockSparseAttention", "inputs": {"model": ["9001", 0], **SPARSE_INPUTS}}
            last = "9002"
        g[r.guider]["inputs"]["model"] = [last, 0]
    if mode != "ref2va" and att != "dense":
        warnings.append({"code": "int8_fl2va_untested", "level": "info", "text": "INT8 在文生/图生（fl2va 底模）上还没实测过。"})

    # ---- derived + validation -----------------------------------------------------------------------------------
    frames = frames_for_seconds(s["seconds"])
    w, h = resolution(s["aspect"], s["megapixels"], 32)
    ref_sizes = [ref_match_size(int(im.get("w") or w), int(im.get("h") or h), w, h) for im in images] if mode == "ref2va" else []
    derived = {
        "frames": frames, "width": w, "height": h, "fps": 24, "latent_t": latent_frames(frames),
        "tokens": tokens(frames, w, h, ref_sizes), "steps": steps, "scheduler": sched_name,
        "attention": att, "turbo": s["turbo"], "n_images": len(images), "n_audio": len(audios),
        "unet": g[r.unet]["inputs"].get("unet_name"), "seconds_actual": round(frames / 24, 3),
        "family": family_of(mode, att, s["turbo"]),
    }
    warnings += validate(g, r, s, images, audios)
    phase_map = phase_map_of(g, r)
    return BuildResult(graph=g, roles=r, derived=derived, phase_map=phase_map, warnings=warnings)


def quick_derive(spec: dict, ref_sizes: list[tuple[int, int]] | None = None) -> dict:
    """Derived numbers for estimates without building the graph."""
    s = normalize(spec)
    mode = s["mode"]
    frames = frames_for_seconds(s["seconds"])
    w, h = resolution(s["aspect"], s["megapixels"], 32)
    sizes = [ref_match_size(rw or w, rh or h, w, h) for rw, rh in (ref_sizes or [])] if mode == "ref2va" else []
    steps = int(spec.get("turbo_steps") or TURBO_STEPS[mode]) if s["turbo"] else s["steps"]
    return {"frames": frames, "width": w, "height": h, "tokens": tokens(frames, w, h, sizes), "steps": steps,
            "family": family_of(mode, s["attention"], s["turbo"]), "n_images": len(sizes),
            "unet": UNET_FOR[mode] + ".safetensors", "seconds_actual": round(frames / 24, 3), "attention": s["attention"],
            "turbo": s["turbo"]}


def title_from_prompt(prompt: str, n: int = 36) -> str:
    text = prompt or ""
    m = re.search(r"(?mi)^summary:\s*(.+)$", text)
    if m and m.group(1).strip():
        line = m.group(1).strip()
    else:
        line = next((ln.strip() for ln in text.splitlines()
                     if ln.strip() and not re.match(r"^[a-z_]+:\s*$", ln.strip())), "")
        line = re.sub(r"^[a-z_]+:\s*", "", line)
    line = re.sub(r"<[^>]+>", "", line).strip()
    return (line[:n] + "…") if len(line) > n else (line or "未命名")


def family_of(mode: str, attention: str, turbo: bool) -> str:
    unet = "ref2va" if mode == "ref2va" else "fl2va"
    return f"{unet}/{attention}{'/turbo' if turbo else ''}"


def phase_map_of(g: dict, r: Roles) -> dict:
    pm: dict[str, str] = {}
    for nid, n in g.items():
        ct = n.get("class_type")
        if ct in ("UNETLoader", "CLIPLoader", "VAELoader", "LoraLoaderModelOnly"):
            pm[nid] = "load"
        elif ct in LOADERS:
            pm[nid] = "prep"
    pm[r.cond] = "prep"
    pm[r.sampler] = "sample"
    for nid in (r.decode_a, r.decode_v):
        if nid:
            pm[nid] = "decode"
    pm[r.create] = "save"
    pm[r.save] = "save"
    return pm


def validate(g: dict, r: Roles, s: dict, images: list, audios: list) -> list[dict]:
    warnings: list[dict] = []
    fps = g[r.create]["inputs"].get("fps")
    if float(fps) != 24.0:
        raise BuildError(f"CreateVideo 的 fps 是 {fps}，H3 固定输出 24 fps，必须是 24")
    for nid, n in g.items():
        for k, v in n.get("inputs", {}).items():
            if is_link(v) and v[0] not in g:
                raise BuildError(f"节点 {nid} 的输入 {k} 连到了不存在的节点 {v[0]}")
    prompt = s["prompt"]
    if not prompt:
        raise BuildError("提示词是空的")
    if s["mode"] == "ref2va":
        pics = {int(m) for m in re.findall(r"<Picture (\d+)>", prompt)}
        auds = {int(m) for m in re.findall(r"<Audio (\d+)>", prompt)}
        if pics and pics != set(range(1, len(images) + 1)):
            warnings.append({"code": "picture_mismatch", "level": "block",
                             "text": f"提示词里写了 {len(pics)} 张图（{', '.join('图%d' % p for p in sorted(pics))}），实际接了 {len(images)} 张参考图。"})
        if auds and auds != set(range(1, len(audios) + 1)):
            warnings.append({"code": "audio_mismatch", "level": "block",
                             "text": f"提示词里写了 {len(auds)} 段音频，实际接了 {len(audios)} 段。"})
        if audios and not is_link(g[r.cond]["inputs"].get("audio_vae")):
            raise BuildError("H3 节点没有接 audio_vae，参考音频只会进到文本编码器")
    frames = frames_for_seconds(s["seconds"])
    if frames > 362:
        warnings.append({"code": "long_clip", "level": "warn", "text": "超过 15 秒：本机显存/内存可能吃紧，单条会跑很久。"})
    if s["megapixels"] >= 0.9:
        warnings.append({"code": "high_res", "level": "warn", "text": "接近 768P：每步大约慢 3 倍。"})
    return warnings
