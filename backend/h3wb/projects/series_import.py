"""Import a script folder as project -> episodes -> shots.

Reads 上传清单.json ([{file, episode, clip, seconds, frames, refs}]) and 提示词\\*.txt. Reference images
are looked up by file name in the folder tree and in ComfyUI's input folder, and copied once into the
asset store. Existing takes are claimed by identical embedded prompt text or by the series output
prefix from 生成记录\\队列配置.json. Source folders are only read, never written.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from ..db import loads
from ..graphs.canvas import frames_for_seconds

EP_RE = re.compile(r"EP(\d+)[_\- ]*(?:片段|C|clip)?(\d+)", re.I)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def _role(name: str) -> str:
    if re.search(r"三视图|角色|人物|脸|face", name, re.I):
        return "character"
    if re.search(r"场景|内景|外景|scene|室|街|店", name, re.I):
        return "scene"
    if re.search(r"voice|声音|音色|\.wav$|\.mp3$", name, re.I):
        return "voice"
    return "prop"


def _find_manifest(folder: Path) -> Path | None:
    for name in ("上传清单.json", "manifest.json"):
        p = folder / name
        if p.exists():
            return p
    for p in folder.glob("*.json"):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, list) and data and isinstance(data[0], dict) and "file" in data[0]:
            return p
    return None


def _resolver(folder: Path, *inputs: Path):
    index: dict[str, Path] = {}
    seen: set[str] = set()
    for base in (folder, *inputs):
        key = str(base).lower()
        if key in seen:
            continue
        seen.add(key)
        if not base.exists():
            continue
        for p in base.rglob("*"):
            if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".wav", ".mp3", ".flac"):
                index.setdefault(p.name, p)
    return lambda name: index.get(name)


def scan(ctx, folder: str | Path) -> dict:
    folder = Path(folder)
    if not folder.is_dir():
        raise FileNotFoundError(f"找不到文件夹：{folder}")
    man_path = _find_manifest(folder)
    prompts_dir = folder / "提示词" if (folder / "提示词").is_dir() else folder
    # the series script read references from ComfyUI's input folder (copied there by hand); search it too
    resolve = _resolver(folder, Path(ctx.comfy_main) / "input", Path(ctx.settings.get("comfy", "main_dir")) / "input")
    entries: list[dict] = []
    warnings: list[str] = []
    if man_path:
        try:
            man = json.loads(man_path.read_text(encoding="utf-8"))
        except ValueError as e:
            raise ValueError(f"清单不是合法的 JSON：{e}")
        for it in man:
            entries.append({"file": it.get("file"), "episode": it.get("episode"), "clip": it.get("clip"),
                            "seconds": float(it.get("seconds") or 10), "refs": list(it.get("refs") or []),
                            "audio": list(it.get("audio") or [])})
    else:
        for p in sorted(prompts_dir.glob("*.txt")):
            m = EP_RE.search(p.stem)
            entries.append({"file": p.name, "episode": int(m.group(1)) if m else None, "clip": int(m.group(2)) if m else None,
                            "seconds": 10.0, "refs": [], "audio": []})
        warnings.append("没有找到 上传清单.json：按文件名逐个建片段，参考图需要之后在片段里补上")
    prefix = None
    qcfg = folder / "生成记录" / "队列配置.json"
    if qcfg.exists():
        try:
            prefix = json.loads(qcfg.read_text(encoding="utf-8")).get("prefix")
        except (OSError, ValueError):
            prefix = None
    vids = ctx.db.q("SELECT id, path, prompt_text, params_json FROM videos WHERE trashed_at IS NULL")
    by_prompt: dict[str, list[str]] = {}
    for v in vids:
        if v["prompt_text"]:
            by_prompt.setdefault(_norm(v["prompt_text"]), []).append(v["id"])
    episodes: dict[int | None, dict] = {}
    missing: set[str] = set()
    total_s = 0.0
    for e in entries:
        p = prompts_dir / (e["file"] or "")
        text = p.read_text(encoding="utf-8").strip() if p.exists() else ""
        if not p.exists():
            warnings.append(f"找不到提示词文件：{e['file']}")
        refs = []
        for name in e["refs"]:
            path = resolve(name)
            refs.append({"name": name, "path": str(path) if path else None, "found": bool(path), "kind": "image"})
            if not path:
                missing.add(name)
        for name in e["audio"]:
            path = resolve(name)
            refs.append({"name": name, "path": str(path) if path else None, "found": bool(path), "kind": "audio"})
            if not path:
                missing.add(name)
        takes = list(by_prompt.get(_norm(text), [])) if text else []
        if prefix and e.get("episode") is not None and e.get("clip") is not None:
            arm = f"EP{int(e['episode']):02d}_C{int(e['clip'])}"
            for v in vids:
                params = loads(v["params_json"], {}) or {}
                if (params.get("prefix") or "") == f"{prefix}/{arm}" and v["id"] not in takes:
                    takes.append(v["id"])
        ep = e.get("episode")
        if ep not in episodes:
            episodes[ep] = {"number": ep, "title": f"第{ep}集" if ep is not None else "未分集", "shots": []}
        clip = e.get("clip")
        code = f"EP{int(ep):02d}-{int(clip)}" if ep is not None and clip is not None else Path(e["file"] or "x").stem
        episodes[ep]["shots"].append({
            "code": code, "title": f"片段{clip}" if clip is not None else Path(e["file"] or "").stem, "file": e["file"],
            "path": str(p), "seconds": e["seconds"], "frames": frames_for_seconds(e["seconds"]), "refs": refs,
            "words": len(re.sub(r"<d>.*?</d>", "", text, flags=re.S).split()), "chars": len(text), "takes": takes,
            "ok": bool(text),
        })
        total_s += e["seconds"]
    eps = sorted(episodes.values(), key=lambda x: (x["number"] is None, x["number"] or 0))
    return {"folder": str(folder), "name": folder.name, "manifest": str(man_path) if man_path else None,
            "episodes": eps, "total_shots": sum(len(x["shots"]) for x in eps), "total_seconds": total_s,
            "missing_refs": sorted(missing), "existing_takes": sum(len(s["takes"]) for x in eps for s in x["shots"]),
            "warnings": warnings}


def apply(ctx, folder: str | Path, name: str | None = None) -> dict:
    plan = scan(ctx, folder)
    projects = ctx.projects
    proj = projects.create(name or plan["name"], description=f"从剧本文件夹导入：{plan['folder']}", source_dir=plan["folder"])
    pid = proj["id"]
    asset_cache: dict[str, str] = {}
    for ep in plan["episodes"]:
        e = projects.add_episode(pid, ep["title"], ep["number"]) if ep["number"] is not None else None
        for s in ep["shots"]:
            if not s["ok"]:
                continue
            refs = []
            for r in s["refs"]:
                if not r["found"]:
                    continue
                aid = asset_cache.get(r["path"])
                if not aid:
                    a = ctx.assets.import_path(r["path"], pid, _role(r["name"]))
                    aid = a["id"]
                    asset_cache[r["path"]] = aid
                refs.append({"asset_id": aid, "kind": r["kind"]})
            text = Path(s["path"]).read_text(encoding="utf-8").strip()
            shot = projects.add_shot(pid, e["id"] if e else None, code=s["code"], title=s["title"], prompt=text,
                                     seconds=s["seconds"], mode="ref2va" if refs else "ref2va", refs=refs, source_path=s["path"])
            for vid in s["takes"]:
                ctx.db.x("UPDATE videos SET project_id=?, episode_id=?, shot_id=? WHERE id=?", (pid, e["id"] if e else None, shot["id"], vid))
    return projects.get(pid)
