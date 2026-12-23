"""ffprobe / ffmpeg helpers (run in worker threads, low priority, no console windows)."""
from __future__ import annotations

import array
import json
import math
import os
import re
from pathlib import Path

from ..core.proc import run_tool, tool_path


class MediaError(RuntimeError):
    pass


def _fps(rate: str | None) -> float | None:
    if not rate or rate in ("0/0",):
        return None
    try:
        if "/" in rate:
            a, b = rate.split("/")
            return round(float(a) / float(b), 3) if float(b) else None
        return float(rate)
    except ValueError:
        return None


def probe(path: str | os.PathLike, timeout: float = 30) -> dict:
    cp = run_tool([tool_path("ffprobe"), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                  timeout=timeout)
    if cp.returncode != 0:
        raise MediaError(f"ffprobe 读取失败：{(cp.stderr or '').strip()[-200:]}")
    raw = json.loads(cp.stdout or "{}")
    fmt = raw.get("format", {})
    out: dict = {
        "container": fmt.get("format_name"),
        "container_long": fmt.get("format_long_name"),
        "duration": float(fmt["duration"]) if fmt.get("duration") else None,
        "size": int(fmt["size"]) if fmt.get("size") else None,
        "bitrate": int(fmt["bit_rate"]) if fmt.get("bit_rate") else None,
        "tags": fmt.get("tags") or {},
        "video": None,
        "audio": None,
    }
    for s in raw.get("streams", []):
        if s.get("codec_type") == "video" and out["video"] is None and s.get("disposition", {}).get("attached_pic") != 1:
            out["video"] = {
                "codec": s.get("codec_name"), "profile": s.get("profile"), "pix_fmt": s.get("pix_fmt"),
                "width": s.get("width"), "height": s.get("height"), "fps": _fps(s.get("r_frame_rate")),
                "frames": int(s["nb_frames"]) if str(s.get("nb_frames", "")).isdigit() else None,
                "bitrate": int(s["bit_rate"]) if s.get("bit_rate") else None,
                "duration": float(s["duration"]) if s.get("duration") else None,
            }
        elif s.get("codec_type") == "audio" and out["audio"] is None:
            out["audio"] = {
                "codec": s.get("codec_name"), "sample_rate": int(s["sample_rate"]) if s.get("sample_rate") else None,
                "channels": s.get("channels"), "bitrate": int(s["bit_rate"]) if s.get("bit_rate") else None,
                "duration": float(s["duration"]) if s.get("duration") else None,
            }
    v = out["video"] or {}
    if v and not v.get("frames") and out["duration"] and v.get("fps"):
        v["frames"] = int(round(out["duration"] * v["fps"]))
    return out


def embedded_json(tags: dict, key: str) -> dict | None:
    raw = tags.get(key) or tags.get(key.upper())
    if not raw:
        return None
    try:
        v = json.loads(raw)
        return v if isinstance(v, dict) else None
    except ValueError:
        return None


def poster(src: str | os.PathLike, dst: str | os.PathLike, at: float | None = None, width: int = 640,
           duration: float | None = None) -> Path:
    t = at if at is not None else min(1.0, (duration or 2) * 0.3)
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(".tmp.jpg")
    for ts in (t, 0):
        cp = run_tool([tool_path("ffmpeg"), "-y", "-v", "error", "-ss", f"{ts:.3f}", "-i", str(src), "-frames:v", "1",
                       "-vf", f"scale={width}:-2", "-q:v", "3", str(tmp)], timeout=60)
        if cp.returncode == 0 and tmp.exists() and tmp.stat().st_size > 0:
            os.replace(tmp, dst)
            return dst
    raise MediaError("生成封面失败")


def sprite(src: str | os.PathLike, dst: str | os.PathLike, duration: float, n: int = 20, cols: int = 10,
           width: int = 256) -> dict:
    """A grid of n evenly spaced frames for hover scrubbing."""
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    rows = math.ceil(n / cols)
    rate = max(0.05, n / max(0.5, duration))
    tmp = dst.with_suffix(".tmp.jpg")
    cp = run_tool([tool_path("ffmpeg"), "-y", "-v", "error", "-threads", "2", "-i", str(src), "-an", "-vf",
                   f"fps={rate:.5f},scale={width}:-2,tile={cols}x{rows}:padding=0", "-frames:v", "1", "-q:v", "5", str(tmp)],
                  timeout=180, priority="idle")
    if cp.returncode != 0 or not tmp.exists():
        raise MediaError("生成刷帧图失败")
    os.replace(tmp, dst)
    return {"cols": cols, "rows": rows, "n": n}


def peaks(src: str | os.PathLike, bins: int = 600, rate: int = 8000) -> list[float]:
    cp = run_tool([tool_path("ffmpeg"), "-v", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"],
                  timeout=180, priority="idle", binary=True)
    return _peaks_from_pcm(cp.stdout or b"", bins)


def _peaks_from_pcm(data: bytes, bins: int) -> list[float]:
    if not data:
        return []
    a = array.array("h")
    a.frombytes(data[: len(data) - (len(data) % 2)])
    n = len(a)
    if n == 0:
        return []
    step = max(1, n // bins)
    out = []
    for i in range(0, n, step):
        chunk = a[i:i + step]
        m = max(abs(min(chunk)), abs(max(chunk))) if chunk else 0
        out.append(round(m / 32768, 3))
    return out[:bins]


_PTS = re.compile(r"pts_time:([0-9.]+)")


def scene_cuts(src: str | os.PathLike, threshold: float = 0.3) -> list[float]:
    cp = run_tool([tool_path("ffmpeg"), "-v", "info", "-threads", "2", "-i", str(src), "-an", "-vf",
                   f"scale=192:-2,select='gt(scene\\,{threshold})',showinfo", "-f", "null", "-"],
                  timeout=240, priority="idle")
    times = sorted({round(float(m.group(1)), 3) for m in _PTS.finditer(cp.stderr or "")})
    return [t for t in times if t > 0.05]


_SIL_S = re.compile(r"silence_start:\s*(-?[0-9.]+)")
_SIL_E = re.compile(r"silence_end:\s*([0-9.]+)")


def speech_intervals(src: str | os.PathLike, duration: float, noise_db: int = -32, min_sil: float = 0.25) -> list[list[float]]:
    cp = run_tool([tool_path("ffmpeg"), "-v", "info", "-i", str(src), "-vn", "-af", f"silencedetect=noise={noise_db}dB:d={min_sil}",
                   "-f", "null", "-"], timeout=180, priority="idle")
    text = cp.stderr or ""
    starts = [max(0.0, float(x)) for x in _SIL_S.findall(text)]
    ends = [float(x) for x in _SIL_E.findall(text)]
    silences = []
    for i, s in enumerate(starts):
        e = ends[i] if i < len(ends) else duration
        silences.append((s, e))
    speech, cur = [], 0.0
    for s, e in silences:
        if s - cur > 0.15:
            speech.append([round(cur, 2), round(s, 2)])
        cur = max(cur, e)
    if duration - cur > 0.15:
        speech.append([round(cur, 2), round(duration, 2)])
    return speech


def frame_png(src: str | os.PathLike, t: float, dst: str | os.PathLike) -> Path:
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    cp = run_tool([tool_path("ffmpeg"), "-y", "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", str(src), "-frames:v", "1",
                   str(dst)], timeout=60)
    if cp.returncode != 0 or not dst.exists():
        raise MediaError("截帧失败")
    return dst


def image_size(path: str | os.PathLike) -> tuple[int, int] | None:
    try:
        p = probe(path, timeout=15)
    except MediaError:
        return None
    v = p.get("video") or {}
    if v.get("width") and v.get("height"):
        return int(v["width"]), int(v["height"])
    return None


def thumb(src: str | os.PathLike, dst: str | os.PathLike, width: int = 360) -> Path:
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    cp = run_tool([tool_path("ffmpeg"), "-y", "-v", "error", "-i", str(src), "-frames:v", "1", "-vf", f"scale='min({width},iw)':-2",
                   "-q:v", "4", str(dst)], timeout=60)
    if cp.returncode != 0 or not dst.exists():
        raise MediaError("生成缩略图失败")
    return dst
