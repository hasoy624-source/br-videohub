"""Cloud-machine plumbing that needs no network: connection commands, keys, ssh arguments, the v2 migration."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from h3wb.remote.ssh import Link, SshError, Target, check_key, classify, install_key, parse_command

KEYGEN = shutil.which("ssh-keygen") or r"C:\Windows\System32\OpenSSH\ssh-keygen.exe"
needs_keygen = pytest.mark.skipif(not Path(KEYGEN).exists(), reason="ssh-keygen not found")


# ---- connection commands ---------------------------------------------------------------------------------
@pytest.mark.parametrize("text,host,port,user", [
    ("ssh -i id_rsa -p 42390 root@compute.example.org", "compute.example.org", 42390, "root"),
    ("ssh root@compute.example.org -p 42390", "compute.example.org", 42390, "root"),
    ("ssh -p 2222 ubuntu@10.1.2.3", "10.1.2.3", 2222, "ubuntu"),
    ("root@region-1.autodl.com:31234", "region-1.autodl.com", 31234, "root"),
    ("ssh -l admin -p 22 gpu.example.com", "gpu.example.com", 22, "admin"),
    # the ssh config block BitaHub shows (with the placeholder IdentityFile line)
    ("Host compute.example.org\n  Port 42390\n  User root\n  PreferredAuthentications publickey\n"
     "  # 如果采用密钥对连接，请将私钥文件路径换成本地实际路径\n  IdentityFile */.ssh/id _rsa",
     "compute.example.org", 42390, "root"),
    ("Host gpu\n  HostName 1.2.3.4\n  Port 2200\n  User me", "1.2.3.4", 2200, "me"),
])
def test_parse_command(text, host, port, user):
    t = parse_command(text)
    assert (t.host, t.port, t.user) == (host, port, user)


@pytest.mark.parametrize("text", ["", "   ", "ssh", "ssh -p 99999 root@a.com", "root@bad_host!:22",
                                  "ssh root@$(whoami).com"])
def test_parse_command_rejects(text):
    with pytest.raises(ValueError):
        parse_command(text)


def test_shell_metacharacters_never_reach_the_target():
    # a pasted command with shell junk glued to the address is refused rather than guessed at
    with pytest.raises(ValueError):
        parse_command("ssh -p 42390 root@compute.example.org; rm -rf /")
    # junk elsewhere is ignored: only a clean user@host and port are kept
    t = parse_command("ssh -p 42390 root@compute.example.org && echo $(id)")
    assert (t.host, t.port, t.user) == ("compute.example.org", 42390, "root")


# ---- ssh arguments: key auth only, our own known_hosts, no user config ----------------------------------------
def test_link_args_key_only(tmp_path):
    link = Link(Target("compute.example.org", 42390, "root"), tmp_path / "k.key", tmp_path / "ssh")
    a = link.args(command="echo hi")
    joined = " ".join(a)
    assert a[1:3] == ["-F", "none"]
    assert "PreferredAuthentications=publickey" in joined and "IdentitiesOnly=yes" in joined
    assert "BatchMode=yes" in joined                         # never prompts (so never asks for a password)
    assert "password" not in joined.lower().replace("preferredauthentications=publickey", "")
    assert f"UserKnownHostsFile={(tmp_path / 'ssh' / 'known_hosts').as_posix()}" in joined
    # the destination comes right after the options, the remote command last (ssh reads the first plain word as the host)
    assert a[-2] == "root@compute.example.org" and a[-1] == "echo hi"
    assert ["-p", "42390"] == a[3:5]
    t = link.args("-L", "127.0.0.1:18188:127.0.0.1:8188", "-o", "ExitOnForwardFailure=yes", command="while :; do sleep 5; done")
    assert t.index("-L") < t.index("root@compute.example.org") < t.index("while :; do sleep 5; done")


SSH_EXE = shutil.which("ssh") or r"C:\Windows\System32\OpenSSH\ssh.exe"


@pytest.mark.skipif(not Path(SSH_EXE).exists(), reason="ssh not found")
def test_ssh_itself_reads_our_arguments(tmp_path):
    """`ssh -G` parses the command line and prints the resulting settings without connecting: this is what
    caught the "hostname contains invalid characters" bug (a remote command placed before user@host)."""
    link = Link(Target("compute.example.org", 42319, "root"), tmp_path / "k.key", tmp_path / "ssh")

    def settings(args: list[str]) -> dict[str, list[str]]:
        cp = subprocess.run([args[0], "-G"] + args[1:], capture_output=True, timeout=20, creationflags=0x08000000)
        assert cp.returncode == 0, cp.stderr.decode("utf-8", "replace")
        out: dict[str, list[str]] = {}
        for ln in cp.stdout.decode("utf-8", "replace").splitlines():
            k, _, v = ln.partition(" ")
            out.setdefault(k.lower(), []).append(v)
        return out

    s = settings(link.args(command="bash -s"))
    assert s["hostname"] == ["compute.example.org"] and s["port"] == ["42319"] and s["user"] == ["root"]
    assert s["batchmode"] == ["yes"] and s["preferredauthentications"] == ["publickey"] and s["identitiesonly"] == ["yes"]
    s = settings(link.args("-L", "127.0.0.1:18188:127.0.0.1:8188", "-o", "ExitOnForwardFailure=yes",
                           command="while :; do nvidia-smi; sleep 5; done"))
    assert s["hostname"] == ["compute.example.org"] and s["exitonforwardfailure"] == ["yes"]
    assert any("18188" in v and "8188" in v for v in s.get("localforward", [])), s.get("localforward")


def test_forget_host(tmp_path):
    link = Link(Target("h.example.com", 42390, "root"), tmp_path / "k", tmp_path / "ssh")
    link.known_hosts.write_text("[h.example.com]:42390 ssh-ed25519 AAAA\nother.com ssh-ed25519 BBBB\n", encoding="utf-8")
    link.forget_host()
    assert link.known_hosts.read_text(encoding="utf-8") == "other.com ssh-ed25519 BBBB\n"


def test_classify_messages():
    assert classify("root@x: Permission denied (publickey).").kind == "auth"
    assert classify("@@@ WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED! @@@").kind == "hostkey"
    assert classify("ssh: connect to host x port 42390: Connection refused").kind == "network"
    assert classify("ssh: Could not resolve hostname x: No such host is known.").kind == "network"
    assert isinstance(classify("weird"), SshError)
    # a gateway hanging up early: still "network", and ssh's own last line is kept for the report
    e = classify("kex_exchange_identification: read: Connection reset by peer\r\nConnection reset by 1.2.3.4 port 42319")
    assert e.kind == "network" and "ssh：" in str(e) and "port 42319" in str(e)


# ---- private keys ----------------------------------------------------------------------------------------------------
def _keygen(path: Path, kind: str = "ed25519", passphrase: str = "", pem: bool = False) -> bytes:
    args = [KEYGEN, "-q", "-t", kind, "-N", passphrase, "-f", str(path), "-C", "test"]
    if kind == "rsa":
        args += ["-b", "2048"]
    if pem:
        args += ["-m", "PEM"]
    subprocess.run(args, check=True, capture_output=True, creationflags=0x08000000)
    return path.read_bytes()


@needs_keygen
def test_check_key_accepts_plain_keys(tmp_path):
    assert check_key(_keygen(tmp_path / "a")) == "OpenSSH"
    assert check_key(_keygen(tmp_path / "b", "rsa", pem=True)) == "RSA"


@needs_keygen
def test_check_key_rejects(tmp_path):
    with pytest.raises(ValueError, match="密码"):
        check_key(_keygen(tmp_path / "c", passphrase="secret-pass"))
    with pytest.raises(ValueError, match="公钥"):
        check_key((tmp_path / "c.pub").read_bytes())
    with pytest.raises(ValueError, match="ppk"):
        check_key(b"PuTTY-User-Key-File-3: ssh-ed25519\nEncryption: none\n")
    with pytest.raises(ValueError):
        check_key(b"hello")


@needs_keygen
def test_install_key_normalizes_and_locks(tmp_path):
    data = _keygen(tmp_path / "src")
    crlf = b"\xef\xbb\xbf" + data.replace(b"\n", b"\r\n")      # what Notepad would save
    dest = tmp_path / "ssh" / "cloud-1.key"
    assert install_key(crlf, dest) == "OpenSSH"
    assert dest.read_bytes() == data.replace(b"\r\n", b"\n")
    # installing again replaces the locked copy
    assert install_key(data, dest) == "OpenSSH"
    import os
    if os.name == "nt":
        out = subprocess.run(["icacls", str(dest)], capture_output=True, creationflags=0x08000000).stdout.decode("gbk", "replace")
        grants = [ln for ln in out.splitlines()[0:4] if ":" in ln and "(" in ln]
        assert len(grants) == 1, out                         # only the current user
        # ssh itself accepts the file: ask it for the public key
        cp = subprocess.run([KEYGEN, "-y", "-f", str(dest)], capture_output=True, creationflags=0x08000000)
        assert cp.returncode == 0, cp.stderr


# ---- migration v2 -------------------------------------------------------------------------------------------------------
def test_migration_v2_keeps_old_rows_local(tmp_path, monkeypatch):
    import h3wb.db as dbmod
    from h3wb.db.migrations import MIGRATIONS
    monkeypatch.setattr(dbmod, "MIGRATIONS", MIGRATIONS[:1])
    path = tmp_path / "old.db"
    old = dbmod.DB(path)
    old.x("INSERT INTO jobs(id, title, mode, spec_json, state, position, attempt, created_at, updated_at) "
          "VALUES('j_old', 't', 'ref2va', '{}', 'succeeded', 1, 0, 1, 1)")
    old.x("INSERT INTO comfy_uploads(sha256, comfy_name, uploaded_at) VALUES('abc', 'workbench/abc.png', 1)")
    assert old.val("PRAGMA user_version") == 1
    old.close()
    monkeypatch.setattr(dbmod, "MIGRATIONS", MIGRATIONS)
    new = dbmod.DB(path)
    assert new.val("PRAGMA user_version") == MIGRATIONS[-1][0]
    assert new.one("SELECT backend FROM jobs WHERE id='j_old'")["backend"] == "local"
    assert new.one("SELECT backend, comfy_name FROM comfy_uploads WHERE sha256='abc'") == {"backend": "local", "comfy_name": "workbench/abc.png"}
    # the same file may now be uploaded to a second machine
    new.x("INSERT INTO comfy_uploads(backend, sha256, comfy_name, uploaded_at) VALUES('bitahub-1', 'abc', 'workbench/abc.png', 2)")
    assert new.val("SELECT COUNT(*) FROM comfy_uploads WHERE sha256='abc'") == 2
    new.close()


def test_comfy_source_package_skips_heavy_folders(tmp_path):
    import io
    import tarfile
    from h3wb.remote.registry import comfy_source_package
    d = tmp_path / "ComfyUI"
    for rel, data in {"main.py": b"print(1)", "comfyui_version.py": b'__version__ = "0.41.0"', "comfy/sd.py": b"x",
                      "models/diffusion_models/big.safetensors": b"0" * 1000, "output/a.mp4": b"v",
                      "__pycache__/main.cpython-312.pyc": b"c", "custom_nodes/node/__init__.py": b"n",
                      "extra_model_paths.yaml": b"local: paths", "tests/test_x.py": b"t"}.items():
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    pkg, sid = comfy_source_package(d)
    names = set(tarfile.open(fileobj=io.BytesIO(pkg)).getnames())
    assert names == {"main.py", "comfyui_version.py", "comfy/sd.py"}
    assert comfy_source_package(d)[1] == sid
    (d / "comfy" / "sd.py").write_bytes(b"changed")
    assert comfy_source_package(d)[1] != sid                 # any code change means the cloud gets re-synced
