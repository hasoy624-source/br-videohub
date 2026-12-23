"""The workbench's own picture of a video model, built from what a vendor's model list says.

A model has one or more routes (线路). A route fixes the resolution, the lengths on sale and their price, so
"which route, how much" is always answered from the live list, never from numbers written in this program.

Shape (plain dicts: stored as JSON, sent to the page as they are):
  model: provider code name title note tags family intro billing price_label price_from durations resolutions
         ratios max_images max_videos max_audios needs prompt_limit routes position
  route: id name resolution default per_second prices{seconds: credits} max_images max_videos max_audios
billing: clip = one price per clip · second = per second of output · input = per second of the uploaded media
"""
from __future__ import annotations

import math
import re

RATIOS = ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9"]
RES_ORDER = ["360p", "480p", "540p", "720p", "1080p", "1440p", "2k", "4k"]
PROMPT_LIMIT = 20000

# family name, pattern on the vendor's model name; the first hit wins (order = order in the picker)
FAMILIES: list[tuple[str, str]] = [
    ("Seedance 2.6", r"seedance\s*2\.6"),
    ("Seedance 2.5", r"seedance\s*2\.5"),
    ("Seedance 2.0", r"seedance\s*2(?:\.0)?(?!\.\d)"),
    ("MiniMax H3", r"minimax|海螺|\bh3\b"),
    ("可灵", r"可灵|kling"),
    ("HappyWan", r"happywan|wan\s*\d|万相"),
    ("Gemini Omni", r"gemini|veo"),
    ("Muse", r"\bmuse"),
    ("Magi", r"\bmagi"),
    ("PixVerse", r"pixverse"),
    ("Vidu", r"\bvidu"),
    ("Sora", r"\bsora"),
    ("小工具", r"换脸|口播|lipsync|face.?swap|数字人"),
]

_TAGS: list[tuple[str, str]] = [
    ("官方渠道", r"官方渠道|官渠|官方原版"),
    ("自动换线", r"多条?线路自动切换"),
    ("特价", r"特价|特惠|限时"),
    ("支持真人", r"支持真人|原生支持人脸|原生过脸|支持人脸参考"),
]


def family_of(name: str) -> str:
    for label, pat in FAMILIES:
        if re.search(pat, name, re.I):
            return label
    return "其他"


def _balanced_note(name: str) -> tuple[str, str]:
    """Split trailing （…） / (…) remarks off a name. Vendors mix full-width and half-width brackets."""
    notes = []
    s = name.strip()
    while True:
        m = re.search(r"\s*[（(]([^（）()]*)[）)]\s*[·.]?\s*$", s)
        if not m or not s[:m.start()].strip():
            break
        notes.insert(0, m.group(1).strip())
        s = s[:m.start()].rstrip(" ·-—")
    return s, " · ".join(n for n in notes if n)


def clean_name(name: str) -> tuple[str, str, list[str]]:
    """(short title, remark, tags) from a vendor name such as 'SeeDance2.5全参720P按秒（多线路自动切换）'."""
    tags = [t for t, pat in _TAGS if re.search(pat, name)]
    price_words = r"(?:特价版?|特惠)?\s*[\d.]+\s*积分/(?:条|秒)"
    title, note = _balanced_note(re.sub(r"\s*[-—]\s*官方渠道", "", name))
    title = re.sub(price_words, "", title)
    title = re.sub(r"(?i)see?dance\s*(?=\d)", "Seedance ", title)
    title = re.sub(r"(Seedance \d\.\d)(?=[^\s.\d])", r"\1 ", title)
    title = re.sub(r"(?i)minimax\s*h3", "MiniMax H3", title)
    title = re.sub(r"\s*#\w+\s*$", "", title)
    title = re.sub(r"(?<=[A-Za-z])(?=[\u4e00-\u9fff])", " ", title)
    title = re.sub(r"\s{2,}", " ", title).strip(" -·")
    note = re.sub(r"多条?线路自动切换", "", re.sub(price_words, "", note)).strip(" ·，,")
    return title or name.strip(), note, tags


def clean_route(name: str) -> str:
    return re.sub(r"\s{2,}", " ", re.sub(r"\s*[（(]?#\w+[）)]?\s*", " ", name)).strip()


