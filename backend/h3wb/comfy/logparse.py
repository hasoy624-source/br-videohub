"""Parse ComfyUI-Manager's log files (user/comfyui_<port>.log, .prev.log, .prev2.log).

Each finished job leaves a timestamped "Prompt executed in ..." line, usually preceded by the final
tqdm line of the sampler ("100%|...| 20/20 [16:58<00:00, 51.88s/it]"). These give real run times for
videos made before the workbench existed, and calibration samples for the ETA model.
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

TS = re.compile(r"^\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d(?:\.\d+)?)\]\s?(.*)$")
EXEC = re.compile(r"Prompt executed in (?:(\d+):(\d\d):(\d\d)|([\d.]+) seconds)")
TQDM_DONE = re.compile(r"100%\|[^|]*\|\s*(\d+)/(\d+)\s*\[(?:(\d+):)?(\d+):(\d+)<[^,]*,\s*([\d.]+)\s*(s/it|it/s)")


def _ts(s: str) -> int:
    fmt = "%Y-%m-%d %H:%M:%S.%f" if "." in s else "%Y-%m-%d %H:%M:%S"
    return int(dt.datetime.strptime(s, fmt).timestamp() * 1000)


def parse_file(path: Path) -> list[dict]:
    runs: list[dict] = []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return runs
    last_tqdm: dict | None = None
    for raw in text.splitlines():
        # tqdm lines are written raw (no timestamp); two states joined by \r, the last one is final
        for part in raw.split("\r"):
            t = TQDM_DONE.search(part)
            if t:
                h = int(t.group(3) or 0)
                elapsed = h * 3600 + int(t.group(4)) * 60 + int(t.group(5))
                steps = int(t.group(2)) or 1
                # elapsed / steps is the true average; tqdm's printed rate is smoothed
                last_tqdm = {"steps": steps, "sampling_s": float(elapsed), "s_per_it": round(elapsed / steps, 3)}
        m = TS.match(raw)
        if not m:
            continue
        stamp, msg = m.group(1), m.group(2)
        e = EXEC.search(msg)
        if e:
            if e.group(4):
                secs = float(e.group(4))
            else:
                secs = int(e.group(1)) * 3600 + int(e.group(2)) * 60 + int(e.group(3))
            run = {"finished_at": _ts(stamp), "seconds": secs, "log_file": path.name}
            if last_tqdm:
                run.update(last_tqdm)
            runs.append(run)
            last_tqdm = None
    return runs


def log_files(main_dir: Path, port: int = 8188) -> list[Path]:
    base = Path(main_dir) / "user"
    out = []
    for name in (f"comfyui_{port}.prev2.log", f"comfyui_{port}.prev.log", f"comfyui_{port}.log"):
        p = base / name
        if p.exists():
            out.append(p)
    return out
