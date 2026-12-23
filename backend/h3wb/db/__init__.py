"""SQLite access: one connection, WAL, a lock around every statement.

The app is single-user, statements are tiny, and a single connection avoids every
"database is locked" surprise on Windows. Async code calls through ``asyncio.to_thread``
only for the rare heavy query; plain calls are fine from the event loop because each one
finishes in well under a millisecond.
"""
from __future__ import annotations

import json
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable

from .migrations import MIGRATIONS


def now_ms() -> int:
    return int(time.time() * 1000)


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(5)}"


def dumps(v: Any) -> str | None:
    return None if v is None else json.dumps(v, ensure_ascii=False, separators=(",", ":"))


def loads(s: str | None, default: Any = None) -> Any:
    if s is None or s == "":
        return default
    try:
        return json.loads(s)
    except ValueError:
        return default


class DB:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None,
                                    timeout=10)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA synchronous=NORMAL")
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.conn.execute("PRAGMA busy_timeout=5000")
        self.migrate()

    # ---- migrations -----------------------------------------------------------------------------
    def migrate(self) -> None:
        with self.lock:
            ver = self.conn.execute("PRAGMA user_version").fetchone()[0]
            for target, sql in MIGRATIONS:
                if target <= ver:
                    continue
                self.conn.execute("BEGIN IMMEDIATE")
                try:
                    for stmt in _split_sql(sql):
                        self.conn.execute(stmt)
                    self.conn.execute(f"PRAGMA user_version={target}")
                    self.conn.execute("COMMIT")
                except Exception:
                    self.conn.execute("ROLLBACK")
                    raise

    # ---- statements -------------------------------------------------------------------------------
    def q(self, sql: str, params: Iterable[Any] = ()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, tuple(params)).fetchall()]

    def one(self, sql: str, params: Iterable[Any] = ()) -> dict | None:
        with self.lock:
            r = self.conn.execute(sql, tuple(params)).fetchone()
            return dict(r) if r else None

    def val(self, sql: str, params: Iterable[Any] = (), default: Any = None) -> Any:
        with self.lock:
            r = self.conn.execute(sql, tuple(params)).fetchone()
            return r[0] if r and r[0] is not None else default

    def x(self, sql: str, params: Iterable[Any] = ()) -> int:
        with self.lock:
            cur = self.conn.execute(sql, tuple(params))
            return cur.rowcount if cur.rowcount != -1 else (cur.lastrowid or 0)

    def insert(self, table: str, row: dict) -> None:
        cols = ",".join(row)
        qs = ",".join("?" for _ in row)
        self.x(f"INSERT INTO {table}({cols}) VALUES({qs})", list(row.values()))

    def upsert(self, table: str, row: dict, conflict: str) -> None:
        cols = ",".join(row)
        qs = ",".join("?" for _ in row)
        upd = ",".join(f"{c}=excluded.{c}" for c in row if c != conflict)
        self.x(f"INSERT INTO {table}({cols}) VALUES({qs}) ON CONFLICT({conflict}) DO UPDATE SET {upd}",
               list(row.values()))

    def update(self, table: str, key: str, key_val: Any, fields: dict) -> int:
        if not fields:
            return 0
        sets = ",".join(f"{c}=?" for c in fields)
        return self.x(f"UPDATE {table} SET {sets} WHERE {key}=?", [*fields.values(), key_val])

    @contextmanager
    def tx(self):
        with self.lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield self
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise

    def close(self) -> None:
        with self.lock:
            try:
                self.conn.close()
            except sqlite3.Error:
                pass


def _split_sql(sql: str) -> list[str]:
    """Split a migration on ';' at line ends (no semicolons inside our statements)."""
    out, buf = [], []
    for line in sql.splitlines():
        if line.strip().startswith("--"):
            continue
        buf.append(line)
        if line.rstrip().endswith(";"):
            stmt = "\n".join(buf).strip()
            if stmt:
                out.append(stmt)
            buf = []
    rest = "\n".join(buf).strip()
    if rest:
        out.append(rest)
    return out
