"""SSH link to a cloud machine, using Windows' own OpenSSH client (ssh.exe). Key auth only: the workbench
never types or stores a password.

- ``parse_command``: the provider's "connection command" (or an ssh config block) -> Target.
- ``install_key``: copy a private key into data\\ssh and lock its permissions (OpenSSH refuses keys other
  users can read; BitaHub's docs make the same point).
- ``Link``: builds ssh arguments with our own known_hosts/config files, runs remote commands, streams a
  script's output, and keeps a tunnel (local 127.0.0.1:L -> remote 127.0.0.1:R) that also streams GPU stats.
"""
from __future__ import annotations

import asyncio
import base64
import logging
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

log = logging.getLogger("h3wb.ssh")

CREATE_NO_WINDOW = 0x08000000
SSH = shutil.which("ssh") or r"C:\Windows\System32\OpenSSH\ssh.exe"
HOST_RE = re.compile(r"^[A-Za-z0-9.\-]{1,253}$")
USER_RE = re.compile(r"^[A-Za-z0-9._\-]{1,32}$")

# one line of GPU stats per 5 s, streamed by the tunnel session itself (Windows ssh has no ControlMaster)
GPU_LOOP = ("while :; do nvidia-smi --query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,"
            "power.draw --format=csv,noheader,nounits 2>/dev/null | head -n 1 | sed 's/^/GPU,/' || echo GPU,none; "
            "sleep 5; done")


class SshError(RuntimeError):
    def __init__(self, message: str, kind: str = "other"):
        super().__init__(message)
        self.kind = kind          # auth | hostkey | network | other


@dataclass
class Target:
    host: str
    port: int = 22
    user: str = "root"

    def as_dict(self) -> dict:
        return {"host": self.host, "port": self.port, "user": self.user}


def parse_command(text: str) -> Target:
    """Accepts what providers show, e.g. ``ssh -i id_rsa -p 42390 root@compute.example.org``,
    ``ssh root@host -p 22``, ``root@host:2222``, or an ssh config block (Host / HostName / Port / User)."""
    text = (text or "").strip()
    if not text:
        raise ValueError("请粘贴 SSH 连接命令")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    cfg = {}
    for ln in lines:
        m = re.match(r"^(Host|HostName|Port|User)\s+(\S+)$", ln, re.I)
        if m:
            cfg[m.group(1).lower()] = m.group(2)
    if cfg.get("host") or cfg.get("hostname"):
        host = cfg.get("hostname") or cfg.get("host")
        port = int(cfg.get("port", 22))
        user = cfg.get("user", "root")
    else:
        one = " ".join(lines)
        m = re.search(r"(?:^|\s)([A-Za-z0-9._\-]+)@([A-Za-z0-9.\-]+)(?::(\d+))?(?=\s|$)", one)
        if m:
            user, host = m.group(1), m.group(2)
            port = int(m.group(3)) if m.group(3) else 22
        else:
            m2 = re.search(r"(?:^|\s)([A-Za-z0-9.\-]+\.[A-Za-z]{2,})(?::(\d+))?(?=\s|$)", one)
            if not m2:
                raise ValueError("没认出主机地址：连接命令里应该有 用户名@地址")
            host, user = m2.group(1), "root"
            port = int(m2.group(2)) if m2.group(2) else 22
        mp = re.search(r"(?:^|\s)-p\s*(\d+)", one)
        if mp:
            port = int(mp.group(1))
        ml = re.search(r"(?:^|\s)-l\s*([A-Za-z0-9._\-]+)", one)
        if ml:
            user = ml.group(1)
    if not HOST_RE.match(host or ""):
        raise ValueError("主机地址格式不对")
    if not USER_RE.match(user or ""):
        raise ValueError("用户名格式不对")
    if not 0 < port < 65536:
        raise ValueError("端口号不对")
    return Target(host=host, port=port, user=user)


