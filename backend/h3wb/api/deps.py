from __future__ import annotations

from fastapi import Request

from ..context import Ctx


def ctx_of(request: Request) -> Ctx:
    return request.app.state.ctx
