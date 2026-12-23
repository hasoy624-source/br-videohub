"""End-to-end job lifecycle against the built-in fake ComfyUI (no GPU)."""
from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

import pytest

from conftest import HDR, LOCAL, needs_ffmpeg

pytestmark = needs_ffmpeg


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    os.environ["H3WB_FAKE_SPEED"] = "12"
    from fastapi.testclient import TestClient

    from h3wb.app import create_app
    from h3wb.config import Paths, Settings
    from h3wb.context import Ctx

    data = tmp_path_factory.mktemp("demo") / "data"
    paths = Paths(data)
    paths.ensure()
    ctx = Ctx(paths, Settings(paths.settings, {"guard": {"enabled": False}}), demo=True)
    ctx.port = 8790
    app = create_app(ctx, web_dist=Path(__file__).parent / "fixtures" / "dist")
    client = TestClient(app, base_url="http://127.0.0.1:8790", client=LOCAL)
    client.__enter__()
    # wait for the fake ComfyUI connection
    for _ in range(100):
        if ctx.comfy and ctx.comfy.online:
            break
        time.sleep(0.1)
    assert ctx.comfy.online, "fake ComfyUI did not connect"
    png = data.parent / "ref.png"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x480", "-frames:v", "1", str(png)],
                   check=True, creationflags=0x08000000)
    r = client.post("/api/assets", files={"files": ("ref.png", png.read_bytes(), "image/png")}, headers=HDR)
    assert r.status_code == 200, r.text
    asset = r.json()["items"][0]
    yield client, ctx, asset
    client.__exit__(None, None, None)
    os.environ.pop("H3WB_FAKE_SPEED", None)


def _wait(client, jid, states, timeout=40):
    end = time.time() + timeout
    last = None
    while time.time() < end:
        last = client.get(f"/api/jobs/{jid}").json()
        if last["state"] in states:
            return last
        time.sleep(0.2)
    raise AssertionError(f"job {jid} stuck in {last and last['state']}")


def _spec(asset, prompt="<Picture 1> walks to the window.", **kw):
    return {"mode": "ref2va", "prompt": prompt, "seconds": 1.7, "steps": 6, "attention": "int8",
            "refs": [{"asset_id": asset["id"], "kind": "image"}], **kw}


def test_success_end_to_end(demo):
    client, ctx, asset = demo
    est = client.post("/api/estimate", json={"spec": _spec(asset)}, headers=HDR).json()
    assert est["ok"] and est["estimate"]["p50"] > 0 and est["estimate"]["derived"]["frames"] == 56
    r = client.post("/api/jobs", json={"spec": _spec(asset, seed=123), "seed_policy": "fixed"}, headers=HDR)
    assert r.status_code == 200, r.text
    jid = r.json()["jobs"][0]["id"]
    job = _wait(client, jid, ("succeeded", "failed", "lost", "cancelled"))
    assert job["state"] == "succeeded", job
    assert job["prompt_id"] and job["video"]
    assert len(job["step_times"]) == 6
    assert set(job["phases"]) >= {"prep", "load", "sample"}
    vid = job["output_video_id"]
    v = client.get(f"/api/videos/{vid}").json()
    assert v["params"]["seed"] == 123 and v["params"]["steps"] == 6 and v["params"]["attention"] == "int8"
    assert v["wb"]["job_id"] == jid
    assert v["job"]["started_at"] and v["job"]["finished_at"] and v["run_exact"] == 1
    assert v["fps"] == 24 and v["width"] == 864 and v["height"] == 480
    rng = client.get(f"/api/videos/{vid}/file", headers={"Range": "bytes=0-99"})
    assert rng.status_code == 206 and len(rng.content) == 100
    assert client.get(f"/api/videos/{vid}/poster.jpg").status_code == 200
    # the uploaded reference was content-addressed into input/workbench
    graph = client.get(f"/api/jobs/{jid}/graph").json()
    names = [n["inputs"]["image"] for n in graph.values() if n["class_type"] == "LoadImage"]
    assert names == [f"workbench/{asset['sha256'][:16]}.png"]


def test_cancel_running(demo):
    client, ctx, asset = demo
    jid = client.post("/api/jobs", json={"spec": _spec(asset, prompt="<Picture 1> waits. #fake:slow", steps=20)}, headers=HDR).json()["jobs"][0]["id"]
    _wait(client, jid, ("running",))
    time.sleep(0.3)
    r = client.post(f"/api/jobs/{jid}/cancel", json={}, headers=HDR)
    assert r.status_code == 200
    job = _wait(client, jid, ("cancelled", "failed", "succeeded"))
    assert job["state"] == "cancelled" and job["error"]["kind"] == "cancelled"