# ---- private keys --------------------------------------------------------------------------------------
def check_key(data: bytes) -> str:
    """Returns the key type label; raises ValueError for things the workbench cannot use."""
    if b"PRIVATE KEY" not in data:
        if data.lstrip().startswith((b"ssh-", b"ecdsa-")):
            raise ValueError("这是公钥（.pub），需要的是私钥文件")
        if b"PuTTY-User-Key-File" in data:
            raise ValueError("这是 PuTTY 的 .ppk 格式，请在供应商后台下载 OpenSSH 格式的私钥")
        raise ValueError("这不是私钥文件（里面没有 PRIVATE KEY）")
    if b"ENCRYPTED" in data:
        raise ValueError("这个私钥设了密码，工作台用不了；请用没有密码的私钥")
    if b"OPENSSH PRIVATE KEY" in data:
        body = b"".join(ln.strip() for ln in data.splitlines() if ln and not ln.startswith(b"-----"))
        try:
            raw = base64.b64decode(body + b"=" * (-len(body) % 4))
        except ValueError:
            raise ValueError("私钥文件内容损坏")
        magic = b"openssh-key-v1\x00"
        if raw.startswith(magic):
            n = int.from_bytes(raw[len(magic):len(magic) + 4], "big")
            cipher = raw[len(magic) + 4:len(magic) + 4 + n]
            if cipher != b"none":
                raise ValueError("这个私钥设了密码，工作台用不了；请用没有密码的私钥")
        return "OpenSSH"
    return "RSA" if b"RSA PRIVATE KEY" in data else "PEM"


def _me() -> str:
    try:
        cp = subprocess.run(["whoami"], capture_output=True, timeout=10, creationflags=CREATE_NO_WINDOW)
        who = cp.stdout.decode("utf-8", errors="replace").strip()
        if who:
            return who
    except (OSError, subprocess.SubprocessError):
        pass
    return os.environ.get("USERNAME", "")


def restrict_acl(path: Path) -> None:
    """Only the current Windows user may read the key (what OpenSSH for Windows requires)."""
    if os.name != "nt":
        os.chmod(path, 0o600)
        return
    me = _me()
    cp = subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", f"{me}:F"], capture_output=True,
                        timeout=20, creationflags=CREATE_NO_WINDOW)
    if cp.returncode != 0:
        raise RuntimeError("设置私钥权限失败：" + cp.stdout.decode("gbk", errors="replace").strip()[-200:])


def install_key(data: bytes, dest: Path) -> str:
    data = data.lstrip(b"\xef\xbb\xbf")          # a key saved by Notepad can carry a BOM; ssh rejects that
    kind = check_key(data)
    text = data.replace(b"\r\n", b"\n")
    if not text.endswith(b"\n"):
        text += b"\n"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        # an earlier copy has a locked ACL; make it writable for us again first
        subprocess.run(["icacls", str(dest), "/grant", f"{_me()}:F"], capture_output=True, timeout=20,
                       creationflags=CREATE_NO_WINDOW)
        dest.unlink()
    dest.write_bytes(text)
    restrict_acl(dest)
    return kind


# ---- the link ------------------------------------------------------------------------------------------
def classify(stderr: str) -> SshError:
    s = stderr or ""
    last = s.strip().splitlines()[-1].strip() if s.strip() else ""
    said = f"（ssh：{last[-160:]}）" if last else ""        # ssh's own words, so a report says what really happened
    if "REMOTE HOST IDENTIFICATION HAS CHANGED" in s or "Host key verification failed" in s:
        return SshError("云端主机指纹变了（重建过开发机后是正常的）。确认是你的机器后，点「信任新指纹」再连接", "hostkey")
    if "Permission denied" in s or "Too many authentication failures" in s:
        return SshError("密钥不对，云端拒绝登录：请换成这台开发机所用密钥对的私钥", "auth")
    if "UNPROTECTED PRIVATE KEY" in s or "bad permissions" in s:
        return SshError("私钥文件权限太宽，请在工作台里重新选择一次私钥", "auth")
    if "Could not resolve hostname" in s:
        return SshError("找不到这个主机地址：检查连接命令，或网络/代理" + said, "network")
    if "Connection refused" in s:
        return SshError("云端拒绝连接：开发机可能已经关机，或者端口换了（重新开机后要粘贴新命令）" + said, "network")
    if ("timed out" in s or "Connection reset" in s or "Connection closed" in s or "No route" in s
            or "kex_exchange_identification" in s or "Broken pipe" in s):
        return SshError("连不上云端：开发机可能没在运行，或者网络不通" + said, "network")
    return SshError((last or "ssh 意外退出")[-300:], "other")