def res_key(value: str | None) -> str | None:
    if not value:
        return None
    m = re.search(r"(360|480|540|720|1080|1440|2160)\s*p", str(value), re.I) or re.search(r"\b([248])\s*k\b", str(value), re.I)
    if not m:
        return str(value).strip().lower() or None
    v = m.group(1)
    if v == "2160":
        return "4k"
    return f"{v}k" if len(v) == 1 else f"{v}p"


def resolution_list(values) -> list[str]:
    if not isinstance(values, (list, tuple)):
        values = [values]
    return list(dict.fromkeys(q for q in map(res_key, values) if q))


def route_sizes(model, route):
    if "resolutions" in route:
        return route["resolutions"]
    return [route["resolution"]] if route.get("resolution") else model["resolutions"]


def _count(text: str, *words: str) -> int | None:
    found = [int(m.group(1)) for w in words for m in re.finditer(rf"(\d+)\s*(?:张|段|个|条)?\s*{w}", text)]
    return max(found) if found else None


def route_limits(name: str) -> dict:
    """What a route name promises ('30图10音频' = no reference video on this line). Nothing said: no limits."""
    i, v, a = _count(name, "参考图", "图"), _count(name, "参考视频", "视频"), _count(name, "参考音频", "音频", "音")
    if i is None and v is None and a is None:
        return {}
    return {"max_images": i or 0, "max_videos": v or 0, "max_audios": a or 0}


def _seconds(key: str) -> int | None:
    m = re.fullmatch(r"\s*(\d+)(?:\.0+)?\s*s?\s*", str(key))
    return int(m.group(1)) if m else None


def _num(x) -> float | None:
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _round(x: float) -> float:
    return round(x + 1e-9, 4)


def make_route(cid, name: str, resolution: str | None, default: bool, per_second, prices: dict, durations: list[int]) -> dict:
    table: dict[int, float] = {}
    flat = None
    for k, v in (prices or {}).items():
        p = _num(v)
        if p is None:
            continue
        s = _seconds(k)
        if s is not None:
            table[s] = _round(p)
        else:
            flat = p                       # 'per_sec' / 'per'
    per = _num(per_second) or None
    if per is None and flat is not None and not table:
        per = flat
    if per and not table and durations:
        table = {d: _round(per * d) for d in durations}
    if per is None and len(table) > 1:     # a table that is simply N x a rate
        rates = [p / s for s, p in table.items() if s]
        if rates and max(rates) - min(rates) <= 0.012:
            per = round(sum(rates) / len(rates), 2)
    # A route label is not a resolution: infer only an unambiguous quality token.
    hints = re.findall(r"(?<!\d)(?:(?:360|480|540|720|1080|1440|2160)\s*p|[248]\s*k)(?![a-z0-9])", name, re.I)
    fixed = res_key(resolution) or (res_key(hints[0]) if len(hints) == 1 else None)
    return {"id": None if cid in (None, "") else str(cid), "name": clean_route(name or ""), "resolution": fixed,
            "default": bool(default), "per_second": per, "prices": {str(s): table[s] for s in sorted(table)}, **route_limits(name or "")}


