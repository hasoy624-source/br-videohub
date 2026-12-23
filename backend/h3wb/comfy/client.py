"""Async HTTP client for ComfyUI 0.41. Never goes through the system proxy."""
from __future__ import annotations

import hashlib
import mimetypes
from pathlib import Path
from typing import Any

import httpx


class ComfyError(RuntimeError):
    def __init__(self, message: str, status: int = 0, data: Any = None):
        super().__init__(message)
        self.status = status
        self.data = data


class DownloadMismatch(ComfyError):
    """The downloaded bytes are not the cloud file's bytes (different SHA-256), although the size can match."""


class ComfyClient:
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")
        self.http = httpx.AsyncClient(base_url=self.base_url, trust_env=False,
                                      timeout=httpx.Timeout(10.0, connect=2.0))

    async def close(self) -> None:
        await self.http.aclose()

    def ws_url(self, client_id: str) -> str:
        return self.base_url.replace("http://", "ws://").replace("https://", "wss://") + f"/ws?clientId={client_id}"

    async def _get(self, path: str, timeout: float | None = None, **params) -> Any:
        try:
            r = await self.http.get(path, params=params or None, timeout=timeout)
        except httpx.HTTPError as e:
            raise ComfyError(f"连不上 ComfyUI：{e.__class__.__name__}") from e
        if r.status_code >= 400:
            raise ComfyError(f"ComfyUI 返回 {r.status_code}", r.status_code, _safe_json(r))
        return _safe_json(r)

    async def _post(self, path: str, json: Any = None, timeout: float | None = None) -> Any:
        try:
            r = await self.http.post(path, json=json, timeout=timeout)
        except httpx.HTTPError as e:
            raise ComfyError(f"连不上 ComfyUI：{e.__class__.__name__}") from e
        data = _safe_json(r)
        if r.status_code >= 400:
            raise ComfyError(f"ComfyUI 返回 {r.status_code}", r.status_code, data)
        return data

    # ---- endpoints ------------------------------------------------------------------------------
    async def system_stats(self, timeout: float = 2.0) -> dict:
        return await self._get("/system_stats", timeout=timeout)

    async def object_info(self, cls: str | None = None) -> dict:
        return await self._get(f"/object_info/{cls}" if cls else "/object_info", timeout=30.0)

    async def queue(self) -> dict:
        return await self._get("/queue", timeout=5.0)

    async def job(self, prompt_id: str) -> dict | None:
        try:
            return await self._get(f"/api/jobs/{prompt_id}", timeout=5.0)
        except ComfyError as e:
            if e.status == 404:
                return None
            raise

    async def jobs(self, limit: int = 50, status: str | None = None) -> dict:
        params: dict = {"limit": limit}
        if status:
            params["status"] = status
        return await self._get("/api/jobs", timeout=5.0, **params)

    async def history(self, prompt_id: str) -> dict:
        data = await self._get(f"/history/{prompt_id}", timeout=5.0)
        return (data or {}).get(prompt_id) or {}

    async def cancel(self, prompt_id: str) -> bool:
        try:
            data = await self._post(f"/api/jobs/{prompt_id}/cancel", json={}, timeout=5.0)
            return bool((data or {}).get("cancelled", True))
        except ComfyError as e:
            if e.status == 404:     # older server: fall back
                await self._post("/queue", {"delete": [prompt_id]})
                await self._post("/interrupt", {"prompt_id": prompt_id})
                return True
            raise

    async def interrupt(self, prompt_id: str | None = None) -> None:
        await self._post("/interrupt", {"prompt_id": prompt_id} if prompt_id else {})

    async def free(self, unload: bool = True) -> None:
        await self._post("/free", {"unload_models": unload, "free_memory": True})

    async def submit(self, graph: dict, prompt_id: str, client_id: str, extra_data: dict | None = None,
                     front: bool = False) -> dict:
        body: dict = {"prompt": graph, "prompt_id": prompt_id, "client_id": client_id}
        if extra_data:
            body["extra_data"] = extra_data
        if front:
            body["front"] = True
        return await self._post("/prompt", body, timeout=20.0)

    async def upload(self, path: Path, name: str, subfolder: str = "workbench") -> dict:
        mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
        data = path.read_bytes()
        files = {"image": (name, data, mime)}
        form = {"type": "input", "subfolder": subfolder, "overwrite": "true"}
        try:
            r = await self.http.post("/upload/image", files=files, data=form, timeout=60.0)
        except httpx.HTTPError as e:
            raise ComfyError(f"上传参考素材失败：{e.__class__.__name__}") from e
        if r.status_code >= 400:
            raise ComfyError(f"上传参考素材失败（{r.status_code}）", r.status_code, _safe_json(r))
        return r.json()

    async def download(self, filename: str, subfolder: str, dest: Path, kind: str = "output",
                       timeout: float = 900.0, expect_sha256: str | None = None) -> tuple[int, str]:
        """Fetch an output file through ComfyUI's /view (used for cloud machines). Atomic: .part then rename.
        Returns (size, sha256). The SHA-256 is computed while streaming; with ``expect_sha256`` a copy whose bytes
        differ raises DownloadMismatch and is not kept (a size check alone missed damaged copies of the same length)."""
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")
        params = {"filename": filename, "subfolder": subfolder or "", "type": kind}
        h = hashlib.sha256()
        try:
            async with self.http.stream("GET", "/view", params=params,
                                        timeout=httpx.Timeout(timeout, connect=10.0)) as r:
                if r.status_code >= 400:
                    raise ComfyError(f"下载云端视频失败（{r.status_code}）", r.status_code)
                expect = r.headers.get("content-length")
                with open(tmp, "wb") as f:
                    async for chunk in r.aiter_bytes(1 << 20):
                        f.write(chunk)
                        h.update(chunk)
        except httpx.HTTPError as e:
            tmp.unlink(missing_ok=True)
            raise ComfyError(f"下载云端视频失败：{e.__class__.__name__}") from e
        size = tmp.stat().st_size
        if (expect and expect.isdigit() and int(expect) != size) or size == 0:
            tmp.unlink(missing_ok=True)
            raise ComfyError(f"下载云端视频不完整（{size} / {expect or '?'} 字节）")
        digest = h.hexdigest()
        if expect_sha256 and digest != expect_sha256.lower():
            tmp.unlink(missing_ok=True)
            raise DownloadMismatch(f"下载的视频和云端不一致（{size} 字节一样，内容不同）")
        tmp.replace(dest)
        return size, digest

    async def logs_subscribe(self, client_id: str, enabled: bool = True) -> bool:
        try:
            r = await self.http.patch("/internal/logs/subscribe", json={"clientId": client_id, "enabled": enabled},
                                      timeout=3.0)
            return r.status_code < 400
        except httpx.HTTPError:
            return False

    async def logs_raw(self) -> dict | None:
        try:
            r = await self.http.get("/internal/logs/raw", timeout=3.0)
            return r.json() if r.status_code < 400 else None
        except (httpx.HTTPError, ValueError):
            return None


def _safe_json(r: httpx.Response) -> Any:
    try:
        return r.json()
    except ValueError:
        return r.text