class Link:
    def __init__(self, target: Target, key: Path, folder: Path):
        self.target = target
        self.key = key
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        self.known_hosts = folder / "known_hosts"

    def args(self, *opts: str, command: str | None = None, batch: bool = True) -> list[str]:
        """ssh [our options] [opts] user@host [command]. Order matters: ssh takes the first non-option argument
        as the destination, so extra options go before it and the remote command after it."""
        p = lambda x: str(x).replace("\\", "/")
        # -F none: the user's own ~/.ssh/config cannot interfere
        a = [SSH, "-F", "none", "-p", str(self.target.port), "-i", p(self.key),
             "-o", "IdentitiesOnly=yes", "-o", "PreferredAuthentications=publickey",
             "-o", "StrictHostKeyChecking=accept-new", "-o", f"UserKnownHostsFile={p(self.known_hosts)}",
             "-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=3",
             "-o", "LogLevel=ERROR"]
        if batch:
            a += ["-o", "BatchMode=yes"]
        a += list(opts) + [f"{self.target.user}@{self.target.host}"]
        if command:
            a.append(command)
        return a

    def forget_host(self) -> None:
        """After the user confirms a re-created machine: drop its old fingerprint."""
        if not self.known_hosts.exists():
            return
        entry = f"[{self.target.host}]:{self.target.port}" if self.target.port != 22 else self.target.host
        keep = [ln for ln in self.known_hosts.read_text(encoding="utf-8", errors="replace").splitlines()
                if ln and not ln.split(" ", 1)[0].split(",")[0] in (entry, self.target.host)]
        self.known_hosts.write_text("\n".join(keep) + ("\n" if keep else ""), encoding="utf-8")

    # -- one-shot commands
    def run(self, command: str, stdin: bytes | None = None, timeout: float = 60) -> subprocess.CompletedProcess:
        try:
            cp = subprocess.run(self.args(command=command), input=stdin, capture_output=True, timeout=timeout,
                                creationflags=CREATE_NO_WINDOW)
        except subprocess.TimeoutExpired:
            raise SshError("云端命令超时", "network")
        except FileNotFoundError:
            raise SshError("找不到 ssh.exe：请在 Windows「可选功能」里安装 OpenSSH 客户端", "other")
        cp.stdout = cp.stdout.decode("utf-8", errors="replace")
        cp.stderr = cp.stderr.decode("utf-8", errors="replace")
        if cp.returncode == 255:
            raise classify(cp.stderr)
        return cp

    def fetch(self, remote_path: str, dest: Path, timeout: float = 900) -> Path:
        """Copy one remote file over the SSH session itself (``cat`` to stdout), bypassing the port-forwarding
        tunnel: the second way in when copies through the tunnel come back damaged. Writes ``dest`` + ".ssh.part"
        and returns that path; the caller checks it and renames it. ``remote_path`` must already be validated."""
        tmp = dest.with_name(dest.name + ".ssh.part")
        tmp.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(tmp, "wb") as out:
                cp = subprocess.run(self.args(command=f"cat -- '{remote_path}'"), stdin=subprocess.DEVNULL,
                                    stdout=out, stderr=subprocess.PIPE, timeout=timeout,
                                    creationflags=CREATE_NO_WINDOW)
        except subprocess.TimeoutExpired:
            tmp.unlink(missing_ok=True)
            raise SshError("从云端拷贝文件超时", "network")
        except FileNotFoundError:
            tmp.unlink(missing_ok=True)
            raise SshError("找不到 ssh.exe：请在 Windows「可选功能」里安装 OpenSSH 客户端", "other")
        err = cp.stderr.decode("utf-8", errors="replace")
        if cp.returncode != 0:
            tmp.unlink(missing_ok=True)
            if cp.returncode == 255:
                raise classify(err)
            raise SshError((err.strip() or "读取云端文件失败")[-300:], "other")
        return tmp

    def stream(self, command: str, stdin: bytes | None, on_line: Callable[[str], None],
               timeout: float = 4 * 3600, stop: threading.Event | None = None) -> int:
        """Run a long command (deploy), calling on_line for every stdout/stderr line. Returns the exit code."""
        try:
            p = subprocess.Popen(self.args(command=command), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, creationflags=CREATE_NO_WINDOW)
        except FileNotFoundError:
            raise SshError("找不到 ssh.exe：请在 Windows「可选功能」里安装 OpenSSH 客户端", "other")
        if p.stdin:
            try:
                if stdin is not None:
                    p.stdin.write(stdin)
                p.stdin.close()
            except OSError:
                pass
        t0 = time.time()
        tail: list[str] = []
        assert p.stdout is not None
        for raw in iter(p.stdout.readline, b""):
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            tail = (tail + [line])[-30:]
            try:
                on_line(line)
            except Exception:
                log.exception("stream line handler failed")
            if (stop is not None and stop.is_set()) or time.time() - t0 > timeout:
                p.kill()
                break
        rc = p.wait()
        if rc == 255:
            raise classify("\n".join(tail))
        return rc


