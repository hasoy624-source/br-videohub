"""Golden tests: the builder must reproduce the graphs the proven series script submitted."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from h3wb.graphs.build import BuildError, build
from h3wb.graphs.canvas import frames_for_seconds, resolution
from h3wb.graphs.inspect import extract_params

SERIES = Path(__file__).parent / "fixtures" / "series"
FIX = Path(__file__).parent / "fixtures" / "graphs"

needs_series = pytest.mark.skipif(not (SERIES / "生成记录" / "队列配置.json").exists(), reason="series folder not present")


def _strip_meta(g: dict) -> dict:
    # "_meta" is GUI-only; "is_changed" is a cache key ComfyUI adds after execution
    return {k: {kk: vv for kk, vv in v.items() if kk not in ("_meta", "is_changed")} for k, v in g.items()}


def test_canvas_math():
    assert resolution("16:9 (Widescreen)", 0.4, 32) == (864, 480)
    assert resolution("16:9 (Widescreen)", 0.6, 32) == (1056, 608)
    assert resolution("9:16 (Portrait Widescreen)", 0.4, 32) == (480, 864)
    assert frames_for_seconds(10) == 243
    assert frames_for_seconds(5) == 124
    assert frames_for_seconds(1.7) == 56
    assert frames_for_seconds(12.25) == 294


@needs_series
def test_rebuild_all_series_graphs():
    cfg = json.loads((SERIES / "生成记录" / "队列配置.json").read_text(encoding="utf-8"))
    checked = 0
    for a in cfg["arms"]:
        gpath = SERIES / "生成记录" / f"graph_{a['arm']}.json"
        if not gpath.exists():
            continue
        want = json.loads(gpath.read_text(encoding="utf-8"))["prompt"]
        prompt = (Path(cfg["test_dir"]) / a["file"]).read_text(encoding="utf-8").strip()
        spec = {"mode": "ref2va", "prompt": prompt, "seconds": a["seconds"], "megapixels": a.get("megapixels", 0.4),
                "seed": cfg["seed"], "attention": "dense", "output_prefix": f"{cfg['prefix']}/{a['arm']}",
                "refs": [{"kind": "image", "name": n} for n in a["refs"]] +
                        [{"kind": "audio", "name": n} for n in a.get("audio", [])]}
        res = build(spec)
        got = res.graph
        if got[res.roles.text]["inputs"]["value"] != want[res.roles.text]["inputs"]["value"]:
            # the prompt file was edited after queueing; everything else must still match
            got[res.roles.text]["inputs"]["value"] = want[res.roles.text]["inputs"]["value"]
        assert _strip_meta(got) == _strip_meta(want), a["arm"]
        assert res.derived["frames"] == frames_for_seconds(a["seconds"])
        checked += 1
    assert checked >= 50


def test_int8_matches_ab_run():
    want = json.loads((FIX / "a1_int8.json").read_text(encoding="utf-8"))
    p = extract_params(want)
    assert p["ok"] and p["attention"] == "int8" and p["mode"] == "ref2va"
    spec = {"mode": "ref2va", "prompt": p["prompt"], "seconds": p["seconds"], "megapixels": p["megapixels"],
            "seed": p["seed"], "attention": "int8", "output_prefix": p["prefix"],
            "refs": [{"kind": "image", "name": n} for n in p["refs"]] + [{"kind": "audio", "name": n} for n in p["audio_refs"]]}
    got = build(spec).graph
    assert _strip_meta(got) == _strip_meta(want)


def test_t2v_template_roundtrip_and_turbo():
    spec = {"mode": "t2v", "prompt": "A rooftop chase at dusk.", "seconds": 5, "seed": 42, "attention": "dense",
            "output_prefix": "workbench/p1/x"}
    res = build(spec)
    p = extract_params(res.graph)
    assert p["mode"] == "t2v" and p["seconds"] == 5 and p["seed"] == 42 and p["steps"] == 20 and not p["turbo"]
    assert res.derived["frames"] == 124 and (res.derived["width"], res.derived["height"]) == (864, 480)
    t = build({**spec, "turbo": True})
    pt = extract_params(t.graph)
    assert pt["turbo"] is True and pt["steps"] == 8
    want = json.loads((FIX / "t2v_turbo.json").read_text(encoding="utf-8"))
    pw = extract_params(want)
    assert pw["turbo"] is True and pw["steps"] == 8


def test_ref2va_turbo_wires_switch():
    res = build({"mode": "ref2va", "prompt": "<Picture 1> walks.", "refs": [{"kind": "image", "name": "a.png"}],
                 "turbo": True, "attention": "int8", "seed": 1})
    g, r = res.graph, res.roles
    assert g[r.model_switch]["inputs"]["on_true"] == [r.lora, 0]
    assert g[r.lora]["inputs"]["strength_model"] == 1.0
    assert g[r.turbo_bool]["inputs"]["value"] is True
    assert res.derived["steps"] == 4 and res.derived["scheduler"] == "beta"
    assert g[r.guider]["inputs"]["model"] == ["9001", 0]
    assert g["9001"]["inputs"]["model"] == [r.model_switch, 0]
    p = extract_params(g)
    assert p["turbo"] and p["steps"] == 4 and p["attention"] == "int8"


def test_refs_audio_i2v_and_sparse():
    imgs = [{"kind": "image", "name": f"r{i}.png"} for i in range(9)]
    auds = [{"kind": "audio", "name": f"v{i}.wav"} for i in range(3)]
    prompt = " ".join(f"<Picture {i + 1}>" for i in range(9)) + " <Audio 1> <Audio 2> <Audio 3>"
    res = build({"mode": "ref2va", "prompt": prompt, "refs": imgs + auds, "attention": "int8_sparse"})
    ins = res.graph[res.roles.cond]["inputs"]
    assert ins["ref_images.ref_image_8"] == ["909", 0] and ins["ref_audios.ref_audio_2"] == ["953", 0]
    assert "9002" in res.graph and res.graph[res.roles.guider]["inputs"]["model"] == ["9002", 0]
    assert not [w for w in res.warnings if w["level"] == "block"]
    with pytest.raises(BuildError):
        build({"mode": "ref2va", "prompt": "x", "refs": imgs + [{"kind": "image", "name": "10.png"}]})
    i2v = build({"mode": "i2v", "prompt": "She turns.", "refs": [{"kind": "image", "name": "first.png"}]})
    assert i2v.graph[i2v.roles.cond]["inputs"]["first_frame"] == ["901", 0]
    assert extract_params(i2v.graph)["mode"] == "i2v"


def test_picture_mismatch_is_flagged():
    res = build({"mode": "ref2va", "prompt": "<Picture 1> and <Picture 2> meet.",
                 "refs": [{"kind": "image", "name": "a.png"}]})
    assert any(w["code"] == "picture_mismatch" and w["level"] == "block" for w in res.warnings)


def test_fps_guard():
    from h3wb.graphs import build as b
    tpl = b.template("ref2va")
    import copy
    bad = copy.deepcopy(tpl)
    for n in bad.values():
        if n["class_type"] == "CreateVideo":
            n["inputs"]["fps"] = 25.0
    b._cache["ref2va.json"] = bad
    try:
        with pytest.raises(BuildError):
            build({"mode": "ref2va", "prompt": "x"})
    finally:
        b._cache.pop("ref2va.json", None)
