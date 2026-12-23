"""API keys at rest: ``data/secrets.json``, encrypted with Windows DPAPI for the account that runs the workbench.

A copied data folder is useless on another PC or under another Windows account (the key has to be entered
again). Keys never go into settings.json, the database, its backups, the log or any answer to the browser: the
page only ever gets ``hint`` (first and last few characters).
"""
from __future__ import annotations

import base64
import ctypes
import json
import os
import sys
import threading
from ctypes import wintypes
from pathlib import Path

IS_WIN = sys.platform == "win32"
_ENTROPY = b"video-workbench/api-key/v1"


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(data: bytes) -> _Blob:
    buf = ctypes.create_string_buffer(data, len(data))
    b = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    b._keep = buf            # the buffer must outlive the call
    return b


def _dpapi(data: bytes, protect: bool) -> bytes:
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    src, ent, out = _blob(data), _blob(_ENTROPY), _Blob()
    ok = fn(ctypes.byref(src), None, ctypes.byref(ent), None, None, 0x1, ctypes.byref(out))   # 0x1: never show a dialog
    if not ok:
        raise OSError(ctypes.get_last_error(), "DPAPI 调用失败")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


def mask(key: str) -> str:
    key = key.strip()
    if len(key) <= 10:
        return "•" * len(key)
    head = key[:4]
    return f"{head}••••{key[-4:]}"


class Secrets:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.RLock()

    def _load(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        if not IS_WIN:
            os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    def set(self, name: str, key: str) -> None:
        key = key.strip()
        if not key:
            raise ValueError("密钥是空的")
        with self._lock:
            d = self._load()
            if IS_WIN:
                d[name] = {"enc": "dpapi", "data": base64.b64encode(_dpapi(key.encode("utf-8"), True)).decode("ascii"), "hint": mask(key)}
            else:
                d[name] = {"enc": "plain", "data": key, "hint": mask(key)}
            self._save(d)

    def get(self, name: str) -> str | None:
        with self._lock:
            e = self._load().get(name)
        if not e:
            return None
        if e.get("enc") == "plain":
            return e.get("data")
        try:
            return _dpapi(base64.b64decode(e["data"]), False).decode("utf-8")
        except (OSError, ValueError, KeyError):
            return None          # another PC / another Windows account: the key has to be entered again

    def hint(self, name: str) -> str | None:
        with self._lock:
            e = self._load().get(name)
        return e.get("hint") if e else None

    def clear(self, name: str) -> None:
        with self._lock:
            d = self._load()
            if d.pop(name, None) is not None:
                self._save(d)