class Tunnel:
    """Keeps ``ssh -L 127.0.0.1:L:127.0.0.1:R`` alive; the same session streams GPU stats lines.

    on_state(state, error): state is connecting | up | down | error (error = fatal: wrong key, changed host key,
    or too many failures in a row; it stops retrying until connect() is called again)."""

    def __init__(self, link: Link, local_port: int, remote_port: int,
                 on_state: Callable[[str, str | None], None], on_gpu: Callable[[dict], None]):
        self.link = link
        self.local_port = local_port
        self.remote_port = remote_port
        self.on_state = on_state
        self.on_gpu = on_gpu
        self.state = "down"
        self.error: str | None = None
        self.error_kind: str | None = None
        self.proc: subprocess.Popen | None = None
        self._want = False
        self._task: asyncio.Task | None = None
        self.since: float | None = None

    def _set(self, state: str, error: str | None = None, kind: str | None = None) -> None:
        self.state, self.error, self.error_kind = state, error, kind
        self.since = time.time() if state == "up" else (self.since if state == "connecting" else None)
        try:
            self.on_state(state, error)
        except Exception:
            log.exception("tunnel state handler failed")

    def start(self, spawn) -> None:
        if self._want and self._task and not self._task.done():
            return
        self._want = True
        self._task = spawn(self._run(), f"tunnel-{self.local_port}")

    async def stop(self) -> None:
        self._want = False
        p = self.proc
        if p and p.poll() is None:
            p.kill()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
        self._set("down")

    async def _run(self) -> None:
        backoff, failures = 3.0, 0
        while self._want:
            self._set("connecting")
            args = self.link.args("-L", f"127.0.0.1:{self.local_port}:127.0.0.1:{self.remote_port}",
                                  "-o", "ExitOnForwardFailure=yes", command=GPU_LOOP)
            try:
                p = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     creationflags=CREATE_NO_WINDOW)
            except FileNotFoundError:
                self._set("error", "找不到 ssh.exe：请在 Windows「可选功能」里安装 OpenSSH 客户端", "other")
                return
            self.proc = p
            threading.Thread(target=self._read_gpu, args=(p,), daemon=True, name="tunnel-gpu").start()
            up = await self._wait_up(p, 30.0)
            if up:
                self._set("up")
                backoff, failures = 3.0, 0
                while self._want and p.poll() is None:
                    await asyncio.sleep(1.0)
            if not self._want:
                break
            rc = p.poll()
            err = ""
            if rc is not None and p.stderr:
                try:
                    err = (await asyncio.to_thread(p.stderr.read)).decode("utf-8", errors="replace")
                except (OSError, ValueError):
                    err = ""
            elif rc is None:
                p.kill()
            e = classify(err) if err else SshError("隧道断开了", "network")
            failures += 1
            if e.kind in ("auth", "hostkey"):
                self._set("error", str(e), e.kind)
                self._want = False
                return
            if failures >= 8:
                self._set("error", f"{e}（已连续失败 {failures} 次，停止重试）", e.kind)
                self._want = False
                return
            self._set("down", str(e), e.kind)
            await asyncio.sleep(backoff)
            backoff = min(120.0, backoff * 2)

    async def _wait_up(self, p: subprocess.Popen, timeout: float) -> bool:
        t0 = time.time()
        while time.time() - t0 < timeout:
            if p.poll() is not None:
                return False
            if await asyncio.to_thread(_port_open, self.local_port):
                return True
            await asyncio.sleep(0.5)
        return False

    def _read_gpu(self, p: subprocess.Popen) -> None:
        assert p.stdout is not None
        for raw in iter(p.stdout.readline, b""):
            line = raw.decode("utf-8", errors="replace").strip()
            if not line.startswith("GPU,"):
                continue
            parts = [x.strip() for x in line[4:].split(",")]
            if len(parts) < 6:
                continue

            def num(x):
                try:
                    return float(x)
                except ValueError:
                    return None
            stats = {"name": parts[0], "util": num(parts[1]), "vram_used": (num(parts[2]) or 0) * 1024 * 1024,
                     "vram_total": (num(parts[3]) or 0) * 1024 * 1024, "temp": num(parts[4]), "power": num(parts[5]),
                     "t": time.time()}
            try:
                self.on_gpu(stats)
            except Exception:
                log.exception("gpu stats handler failed")


def _port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def free_port(start: int = 18188, taken: set[int] | None = None) -> int:
    taken = taken or set()
    for port in range(start, start + 200):
        if port in taken:
            continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("找不到空闲的本地端口")
