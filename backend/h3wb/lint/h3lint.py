"""Prompt checks for the composer, built on the skill's check_ref2va.check (vendored copy).

Returns Chinese messages; the original English text stays in ``detail``. Never blocks a job except
for the two mistakes that already cost real runs (picture count, timeline vs clip length), which
the composer shows as strong warnings with a "continue anyway" option.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from . import check_ref2va as ck
from ..graphs.canvas import frames_for_seconds

SECTIONS = ck.SECTIONS
SKILL_PATH = Path(__file__).with_name("check_ref2va.upstream.py")

_TR: list[tuple[str, str]] = [
    (r"^sections found .* expected", "六段结构不完整或顺序不对（subject_definitions → summary → retention_analysis → detailed_description → overall_soundscape → non_diegetic_music）"),
    (r"^non-English characters outside <d>", "<d> 以外出现了中文：官方格式要求只在台词里用中文"),
    (r"^unbalanced <d> tags", "<d> 和 </d> 数量对不上"),
    (r"^definition line does not start with a label", "subject_definitions 里有一行不是以 <Subject N>/<Picture N> 开头"),
    (r"^no <Subject N> defined", "没有定义任何 <Subject N>"),
    (r"^Picture numbers not contiguous", "Picture 编号不连续（要按上传顺序从 1 开始）"),
    (r"^summary must begin with \[task type\]", "summary 要以 [任务类型] 开头"),
    (r"^summary must be one paragraph", "summary 只能是一段"),
    (r"^detailed_description must contain \[Shot 1\]", "detailed_description 里没有 [Shot 1]"),
    (r"^style opening before \[Shot 1\]", "[Shot 1] 前面的风格描述应为 1–2 句"),
    (r"must start \"At MM:SS.mmm, the camera cuts to", "镜头要以「At MM:SS.mmm, the camera cuts to …」开头"),
    (r"^last cut at ([0-9.]+) s is not inside duration ([0-9.]+) s", "最后一个切点 {0} 秒超出了时长 {1} 秒"),
    (r"^last shot is shorter than 1 s", "最后一个镜头不到 1 秒"),
    (r"^clip length outside the trained range", "时长超出训练范围（约 5.2–15.1 秒）"),
    (r"^\[Shot (\d+)\] lasts ([0-9.]+) s \(shots under 1 s", "镜头 {0} 只有 {1} 秒（不到 1 秒的镜头本机没测过）"),
    (r"^detailed_description is (\d+) words", "detailed_description 有 {0} 词（通常 350–500）"),
    (r"^negation \(unreliable", "否定句在本机测试里不可靠，尽量改成正面描述"),
    (r"^emotion label '([^']+)'", "情绪标签「{0}」会让脸变平：改写成带时间点的可见面部动作"),
    (r"^moving wipers in the picture", "画面里写了雨刷：测试中会挡住人脸，放在声音里或主体后面"),
    (r"^\[Shot (\d+)\] beat time ([0-9.]+) s lies outside this shot", "镜头 {0} 的动作时间点 {1} 秒不在这个镜头的时间范围内"),
    (r"^\[Shot (\d+)\] has dialogue but lasts ([0-9.]+) s", "镜头 {0} 有台词但只有 {1} 秒（实测台词会晚 1–2 秒开始，给约 3 秒）"),
    (r"^\[Shot (\d+)\] facial beats in a shot with a push", "镜头 {0} 在推/拉/摇镜里写了表情：推镜会让脸变平，把表情放在固定或手持镜头里"),
    (r"^\[Shot (\d+)\] camera move with a written stop time", "镜头 {0} 给运镜写了停止时间：实测会多走 1–2.4 秒，提前 1–2 秒写或让它走到镜头结束"),
    (r"^\[Shot (\d+)\] dolly zoom", "镜头 {0} 用了希区柯克变焦：实测会变成普通推镜"),
    (r"^dialogue without a speaker ID", "有台词前面没有说话人 ID"),
    (r"^<d> must end with a sentence-final mark", "台词要以句号/问号/叹号结尾"),
    (r"^<d> must start with \[Language\]", "台词要以 [Chinese] 这样的语言标记开头"),
    (r"^speaker IDs by first vocal event", "说话人 ID 要按首次开口顺序从 S1 编号"),
    (r"^Subject (\d+) is never used", "Subject {0} 定义了但没在镜头里用到"),
    (r"^summary is long", "summary 偏长"),
    (r"^abstract mood word in non_diegetic_music", "配乐描述里有抽象情绪词，写具体乐器/节奏更稳"),
    (r"^overall_soundscape should be 1-4 sentences", "overall_soundscape 应为 1–4 句"),
    (r"^dialogue repeated in overall_soundscape", "overall_soundscape 里重复写了台词"),
    (r"^no retention line for", "缺少 retention_analysis 行"),
    (r"^retention line not in the official shape", "retention_analysis 有一行不符合官方格式"),
]


def _zh(msg: str) -> str:
    for pat, tpl in _TR:
        m = re.search(pat, msg)
        if m:
            try:
                return tpl.format(*m.groups())
            except (IndexError, KeyError):
                return tpl
    return msg


def is_six_section(prompt: str) -> bool:
    return bool(re.search(r"(?m)^subject_definitions:", prompt or "")) and bool(re.search(r"(?m)^detailed_description:", prompt or ""))


def lint(prompt: str, seconds: float | None = None, n_images: int | None = None, n_audio: int | None = None) -> dict:
    text = prompt or ""
    out: dict = {"format": "free", "errors": [], "warnings": [], "blocks": [], "info": {}, "timeline": None}
    pics = sorted({int(x) for x in re.findall(r"<Picture (\d+)>", text)})
    auds = sorted({int(x) for x in re.findall(r"<Audio (\d+)>", text)})
    out["info"]["pictures"] = pics
    out["info"]["audio"] = auds
    if n_images is not None and pics and pics != list(range(1, n_images + 1)):
        out["blocks"].append({"code": "picture_mismatch",
                              "text": f"提示词里写了 {len(pics)} 张图（图{'、图'.join(map(str, pics))}），但参考托盘里有 {n_images} 张。"})
    if n_audio is not None and auds and auds != list(range(1, n_audio + 1)):
        out["blocks"].append({"code": "audio_mismatch", "text": f"提示词里写了 {len(auds)} 段音频，但托盘里有 {n_audio} 段。"})
    if not is_six_section(text):
        # free-form (T2V/I2V or casual): only the timeline-vs-length check
        times = [int(m.group(1)) * 60 + float(m.group(2)) for m in re.finditer(r"\bAt (\d\d):(\d\d(?:\.\d+)?)", text)]
        if seconds and times and max(times) >= seconds:
            out["blocks"].append({"code": "timeline", "text": f"提示词里的时间写到了 {max(times):.1f} 秒，超过了时长 {seconds:g} 秒。"})
        return out
    out["format"] = "ref2va"
    errs, warns, info = ck.check(text, seconds)
    out["errors"] = [{"text": _zh(e), "detail": e} for e in errs]
    out["warnings"] = [{"text": _zh(w), "detail": w} for w in warns]
    out["info"].update({k: v for k, v in info.items() if k in ("subjects", "pictures_to_upload", "task_types", "shots",
                                                               "cut_times", "shot_lengths", "detailed_words", "speakers",
                                                               "dialogue_lines", "music", "nearest_clip_length")})
    cuts = info.get("cut_times") or []
    if seconds:
        frames = frames_for_seconds(seconds)
        if cuts and cuts[-1] >= seconds:
            out["blocks"].append({"code": "timeline",
                                  "text": f"提示词的最后一个切点在 {cuts[-1]:.1f} 秒，但时长只有 {seconds:g} 秒（{frames} 帧）。上次 294 帧对 243 帧的提示词就出过这个问题。"})
        shots = []
        bounds = [0.0] + list(cuts) + [seconds]
        for i in range(len(bounds) - 1):
            shots.append({"n": i + 1, "start": round(bounds[i], 3), "end": round(bounds[i + 1], 3)})
        out["timeline"] = {"seconds": seconds, "frames": frames, "shots": shots,
                           "dialogue": info.get("dialogue_lines") or []}
    return out


def vendored_matches_skill() -> bool | None:
    """True if the vendored copy equals the skill's current script (None if the skill is not reachable)."""
    try:
        if not SKILL_PATH.exists():
            return None
        skill = hashlib.sha256(SKILL_PATH.read_bytes()).hexdigest()
    except OSError:
        return None
    here = Path(__file__).with_name("check_ref2va.py").read_text(encoding="utf-8")
    m = re.search(r"sha256 ([0-9a-f]{64})", here)
    return bool(m and m.group(1) == skill)
