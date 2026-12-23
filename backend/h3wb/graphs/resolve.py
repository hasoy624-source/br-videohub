"""Read values out of an API-format ComfyUI graph by following links through primitive,
switch and math nodes. Shared by the graph builder, the library importer and the fake ComfyUI."""
from __future__ import annotations

from typing import Any

from .canvas import frames_for_seconds, resolution

FRAMES_EXPR = "max(5, round(a * 24)) + (5 - (max(5, round(a * 24)) % 17)) % 17"


def is_link(v: Any) -> bool:
    return isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and isinstance(v[1], int)


def nodes_of(graph: dict, class_type: str) -> list[str]:
    return [nid for nid, n in graph.items() if isinstance(n, dict) and n.get("class_type") == class_type]


def one_of(graph: dict, class_type: str) -> str | None:
    ids = nodes_of(graph, class_type)
    return ids[0] if len(ids) == 1 else None


def value(graph: dict, v: Any, depth: int = 0) -> Any:
    """Resolve a literal or a link to a concrete value (None if it cannot be resolved)."""
    if depth > 12:
        return None
    if not is_link(v):
        return v
    nid, slot = v
    node = graph.get(nid)
    if not isinstance(node, dict):
        return None
    ct = node.get("class_type", "")
    ins = node.get("inputs", {})
    if ct.startswith("Primitive"):
        return value(graph, ins.get("value"), depth + 1)
    if ct == "ComfySwitchNode":
        sw = value(graph, ins.get("switch"), depth + 1)
        branch = ins.get("on_true") if sw else ins.get("on_false")
        return value(graph, branch, depth + 1)
    if ct == "ComfyMathExpression":
        a = value(graph, ins.get("values.a"), depth + 1)
        expr = (ins.get("expression") or "").strip()
        if a is None:
            return None
        if expr == FRAMES_EXPR:
            return frames_for_seconds(float(a))
        return None
    if ct == "ResolutionSelector":
        aspect = value(graph, ins.get("aspect_ratio"), depth + 1)
        mp = value(graph, ins.get("megapixels"), depth + 1)
        mult = value(graph, ins.get("multiple"), depth + 1) or 8
        if aspect is None or mp is None:
            return None
        w, h = resolution(aspect, float(mp), int(mult))
        return w if slot == 0 else h
    return None


def source_node(graph: dict, v: Any, through_primitive: bool = False) -> str | None:
    """The node id a link points at."""
    if not is_link(v):
        return None
    return v[0]
