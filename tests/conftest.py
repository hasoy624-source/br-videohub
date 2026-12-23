from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from h3wb.config import Paths, Settings  # noqa: E402

LOCAL = ("127.0.0.1", 50001)
REMOTE = ("192.0.2.20", 50002)
HDR = {"X-H3WB": "1"}


def has_ffmpeg() -> bool:
    from h3wb.core.proc import tool_path
    return bool(shutil.which(tool_path("ffmpeg")) or Path(tool_path("ffmpeg")).exists())


needs_ffmpeg = pytest.mark.skipif(not has_ffmpeg(), reason="ffmpeg not found")


@pytest.fixture()
def paths(tmp_path) -> Paths:
    p = Paths(tmp_path / "data")
    p.ensure()
    return p


@pytest.fixture()
def make_ctx(paths, monkeypatch):
    from h3wb.context import Ctx

    made = []

    def _make(demo: bool = False, settings_patch: dict | None = None, services: bool = False):
        s = Settings(paths.settings)
        if settings_patch:
            s.update(settings_patch)
        ctx = Ctx(paths, s, demo=demo)
        ctx.run_services = services
        ctx.port = 8777
        made.append(ctx)
        return ctx

    yield _make
    for c in made:
        try:
            c.db.close()
        except Exception:
            pass


@pytest.fixture()
def client_factory(make_ctx):
    from fastapi.testclient import TestClient

    from h3wb.app import create_app

    clients = []

    def _client(addr=LOCAL, ctx=None, base="http://127.0.0.1:8777", **kw):
        ctx = ctx or make_ctx(**kw)
        app = create_app(ctx, web_dist=ROOT / "tests" / "fixtures" / "dist")
        c = TestClient(app, base_url=base, client=addr)
        c.__enter__()
        clients.append(c)
        return c, ctx

    yield _client
    for c in clients:
        c.__exit__(None, None, None)


def make_clip(path: Path, seconds: float = 1.0, size: str = "864x480", tags: dict | None = None,
              fps: int = 24, cut_at: float | None = None, silence: tuple[float, float] | None = None) -> Path:
    """Tiny H.264 + AAC test clip (optionally with a hard cut and metadata tags)."""
    from h3wb.core.proc import tool_path
    path.parent.mkdir(parents=True, exist_ok=True)
    if cut_at:
        vf = (f"color=c=0x203040:s={size}:r={fps}:d={cut_at}[a];"
              f"color=c=0xe0d020:s={size}:r={fps}:d={seconds - cut_at}[b];[a][b]concat=n=2:v=1:a=0[v]")
        vin = ["-filter_complex", vf, "-map", "[v]"]
    else:
        vin = ["-f", "lavfi", "-i", f"testsrc2=s={size}:r={fps}:d={seconds}"]
    ain = ["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=32000:duration={seconds}"]
    cmd = [tool_path("ffmpeg"), "-y", "-v", "error"]
    if cut_at:
        cmd += ain + vin + ["-map", "0:a"]
    else:
        cmd += vin + ain
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast", "-c:a", "aac", "-shortest"]
    for k, v in (tags or {}).items():
        cmd += ["-metadata", f"{k}={v}"]
    cmd += ["-movflags", "+use_metadata_tags+faststart", str(path)]
    subprocess.run(cmd, check=True, capture_output=True, creationflags=0x08000000)
    return path
