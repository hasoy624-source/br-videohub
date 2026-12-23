"""Alerts: stored in SQLite, pushed on the "alerts" topic."""
from __future__ import annotations

from .db import new_id, now_ms


class Alerts:
    def __init__(self, ctx):
        self.ctx = ctx
        self.active: dict[str, dict] = {}

    def raise_(self, code: str, level: str, title: str, body: str = "") -> dict:
        row = {"id": new_id("al"), "level": level, "code": code, "title": title, "body": body,
               "created_at": now_ms(), "acked": 0}
        self.ctx.db.insert("alerts", row)
        self.active[code] = row
        self.ctx.hub.publish("alerts", "alert", {**row, "active": True})
        return row

    def clear(self, code: str) -> None:
        row = self.active.pop(code, None)
        if row:
            self.ctx.hub.publish("alerts", "alert.clear", {"code": code, "id": row["id"]})

    def recent(self, limit: int = 50) -> list[dict]:
        rows = self.ctx.db.q("SELECT * FROM alerts ORDER BY created_at DESC LIMIT ?", (limit,))
        for r in rows:
            r["active"] = r["code"] in self.active and self.active[r["code"]]["id"] == r["id"]
        return rows

    def on_sampler(self, code: str, level: str, title: str, event: str, sample: dict) -> None:
        if event == "raise":
            self.raise_(code, level, title)
        else:
            self.clear(code)
