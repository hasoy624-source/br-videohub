"""Read generation parameters back out of any H3 API graph (from an MP4 tag, ComfyUI's queue or
history). Uses the same role lookup as the builder, so build -> inspect round-trips."""
from __future__ import annotations

from .canvas import ASPECT_SHORT, frames_for_seconds
from .resolve import is_link, nodes_of, value
from .roles import GraphShapeError, find_roles


def extract_params(graph: dict) -> dict:
    out: dict = {"mode": None, "prompt": None, "seed": None, "steps": None, "seconds": None, "frames": None,
                 "width": None, "height": None, "aspect": None, "megapixels": None, "attention": "dense",
                 "turbo": False, "sampler": None, "scheduler": None, "unet": None, "refs": [], "audio_refs": [],
                 "first_frame": None, "last_frame": None, "ref_image_size": None, "fps": None,
                 "prefix": None, "ok": False}
    if not isinstance(graph, dict):
        return out
    try:
        r = find_roles(graph)
    except GraphShapeError:
        return _loose(graph, out)
    ins = graph[r.cond]["inputs"]
    out["mode"] = "ref2va" if r.cond_class == "MiniMaxH3ReferenceToVideo" else (
        "i2v" if is_link(ins.get("first_frame")) else "t2v")
    out["prompt"] = value(graph, ins.get("prompt"))
    out["seed"] = value(graph, graph[r.noise]["inputs"].get("noise_seed"))
    out["frames"] = value(graph, ins.get("length"))
    if r.secs:
        out["seconds"] = value(graph, graph[r.secs]["inputs"].get("value"))
    elif out["frames"]:
        out["seconds"] = round(out["frames"] / 24, 3)
    out["width"] = value(graph, ins.get("width"))
    out["height"] = value(graph, ins.get("height"))
    if r.res:
        out["aspect"] = graph[r.res]["inputs"].get("aspect_ratio")
        out["megapixels"] = graph[r.res]["inputs"].get("megapixels")
    out["steps"] = value(graph, graph[r.sched]["inputs"].get("steps"))
    out["scheduler"] = graph[r.sched]["inputs"].get("scheduler")
    out["sampler"] = graph[r.ksel]["inputs"].get("sampler_name")
    out["unet"] = graph[r.unet]["inputs"].get("unet_name")
    out["ref_image_size"] = ins.get("ref_image_size")
    out["fps"] = graph[r.create]["inputs"].get("fps")
    out["prefix"] = graph[r.save]["inputs"].get("filename_prefix")
    if r.turbo_bool:
        out["turbo"] = bool(value(graph, graph[r.turbo_bool]["inputs"].get("value")))
    att = "dense"
    for nid in nodes_of(graph, "ModelAttentionBackend"):
        if graph[nid]["inputs"].get("attention") == "comfy kitchen attention":
            att = "int8"
    if att == "int8" and nodes_of(graph, "BlockSparseAttention"):
        att = "int8_sparse"
    out["attention"] = att
    refs = sorted(((k, v) for k, v in ins.items() if k.startswith("ref_images.") and is_link(v)),
                  key=lambda kv: int(kv[0].rsplit("_", 1)[-1]))
    out["refs"] = [graph.get(v[0], {}).get("inputs", {}).get("image") for _, v in refs]
    auds = sorted(((k, v) for k, v in ins.items() if k.startswith("ref_audios.") and is_link(v)),
                  key=lambda kv: int(kv[0].rsplit("_", 1)[-1]))
    out["audio_refs"] = [graph.get(v[0], {}).get("inputs", {}).get("audio") for _, v in auds]
    for k in ("first_frame", "last_frame"):
        if is_link(ins.get(k)):
            out[k] = graph.get(ins[k][0], {}).get("inputs", {}).get("image")
    out["ok"] = True
    return out


def _loose(graph: dict, out: dict) -> dict:
    """Best effort for graphs that are not one of our H3 shapes."""
    for nid, n in graph.items():
        ct = n.get("class_type")
        if ct in ("MiniMaxH3ReferenceToVideo", "MiniMaxH3ImageToVideo"):
            out["mode"] = "ref2va" if ct == "MiniMaxH3ReferenceToVideo" else "t2v"
            out["prompt"] = value(graph, n["inputs"].get("prompt"))
            out["frames"] = value(graph, n["inputs"].get("length"))
        elif ct == "RandomNoise":
            out["seed"] = n["inputs"].get("noise_seed")
        elif ct == "BasicScheduler":
            out["steps"] = value(graph, n["inputs"].get("steps"))
        elif ct == "SaveVideo":
            out["prefix"] = n["inputs"].get("filename_prefix")
    return out


def describe(graph: dict) -> dict:
    """Short summary for external queue items."""
    p = extract_params(graph)
    title = None
    if p.get("prompt"):
        title = " ".join(str(p["prompt"]).split())[:60]
    return {"mode": p.get("mode"), "title": title, "frames": p.get("frames"), "steps": p.get("steps"),
            "seconds": p.get("seconds"), "attention": p.get("attention"), "turbo": p.get("turbo")}


def short_aspect(aspect: str | None) -> str | None:
    return ASPECT_SHORT.get(aspect or "", aspect)


def spec_from_params(p: dict) -> dict:
    """A rerunnable spec from extracted params (references by ComfyUI input name)."""
    return {
        "mode": p.get("mode") or "ref2va", "prompt": p.get("prompt") or "",
        "seconds": p.get("seconds") or (round((p.get("frames") or 243) / 24, 3)),
        "aspect": p.get("aspect") or "16:9 (Widescreen)", "megapixels": p.get("megapixels") or 0.4,
        "steps": p.get("steps") or 20, "attention": p.get("attention") or "dense", "turbo": bool(p.get("turbo")),
        "sampler": p.get("sampler") or "res_multistep", "scheduler": p.get("scheduler") or "simple",
        "seed": p.get("seed") or 0, "ref_image_size": p.get("ref_image_size") or "match",
        "ref_names": p.get("refs") or [], "audio_names": p.get("audio_refs") or [],
        "first_frame_name": p.get("first_frame"), "last_frame_name": p.get("last_frame"),
    }


_ = frames_for_seconds
