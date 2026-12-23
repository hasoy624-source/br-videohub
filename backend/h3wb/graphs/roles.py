"""Find the nodes of an H3 API graph by their role in the wiring (not by id).

Works on the Ref2VA template (plain ids: 136, 138, ...) and the T2V template (flattened subgraph ids
such as "140:131"), starting from the single SamplerCustomAdvanced and following links.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .resolve import is_link, nodes_of

H3_COND = ("MiniMaxH3ReferenceToVideo", "MiniMaxH3ImageToVideo")


class GraphShapeError(ValueError):
    pass


@dataclass
class Roles:
    sampler: str
    guider: str
    noise: str
    sched: str
    ksel: str
    cond: str
    cond_class: str
    unet: str
    create: str
    save: str
    text: str | None = None            # PrimitiveStringMultiline feeding cond.prompt (None = literal)
    expr: str | None = None            # ComfyMathExpression feeding cond.length
    secs: str | None = None            # PrimitiveFloat feeding expr.values.a
    res: str | None = None             # ResolutionSelector feeding width/height
    steps_switch: str | None = None
    steps_full: str | None = None
    steps_turbo: str | None = None
    turbo_bool: str | None = None
    model_switch: str | None = None
    lora: str | None = None
    decode_v: str | None = None
    decode_a: str | None = None
    loaders: list[str] = field(default_factory=list)


def _one(graph: dict, ct: str) -> str:
    ids = nodes_of(graph, ct)
    if len(ids) != 1:
        raise GraphShapeError(f"模板里应该正好有 1 个 {ct}，实际 {len(ids)} 个")
    return ids[0]


def _src(graph: dict, node: str, inp: str) -> str | None:
    v = graph.get(node, {}).get("inputs", {}).get(inp)
    return v[0] if is_link(v) else None


def _ct(graph: dict, nid: str | None) -> str | None:
    return graph.get(nid, {}).get("class_type") if nid else None


def find_roles(graph: dict) -> Roles:
    sampler = _one(graph, "SamplerCustomAdvanced")
    s_in = graph[sampler]["inputs"]
    guider, noise, sched, ksel = (_src(graph, sampler, k) for k in ("guider", "noise", "sigmas", "sampler"))
    cond = _src(graph, sampler, "latent_image")
    if not all((guider, noise, sched, ksel, cond)):
        raise GraphShapeError("SamplerCustomAdvanced 的输入不完整")
    if not is_link(s_in.get("latent_image")) or s_in["latent_image"][1] != 1:
        raise GraphShapeError("latent_image 应该接 H3 条件节点的第 2 个输出")
    cond_class = _ct(graph, cond) or ""
    if cond_class not in H3_COND:
        raise GraphShapeError(f"latent_image 接的是 {cond_class}，不是 H3 条件节点")
    r = Roles(sampler=sampler, guider=guider, noise=noise, sched=sched, ksel=ksel, cond=cond,
              cond_class=cond_class, unet=_one(graph, "UNETLoader"), create=_one(graph, "CreateVideo"),
              save=_one(graph, "SaveVideo"))
    c_in = graph[cond]["inputs"]
    t = _src(graph, cond, "prompt")
    if t and _ct(graph, t) == "PrimitiveStringMultiline":
        r.text = t
    elif t:
        raise GraphShapeError("提示词接到了不认识的节点")
    e = _src(graph, cond, "length")
    if e and _ct(graph, e) == "ComfyMathExpression":
        r.expr = e
        s = _src(graph, e, "values.a")
        if s and _ct(graph, s) == "PrimitiveFloat":
            r.secs = s
    rs = _src(graph, cond, "width")
    if rs and _ct(graph, rs) == "ResolutionSelector" and _src(graph, cond, "height") == rs:
        r.res = rs
    sw = _src(graph, sched, "steps")
    if sw and _ct(graph, sw) == "ComfySwitchNode":
        r.steps_switch = sw
        r.steps_full = _src(graph, sw, "on_false")
        r.steps_turbo = _src(graph, sw, "on_true")
        r.turbo_bool = _src(graph, sw, "switch")
    ms = _src(graph, guider, "model")
    if ms and _ct(graph, ms) == "ComfySwitchNode":
        r.model_switch = ms
        for branch in ("on_true", "on_false"):
            b = _src(graph, ms, branch)
            if b and _ct(graph, b) == "LoraLoaderModelOnly":
                r.lora = b
    for nid, n in graph.items():
        ct = n.get("class_type")
        if ct == "VAEDecode" and _src(graph, nid, "samples") == sampler:
            r.decode_v = nid
        elif ct == "VAEDecodeAudio" and _src(graph, nid, "samples") == sampler:
            r.decode_a = nid
        elif ct in ("UNETLoader", "CLIPLoader", "VAELoader"):
            r.loaders.append(nid)
    return r