def make_model(provider: str, code: str, name: str, routes: list[dict], intro: str = "", limits: tuple[int, int, int] | None = None,
               resolutions: list[str] | None = None, ratios: list[str] | None = None, position: int = 0) -> dict:
    title, note, tags = clean_name(name)
    text = f"{name}\n{intro}"
    fam = family_of(name)
    res = [size for r in routes for size in route_sizes({"resolutions": resolution_list(resolutions)}, r)]
    res = sorted(dict.fromkeys(res), key=lambda x: RES_ORDER.index(x) if x in RES_ORDER else 99)
    durs = sorted({int(s) for r in routes for s in r["prices"]})
    if limits is None:
        ls = [route_limits(name)] + [r for r in routes if "max_images" in r]
        limits = tuple(max((x.get(k, 0) for x in ls), default=0) for k in ("max_images", "max_videos", "max_audios"))
    billing = "input" if not durs and any(r["per_second"] for r in routes) else "second" if any(r["per_second"] for r in routes) else "clip"
    needs: dict[str, int] = {}
    if re.search(r"换脸|face.?swap", text, re.I):
        needs = {"images": 1, "videos": 1}
    elif re.search(r"口播|lip.?sync|数字人", name, re.I):
        needs = {"images": 1, "audios": 1}
    elif re.search(r"参考视频[^，。；\n]{0,14}必填", intro):
        needs = {"videos": 1}
    inferred = not ratios
    if not ratios:
        said = [r for r in RATIOS if re.search(rf"(?<!\d){r}(?!\d)", intro.replace("：", ":"))]
        ratios = said if said else (["16:9", "9:16"] if fam == "Gemini Omni" else list(RATIOS))
    lim = re.search(r"提示词(?:上限)?[^\d\n]{0,12}(\d{4,6})\s*字", intro)
    rates = [r["per_second"] for r in routes if r["per_second"]]
    clips = [p for r in routes for p in r["prices"].values()]
    if billing == "clip":
        label, start = "条", min(clips) if clips else None
    else:
        label, start = "秒", min(rates) if rates else None
    for tag, pat in _TAGS:
        if tag not in tags and re.search(pat, intro):
            tags.append(tag)
    # what the reference video costs extra, when the vendor says output and input seconds are both billed
    adds_input = bool(re.search(r"计费秒数\s*[＝=]\s*参考视频", intro))
    return {"provider": provider, "code": code, "name": name.strip(), "title": title, "note": note, "tags": tags, "family": fam,
            "intro": intro.strip(), "billing": billing, "price_label": label, "price_from": start, "durations": durs, "resolutions": res,
            "ratios": ratios, "ratios_inferred": inferred, "max_images": int(limits[0] or 0), "max_videos": int(limits[1] or 0), "max_audios": int(limits[2] or 0),
            "needs": needs, "bills_input_video": adds_input, "prompt_limit": int(lim.group(1)) if lim else PROMPT_LIMIT,
            "routes": routes, "position": position}


# ---- choosing a route and a price ------------------------------------------------------------------------------
def routes_for(model: dict, resolution: str | None = None, seconds: int | None = None) -> list[dict]:
    """Routes that sell this resolution and length, best first: vendor default, then 推荐, then vendor order."""
    out = []
    for r in model["routes"]:
        if resolution and resolution not in route_sizes(model, r):
            continue
        if seconds is not None and r["prices"] and str(seconds) not in r["prices"]:
            continue
        out.append(r)
    return sorted(out, key=lambda r: (not r["default"], "推荐" not in r["name"]))


def pick_route(model: dict, channel: str | None, resolution: str | None, seconds: int | None) -> dict | None:
    fits = routes_for(model, resolution, seconds)
    if channel:
        for r in fits:
            if r["id"] == str(channel):
                return r
        return None
    return fits[0] if fits else None


def price(model: dict, route: dict, seconds: int | None, video_seconds: float = 0.0, audio_seconds: float = 0.0) -> dict:
    """{amount, exact, how}. ``exact`` is False when the vendor bills by the media we send (rounded up by them)."""
    per = route.get("per_second")
    if model["billing"] == "input":
        src = video_seconds if model["needs"].get("videos") else audio_seconds or video_seconds
        s = max(1, math.ceil(src - 0.001)) if src else None
        return {"amount": _round(per * s) if per and s else None, "exact": False,
                "how": f"按素材时长 {s} 秒 × {per:g}" if per and s else f"按素材时长计费，每秒 {per:g}" if per else ""}
    base = route["prices"].get(str(seconds)) if seconds is not None else None
    if base is None and per and seconds:
        base = _round(per * seconds)
    if base is None:
        return {"amount": None, "exact": False, "how": ""}
    if model.get("bills_input_video") and video_seconds and per:
        extra = math.ceil(video_seconds - 0.001)
        return {"amount": _round(base + per * extra), "exact": False, "how": f"（成片 {seconds} 秒 + 参考视频 {extra} 秒）× {per:g}"}
    return {"amount": base, "exact": True, "how": f"{seconds} 秒 × {per:g}" if per else "按条计价"}


def nearest_duration(model: dict, resolution: str | None, seconds: float) -> int | None:
    """The shortest length on sale that is not shorter than what was asked for (else the longest there is)."""
    opts = sorted({int(s) for r in routes_for(model, resolution) for s in r["prices"]})
    if not opts:
        return None
    return next((d for d in opts if d >= seconds - 0.001), opts[-1])
