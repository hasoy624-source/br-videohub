"""HTTP + websocket routes."""
from __future__ import annotations

import importlib
import logging

log = logging.getLogger("h3wb")

# feature routers, added milestone by milestone; a missing module is skipped
FEATURES = ["system", "comfy", "jobs", "videos", "assets", "projects", "exports", "compute"]


def register_feature_routers(app) -> None:
    for name in FEATURES:
        try:
            mod = importlib.import_module(f"{__name__}.{name}")
        except ModuleNotFoundError as e:
            if e.name == f"{__name__}.{name}":
                continue
            raise
        app.include_router(mod.router)
