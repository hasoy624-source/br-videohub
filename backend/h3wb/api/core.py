"""Health, meta, auth and settings."""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from ..core.security import COOKIE, SESSION_DAYS, is_local, local_only
from ..core.win import hostname, lan_ipv4
from .deps import ctx_of

router = APIRouter(prefix="/api")


@router.get("/health")
def health(request: Request):
    ctx = ctx_of(request)
    return {"ok": True, "boot_id": ctx.boot_id, "version": ctx.version, "demo": ctx.demo,
            "time": int(time.time() * 1000)}


@router.get("/meta")
def meta(request: Request):
    ctx = ctx_of(request)
    local = is_local(request)
    lan = [f"http://{ip}:{ctx.port}" for ip in lan_ipv4()]
    return {
        "boot_id": ctx.boot_id, "version": ctx.version, "demo": ctx.demo, "local": local,
        "port": ctx.port, "hostname": hostname(), "lan_urls": lan,
        "lan_enabled": ctx.security.lan_enabled(), "code_set": ctx.security.code_set(),
        "paths": {"data": str(ctx.paths.data), "comfy_main": str(ctx.comfy_main)} if local else {},
    }


class LoginBody(BaseModel):
    code: str


@router.get("/auth/state")
def auth_state(request: Request):
    ctx = ctx_of(request)
    local = is_local(request)
    authed = local or ctx.security.session_ok(request.headers.get("cookie"))
    return {"local": local, "authed": authed, "lan_enabled": ctx.security.lan_enabled(),
            "code_set": ctx.security.code_set()}


@router.post("/auth/login")
def login(body: LoginBody, request: Request, response: Response):
    ctx = ctx_of(request)
    ip = request.client.host if request.client else "?"
    token = ctx.security.login(body.code, ip, request.headers.get("user-agent", ""))
    response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True,
                        samesite="strict", path="/")
    return {"ok": True}


@router.post("/auth/logout")
def logout(request: Request, response: Response):
    ctx = ctx_of(request)
    ctx.security.logout(request.headers.get("cookie"))
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


class CodeBody(BaseModel):
    code: str


@router.post("/auth/code", dependencies=[Depends(local_only)])
def set_code(body: CodeBody, request: Request):
    ctx_of(request).security.set_code(body.code)
    return {"ok": True}


@router.get("/settings")
def get_settings(request: Request):
    return ctx_of(request).settings.public()


# keys a phone (remote client) may change; everything else is local-only
_REMOTE_OK = {"ui", "notify"}


@router.put("/settings")
def put_settings(patch: dict, request: Request):
    ctx = ctx_of(request)
    if not is_local(request) and not set(patch) <= _REMOTE_OK:
        raise HTTPException(403, "这些设置只能在这台电脑上修改")
    patch.pop("lan", None) if not is_local(request) else None
    if "lan" in patch:
        patch["lan"] = {k: v for k, v in patch["lan"].items() if k == "enabled"}
    ctx.settings.update(patch)
    if ctx.engine:
        ctx.engine.settings_changed()
    return ctx.settings.public()
