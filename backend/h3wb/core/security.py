"""Request guard for a server that can open Explorer and move files to the Recycle Bin.

- Host allow-list (localhost, 127.0.0.1, this PC's LAN addresses) defeats DNS rebinding.
- ``Sec-Fetch-Site: cross-site`` is refused on /api; a present Origin must match Host.
- State-changing requests need the custom header ``X-H3WB: 1`` (cross-site pages cannot send it
  without a CORS preflight, and we never answer preflights).
- Clients that are not on this PC need a session cookie obtained with the access code; some
  endpoints are local-only regardless (see ``local_only``).
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque
from http.cookies import SimpleCookie
from urllib.parse import urlparse

from fastapi import HTTPException, Request

from .win import hostname, lan_ipv4

COOKIE = "h3wb_session"
SESSION_DAYS = 30
LOCAL_ADDRS = {"127.0.0.1", "::1", "localhost"}


def hash_code(code: str, iterations: int = 200_000) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", code.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${dk.hex()}"


def verify_code(code: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        algo, it, salt_hex, hash_hex = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", code.encode("utf-8"), bytes.fromhex(salt_hex), int(it))
        return hmac.compare_digest(dk.hex(), hash_hex)
    except (ValueError, TypeError):
        return False


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class Security:
    def __init__(self, settings, db):
        self.settings = settings
        self.db = db
        self._hosts: set[str] = set()
        self._hosts_at = 0.0
        self._attempts: dict[str, deque] = defaultdict(deque)

    # ---- hosts ------------------------------------------------------------------------------------
    def allowed_hosts(self) -> set[str]:
        if time.time() - self._hosts_at > 60:
            hosts = {"localhost", "127.0.0.1", "[::1]", "::1"}
            hn = hostname().lower()
            if hn:
                hosts.update({hn, hn + ".local"})
            hosts.update(lan_ipv4())
            self._hosts = hosts
            self._hosts_at = time.time()
        return self._hosts

    @staticmethod
    def is_local_addr(addr: str | None) -> bool:
        return (addr or "") in LOCAL_ADDRS

    def lan_enabled(self) -> bool:
        return bool(self.settings.get("lan", "enabled", default=True))

    # ---- sessions ------------------------------------------------------------------------------------
    def session_ok(self, cookie_header: str | None) -> bool:
        if not cookie_header:
            return False
        try:
            c = SimpleCookie()
            c.load(cookie_header)
        except Exception:
            return False
        morsel = c.get(COOKIE)
        if not morsel:
            return False
        th = _token_hash(morsel.value)
        row = self.db.one("SELECT created_at,last_seen FROM sessions WHERE token_hash=?", (th,))
        if not row:
            return False
        now = int(time.time() * 1000)
        if now - row["created_at"] > SESSION_DAYS * 86400_000:
            self.db.x("DELETE FROM sessions WHERE token_hash=?", (th,))
            return False
        if now - row["last_seen"] > 60_000:
            self.db.x("UPDATE sessions SET last_seen=? WHERE token_hash=?", (now, th))
        return True

    def code_set(self) -> bool:
        return bool(self.settings.get("lan", "access_code_hash"))

    def check_rate(self, ip: str) -> None:
        q = self._attempts[ip]
        now = time.time()
        while q and now - q[0] > 300:
            q.popleft()
        if len(q) >= 6:
            raise HTTPException(429, "尝试次数过多，请 5 分钟后再试")
        q.append(now)

    def login(self, code: str, ip: str, ua: str) -> str:
        self.check_rate(ip)
        if not self.code_set():
            raise HTTPException(403, "这台电脑还没有设置访问码，请先在本机的「设置 → 局域网」里设置")
        if not verify_code(code, self.settings.get("lan", "access_code_hash")):
            raise HTTPException(401, "访问码不对")
        token = secrets.token_urlsafe(32)
        now = int(time.time() * 1000)
        self.db.insert("sessions", {"token_hash": _token_hash(token), "created_at": now,
                                    "last_seen": now, "ip": ip, "ua": ua[:200]})
        self._attempts.pop(ip, None)
        return token

    def logout(self, cookie_header: str | None) -> None:
        if not cookie_header:
            return
        c = SimpleCookie()
        try:
            c.load(cookie_header)
        except Exception:
            return
        m = c.get(COOKIE)
        if m:
            self.db.x("DELETE FROM sessions WHERE token_hash=?", (_token_hash(m.value),))

    def set_code(self, code: str) -> None:
        code = code.strip()
        if len(code) < 4:
            raise HTTPException(400, "访问码至少 4 位")
        self.settings.update({"lan": {"access_code_hash": hash_code(code)}})
        self.db.x("DELETE FROM sessions")   # old phones must log in again


class GuardMiddleware:
    """Pure ASGI middleware so it covers websockets too."""

    def __init__(self, app, security: Security):
        self.app = app
        self.sec = security

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        host_hdr = headers.get("host", "")
        if host_hdr.startswith("["):
            host = host_hdr.split("]")[0] + "]"
        else:
            host = host_hdr.rsplit(":", 1)[0] if ":" in host_hdr else host_hdr
        client = scope.get("client") or ("", 0)
        local = self.sec.is_local_addr(client[0])
        path: str = scope.get("path", "")

        def reject(status: int, msg: str):
            return self._reject(scope, send, status, msg)

        if host and host.lower() not in self.sec.allowed_hosts():
            return await reject(403, "不允许的访问地址（Host）")
        if not local and not self.sec.lan_enabled():
            return await reject(403, "这台电脑没有开启局域网访问")

        if path.startswith("/api"):
            if headers.get("sec-fetch-site") == "cross-site":
                return await reject(403, "拒绝跨站请求")
            origin = headers.get("origin")
            if origin:
                try:
                    o = urlparse(origin).netloc.lower()
                except ValueError:
                    o = ""
                if o != host_hdr.lower():
                    return await reject(403, "拒绝跨站请求（Origin 不匹配）")
            if scope["type"] == "http" and scope.get("method", "GET") not in ("GET", "HEAD", "OPTIONS"):
                if headers.get("x-h3wb") != "1":
                    return await reject(403, "缺少工作台请求头")
            if not local and not path.startswith("/api/auth/") and path != "/api/health":
                if not self.sec.session_ok(headers.get("cookie")):
                    return await reject(401, "需要访问码")

        state = scope.setdefault("state", {})
        state["local"] = local
        return await self.app(scope, receive, send)

    @staticmethod
    async def _reject(scope, send, status: int, msg: str):
        import json
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 4000 + status})
            return
        body = json.dumps({"detail": msg}, ensure_ascii=False).encode("utf-8")
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json; charset=utf-8"),
                                (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})


def is_local(request: Request) -> bool:
    return bool(request.scope.get("state", {}).get("local"))


def local_only(request: Request) -> None:
    if not is_local(request):
        raise HTTPException(403, "这个操作只能在这台电脑上进行")
