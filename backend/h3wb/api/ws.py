"""The single realtime socket: ``/api/ws``. Client ops: sub / unsub / ping / mobile."""
from __future__ import annotations

import asyncio
import json
import time

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..core.hub import Client, envelope

router = APIRouter()


@router.websocket("/api/ws")
async def ws_endpoint(ws: WebSocket):
    ctx = ws.app.state.ctx
    local = bool(ws.scope.get("state", {}).get("local"))
    await ws.accept()
    client = Client(ws, local)
    ctx.hub.clients.add(client)
    client.push(envelope("hello", {"boot_id": ctx.boot_id, "server_time": int(time.time() * 1000),
                                   "version": ctx.version, "local": local, "demo": ctx.demo}))
    pump = asyncio.create_task(client.pump())
    try:
        while not client.closed:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            op = msg.get("op")
            if op == "sub":
                await ctx.hub.subscribe(client, [str(t) for t in msg.get("topics", [])][:20])
            elif op == "unsub":
                for t in msg.get("topics", []):
                    client.topics.discard(str(t))
            elif op == "mobile":
                client.mobile = bool(msg.get("on"))
            elif op == "ping":
                client.push(envelope("pong", {"t": msg.get("t")}))
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        client.closed = True
        client.wake.set()
        ctx.hub.clients.discard(client)
        pump.cancel()
