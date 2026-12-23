"""Projects, series import (read-only on the real folder) and episode export."""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from conftest import HDR, LOCAL, make_clip, needs_ffmpeg

SERIES = Path(__file__).parent / "fixtures" / "series"
pytestmark = needs_ffmpeg


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    os.environ["H3WB_FAKE_SPEED"] = "20"
    from fastapi.testclient import TestClient

    from h3wb.app import create_app
    from h3wb.config import Paths, Settings
    from h3wb.context import Ctx

    data = tmp_path_factory.mktemp("proj") / "data"
    paths = Paths(data)
    paths.ensure()
    ctx = Ctx(paths, Settings(paths.settings, {"guard": {"enabled": False}}), demo=True)
    ctx.port = 8790
    client = TestClient(create_app(ctx, web_dist=Path(__file__).parent / "fixtures" / "dist"), base_url="http://127.0.0.1:8790", client=LOCAL)
    client.__enter__()
    yield client, ctx, data
    client.__exit__(None, None, None)
    os.environ.pop("H3WB_FAKE_SPEED", None)


@pytest.mark.skipif(not (SERIES / "上传清单.json").exists(), reason="series folder not present")
def test_series_scan_and_import_read_only(app):
    client, ctx, data = app
    before = {p: p.stat().st_mtime for p in SERIES.rglob("*") if p.is_file()}
    r = client.post("/api/projects/import/scan", json={"folder": str(SERIES)}, headers=HDR)
    assert r.status_code == 200, r.text
    plan = r.json()
    assert len(plan["episodes"]) == 10
    assert all(len(e["shots"]) == 6 for e in plan["episodes"])
    assert plan["missing_refs"] == []
    assert plan["episodes"][0]["shots"][0]["frames"] == 243
    r = client.post("/api/projects/import/apply", json={"folder": str(SERIES), "name": "测试导入"}, headers=HDR)
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    board = client.get(f"/api/projects/{pid}").json()
    assert len(board["episodes"]) == 10 and len(board["episodes"][0]["shots"]) == 6
    shot = board["episodes"][0]["shots"][0]
    assert shot["code"] == "EP01-1" and shot["prompt"].startswith("subject_definitions:") and len(shot["refs"]) == 3
    # assets were copied into the workbench store, the source folder is untouched
    assert all(Path(ctx.assets.path_of(r["asset"])).is_relative_to(data) for r in shot["refs"])
    after = {p: p.stat().st_mtime for p in SERIES.rglob("*") if p.is_file()}
    assert after == before


def test_project_crud_pick_and_export(app):
    client, ctx, data = app
    p = client.post("/api/projects", json={"name": "导出测试"}, headers=HDR).json()
    ep = client.post(f"/api/projects/{p['id']}/episodes", json={"title": "第1集", "number": 1}, headers=HDR).json()
    clips = []
    for i, cut in enumerate((None, 0.6)):
        c = make_clip(data / "clips" / f"c{i}.mp4", seconds=1.2, cut_at=cut)
        v = ctx.library.register(c, "scan")
        clips.append(v)
        s = client.post(f"/api/projects/{p['id']}/shots", json={"episode_id": ep["id"], "title": f"片段{i + 1}", "prompt": "x", "seconds": 1.2}, headers=HDR).json()
        client.post(f"/api/shots/{s['id']}/pick", json={"video_id": v["id"]}, headers=HDR)
    plan = client.get(f"/api/episodes/{ep['id']}/assemble").json()
    assert len(plan["items"]) == 2 and plan["copy_ok"] is True and not plan["missing"]
    for mode in ("copy", "reencode"):
        x = client.post("/api/exports", json={"episode_id": ep["id"], "mode": mode}, headers=HDR).json()
        for _ in range(150):
            row = ctx.db.one("SELECT * FROM exports WHERE id=?", (x["id"],))
            if row["state"] in ("done", "failed"):
                break
            time.sleep(0.2)
        assert row["state"] == "done", row.get("error")
        out = Path(row["out_path"])
        assert out.exists() and out.is_relative_to(data)
        assert abs((row["duration"] or 0) - 2.4) < 0.3
    board = client.get(f"/api/projects/{p['id']}").json()
    assert board["stats"]["picked"] == 2
    lst = client.get("/api/projects").json()["items"]
    assert any(x["id"] == p["id"] and x["picked"] == 2 and x["shots"] == 2 for x in lst)


def test_fs_list_local_only(app):
    client, ctx, data = app
    r = client.get("/api/fs/list", params={"path": str(data)})
    assert r.status_code == 200 and "dirs" in r.json()
