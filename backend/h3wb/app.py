"""FastAPI application factory."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from .config import WEB_DIST
from .context import Ctx
from .core.security import GuardMiddleware

log = logging.getLogger("h3wb")

CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self' ws: wss:; "
       "font-src 'self' data:; object-src 'none'; base-uri 'self'; frame-ancestors 'none'")


def create_app(ctx: Ctx, web_dist: Path | None = None) -> FastAPI:
    dist = web_dist or WEB_DIST

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        loop = asyncio.get_running_loop()
        default_handler = loop.get_exception_handler()

        def quiet_resets(lp, context):
            # Windows' proactor loop logs a traceback whenever a browser drops a socket; that is normal
            if isinstance(context.get("exception"), (ConnectionResetError, ConnectionAbortedError)):
                return
            if default_handler:
                default_handler(lp, context)
            else:
                lp.default_exception_handler(context)

        loop.set_exception_handler(quiet_resets)
        ctx.hub.bind_loop(loop)
        await ctx.start()
        try:
            yield
        finally:
            await ctx.stop()

    app = FastAPI(title="H3 工作台", version=ctx.version, lifespan=lifespan,
                  docs_url=None, redoc_url=None)
    app.state.ctx = ctx

    from .api import core, ws
    app.include_router(core.router)
    app.include_router(ws.router)
    from .api import register_feature_routers
    register_feature_routers(app)

    @app.exception_handler(PermissionError)
    async def _perm(request: Request, exc: PermissionError):
        return JSONResponse({"detail": str(exc) or "没有权限"}, status_code=403)

    @app.middleware("http")
    async def _headers(request: Request, call_next):
        resp: Response = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        if not request.url.path.startswith("/api"):
            resp.headers.setdefault("Content-Security-Policy", CSP)
        return resp

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa(full_path: str):
        if full_path.startswith("api/") or full_path == "api":
            raise HTTPException(404, "没有这个接口")
        target = (dist / full_path).resolve()
        if full_path and target.is_file() and dist.resolve() in target.parents:
            headers = {"Cache-Control": "public, max-age=31536000, immutable"} \
                if "/assets/" in target.as_posix() else {"Cache-Control": "no-cache"}
            return FileResponse(target, headers=headers)
        index = dist / "index.html"
        if not index.exists():
            return JSONResponse({"detail": "前端还没有构建：在 web 目录运行 npm run build"}, status_code=503)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    app.add_middleware(GuardMiddleware, security=ctx.security)
    return app