def test_oom_and_reject(demo):
    client, ctx, asset = demo
    j1 = client.post("/api/jobs", json={"spec": _spec(asset, prompt="<Picture 1> runs. #fake:oom@3")}, headers=HDR).json()["jobs"][0]["id"]
    job = _wait(client, j1, ("failed", "succeeded"))
    assert job["state"] == "failed" and job["error"]["kind"] == "oom_vram" and "显存" in job["error"]["title"]
    j2 = client.post("/api/jobs", json={"spec": _spec(asset, prompt="<Picture 1> runs. #fake:reject")}, headers=HDR).json()["jobs"][0]["id"]
    job = _wait(client, j2, ("failed", "succeeded"))
    assert job["state"] == "failed" and job["error"]["kind"] == "rejected"


def test_picture_mismatch_needs_force(demo):
    client, ctx, asset = demo
    r = client.post("/api/jobs", json={"spec": _spec(asset, prompt="<Picture 1> and <Picture 2> talk.")}, headers=HDR)
    assert r.status_code == 409 and r.json()["blocks"][0]["code"] == "picture_mismatch"


def test_queue_order_and_hold(demo):
    client, ctx, asset = demo
    client.post("/api/queue/pause", headers=HDR)
    ids = [client.post("/api/jobs", json={"spec": _spec(asset, prompt=f"<Picture 1> pose {i}.")}, headers=HDR).json()["jobs"][0]["id"] for i in range(3)]
    client.post("/api/queue/reorder", json={"ids": [ids[2], ids[0], ids[1]]}, headers=HDR)
    snap = client.get("/api/queue").json()
    order = [i["id"] for i in snap["items"] if i["id"] in ids]
    assert order == [ids[2], ids[0], ids[1]]
    assert snap["paused"] is True and snap["items"][0]["eta_start"] is not None
    client.patch(f"/api/jobs/{ids[0]}", json={"hold": True}, headers=HDR)
    for jid in ids:
        client.post(f"/api/jobs/{jid}/cancel", json={}, headers=HDR)
    client.post("/api/queue/resume", headers=HDR)
    states = {client.get(f"/api/jobs/{j}").json()["state"] for j in ids}
    assert states == {"cancelled"}


def test_reconcile_lost_requeued_recovered(demo):
    import asyncio
    import uuid
    client, ctx, asset = demo
    from h3wb.db import dumps, new_id, now_ms
    eng = ctx.engine
    client.post("/api/queue/pause", headers=HDR)

    def mk(state, attempt=0, prefix=None):
        jid = new_id("j")
        ctx.db.insert("jobs", {"id": jid, "title": "t", "mode": "ref2va", "spec_json": dumps(_spec(asset)), "state": state,
                               "position": 99.0, "attempt": attempt, "prompt_id": str(uuid.uuid4()), "created_at": now_ms(),
                               "output_prefix": prefix, "derived_json": dumps({"steps": 6}), "phase_map_json": dumps({}),
                               "updated_at": now_ms()})
        return jid
    a = mk("submitted")                 # POST never landed -> back to queue
    b = mk("running")                   # ComfyUI restarted mid-run -> lost
    # an output exists on disk for c (history wiped but the file is there) -> recovered
    done = ctx.db.one("SELECT output_prefix FROM jobs WHERE state='succeeded' ORDER BY finished_at DESC LIMIT 1")
    c = mk("running", prefix=done["output_prefix"])
    fut = asyncio.run_coroutine_threadsafe(eng.reconcile(), ctx.hub.loop)
    fut.result(30)
    assert client.get(f"/api/jobs/{a}").json()["state"] == "queued"
    assert client.get(f"/api/jobs/{b}").json()["state"] == "lost"
    assert client.get(f"/api/jobs/{c}").json()["state"] == "succeeded"
    client.post(f"/api/jobs/{a}/cancel", json={}, headers=HDR)
    client.post("/api/queue/resume", headers=HDR)


def test_lint_endpoint(demo):
    client, ctx, asset = demo
    r = client.post("/api/lint", json={"prompt": "<Picture 1> and <Picture 2>.", "seconds": 10, "n_images": 1}, headers=HDR).json()
    assert r["blocks"] and r["blocks"][0]["code"] == "picture_mismatch"
