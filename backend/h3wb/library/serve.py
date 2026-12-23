"""Serve media with HTTP Range from an in-memory LRU cache.

Windows will not move a file to the Recycle Bin while another handle has it open; a browser that is
buffering a video keeps a request (and the file handle) open. Files up to 64 MB are read once into
memory and served from there, so the file on disk is never held open.
"""
from __future__ import annotations

import os
import threading
from collections import OrderedDict
from pathlib import Path

from fastapi import Request
from fastapi.responses import FileResponse, Response

MAX_FILE = 64 * 1024 * 1024
MAX_TOTAL = 512 * 1024 * 1024


class MediaCache:
    def __init__(self) -> None:
        self.items: "OrderedDict[str, tuple[int, int, bytes]]" = OrderedDict()
        self.total = 0
        self.lock = threading.Lock()

    def get(self, path: Path) -> bytes | None:
        try:
            st = path.stat()
        except OSError:
            return None
        if st.st_size > MAX_FILE:
            return None
        key = os.path.normcase(str(path))
        with self.lock:
            hit = self.items.get(key)
            if hit and hit[0] == int(st.st_mtime_ns) and hit[1] == st.st_size:
                self.items.move_to_end(key)
                return hit[2]
        data = path.read_bytes()
        with self.lock:
            old = self.items.pop(key, None)
            if old:
                self.total -= len(old[2])
            self.items[key] = (int(st.st_mtime_ns), st.st_size, data)
            self.total += len(data)
            while self.total > MAX_TOTAL and self.items:
                _, (_, _, d) = self.items.popitem(last=False)
                self.total -= len(d)
        return data

    def drop(self, path: Path) -> None:
        key = os.path.normcase(str(path))
        with self.lock:
            old = self.items.pop(key, None)
            if old:
                self.total -= len(old[2])


CACHE = MediaCache()


def media_response(request: Request, path: Path, content_type: str = "video/mp4", filename: str | None = None) -> Response:
    data = CACHE.get(path)
    disp = {}
    if filename:
        from urllib.parse import quote
        disp = {"Content-Disposition": f"inline; filename*=UTF-8''{quote(filename)}"}
    if data is None:
        return FileResponse(path, media_type=content_type, headers={"Accept-Ranges": "bytes", **disp})
    size = len(data)
    rng = request.headers.get("range")
    base = {"Accept-Ranges": "bytes", "Cache-Control": "no-cache", **disp}
    if rng and rng.startswith("bytes="):
        spec = rng[6:].split(",")[0].strip()
        start_s, _, end_s = spec.partition("-")
        try:
            if start_s == "":
                length = int(end_s)
                start, end = max(0, size - length), size - 1
            else:
                start = int(start_s)
                end = int(end_s) if end_s else size - 1
        except ValueError:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
        if start >= size or start > end:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
        end = min(end, size - 1)
        chunk = data[start:end + 1]
        return Response(chunk, status_code=206, media_type=content_type,
                        headers={**base, "Content-Range": f"bytes {start}-{end}/{size}", "Content-Length": str(len(chunk))})
    return Response(data, media_type=content_type, headers={**base, "Content-Length": str(size)})
