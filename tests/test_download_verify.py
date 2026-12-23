"""Cloud downloads are compared with the cloud file's SHA-256 (2026-11-21: three videos arrived with a 16 KiB block
repeated over the real bytes, same size, so the old size check let them through and the picture broke up)."""
from __future__ import annotations

import asyncio
import hashlib
import subprocess

import pytest

from conftest import needs_ffmpeg
from h3wb.comfy.client import DownloadMismatch
from h3wb.fake_comfy.server import _damage
from h3wb.remote.registry import decode_errors, download_verified, sha256_file

GOOD = bytes(range(256)) * 400          # 100 KiB
WANT = hashlib.sha256(GOOD).hexdigest()


class TunnelStub:
    """Behaves like ComfyClient.download: writes what the tunnel delivered, refuses a copy whose hash differs."""

    def __init__(self, bad_first: int):
        self.bad_first = bad_first
        self.calls = 0

    async def download(self, name, sub, dest, kind="output", timeout=900.0, expect_sha256=None):
        self.calls += 1
        data = GOOD if self.calls > self.bad_first else _damage(GOOD)
        digest = hashlib.sha256(data).hexdigest()
        if expect_sha256 and digest != expect_sha256:
            raise DownloadMismatch("damaged")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        return len(data), digest


class LinkStub:
    def __init__(self, data: bytes):
        self.data = data
        self.calls = 0

    def fetch(self, remote_path, dest, timeout=900):
        self.calls += 1
        tmp = dest.with_name(dest.name + ".ssh.part")
        tmp.write_bytes(self.data)
        return tmp


def test_damage_keeps_the_size_but_changes_the_bytes():
    bad = _damage(GOOD)
    assert len(bad) == len(GOOD) and bad != GOOD


def test_a_damaged_copy_is_fetched_again(tmp_path):
    tunnel = TunnelStub(bad_first=1)
    res = asyncio.run(download_verified(tunnel, "a.mp4", "", tmp_path / "a.mp4", "output", WANT))
    assert res.verified and res.via == "tunnel" and res.attempts == 2 and res.damaged == 1
    assert sha256_file(tmp_path / "a.mp4") == WANT


def test_after_three_damaged_tunnel_copies_the_ssh_session_is_used(tmp_path):
    tunnel, link = TunnelStub(bad_first=99), LinkStub(GOOD)
    res = asyncio.run(download_verified(tunnel, "a.mp4", "", tmp_path / "a.mp4", "output", WANT, link,
                                        "/mnt/h3/ComfyUI/output/a.mp4"))
    assert res.verified and res.via == "ssh" and res.damaged == 3
    assert tunnel.calls == 3 and link.calls == 1
    assert sha256_file(tmp_path / "a.mp4") == WANT and not list(tmp_path.glob("*.part"))


def test_nothing_is_kept_when_no_copy_matches(tmp_path):
    tunnel, link = TunnelStub(bad_first=99), LinkStub(_damage(GOOD))
    with pytest.raises(DownloadMismatch):
        asyncio.run(download_verified(tunnel, "a.mp4", "", tmp_path / "a.mp4", "output", WANT, link, "/x/a.mp4"))
    assert not list(tmp_path.iterdir())


def test_without_a_ssh_session_it_gives_up_after_the_tunnel(tmp_path):
    tunnel = TunnelStub(bad_first=99)
    with pytest.raises(DownloadMismatch):
        asyncio.run(download_verified(tunnel, "a.mp4", "", tmp_path / "a.mp4", "output", WANT))
    assert tunnel.calls == 3


def test_without_a_cloud_checksum_the_copy_is_kept_but_unverified(tmp_path):
    res = asyncio.run(download_verified(TunnelStub(bad_first=0), "a.mp4", "", tmp_path / "a.mp4", "output", None))
    assert res.path.exists() and not res.verified and not res.clean


@needs_ffmpeg
def test_decode_check_sees_the_damage(tmp_path):
    from h3wb.core.proc import tool_path
    clip = tmp_path / "c.mp4"
    subprocess.run([tool_path("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x240:d=3:r=24",
                    "-f", "lavfi", "-i", "sine=d=3", "-c:v", "libx264", "-g", "250", "-c:a", "aac", "-shortest",
                    "-movflags", "+faststart", str(clip)], check=True, creationflags=0x08000000)
    assert decode_errors(clip) == 0
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(_damage(clip.read_bytes()))
    assert decode_errors(bad) > 0
