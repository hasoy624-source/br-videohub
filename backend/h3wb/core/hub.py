"""Realtime push hub behind ``/api/ws``.

Each browser tab is a Client with its own outbox. Messages with a ``key`` replace any unsent
message with the same key (latest wins: system samples, per-job progress), so a slow tab can
never stall the engine; other messages queue up to a limit, after which the tab is dropped and
reconnects with fresh snapshots.
"""
from __future__ import annotations

import asyncio
import json
import time
from collections import OrderedDict, deque
from typing import Any, Awaitable, Callable

from starlette.websockets import WebSocket, WebSocketState

SnapshotFn = Callable[["Client"], Awaitable[list[tuple[str, Any]]]]

MAX_QUEUE = 600


class Client:
    def __init__(self, ws: WebSocket, local: bool):
        self.ws = ws
        self.local = local
        self.topics: set[str] = set()
        self.keyed: "OrderedDict[str, str]" = OrderedDict()
        self.plain: deque[str] = deque()
        self.wake = asyncio.Event()
        self.closed = False
        self.mobile = False

    def push(self, msg: str, key: str | None = None) -> bool:
        if self.closed:
            return False
        if key is not None:
            self.keyed[key] = msg
            self.keyed.move_to_end(key)
        else:
            if len(self.plain) >= MAX_QUEUE:
                self.closed = True
                self.wake.set()
                return False
            self.plain.append(msg)
        self.wake.set()
        return True

    async def pump(self) -> None:
        while not self.closed:
            await self.wake.wait()
            self.wake.clear()
            while (self.plain or self.keyed) and not self.closed:
                if self.plain:
                    msg = self.plain.popleft()
                else:
                    _, msg = self.keyed.popitem(last=False)
                try:
                    if self.ws.application_state != WebSocketState.CONNECTED:
                        self.closed = True
                        break
                    await self.ws.send_text(msg)
                except Exception:
                    self.closed = True
                    break


def envelope(t: str, d: Any) -> str:
    return json.dumps({"t": t, "ts": int(time.time() * 1000), "d": d}, ensure_ascii=False,
                      separators=(",", ":"), default=str)


class Hub:
    def __init__(self) -> None:
        self.clients: set[Client] = set()
        self.snapshots: dict[str, SnapshotFn] = {}
        self.loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop

    def register_snapshot(self, topic: str, fn: SnapshotFn) -> None:
        self.snapshots[topic] = fn

    def publish(self, topic: str, t: str, d: Any, key: str | None = None) -> None:
        """Thread-safe: may be called from worker threads (sampler, ffmpeg workers)."""
        if self.loop is None:
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is self.loop:
            self._publish(topic, t, d, key)
        else:
            self.loop.call_soon_threadsafe(self._publish, topic, t, d, key)

    def _publish(self, topic: str, t: str, d: Any, key: str | None) -> None:
        if not self.clients:
            return
        msg = envelope(t, d)
        dead = []
        for c in self.clients:
            if topic in c.topics and not c.push(msg, key):
                dead.append(c)
        for c in dead:
            self.clients.discard(c)

    async def subscribe(self, client: Client, topics: list[str]) -> None:
        for topic in topics:
            if topic in client.topics:
                continue
            client.topics.add(topic)
            fn = self.snapshots.get(topic)
            if fn:
                try:
                    for t, d in await fn(client):
                        client.push(envelope(t, d))
                except Exception as e:  # a broken snapshot must not kill the socket
                    client.push(envelope("error", {"topic": topic, "message": str(e)}))
