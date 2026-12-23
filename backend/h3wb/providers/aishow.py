"""aishow.uno open API (docs read 2026-12-23: https://aishow.uno/openapi_md.php).

  GET  /api/v1/models     models, lengths, resolutions, reference limits, routes with prices   (free)
  GET  /api/v1/credits    balance                                                              (free)
  POST /api/v1/generate   {kind: video, model, prompt, channel, params{duration, ratio, resolution, images[], ...}}
  GET  /api/v1/task?id=   pending | running | success | failed; asking also moves the task forward on their side
  GET  /v1/videos/{id}/content   the finished file (used when result_url cannot be fetched)

Facts that shape this file: a failed task is refunded by the vendor; results are kept for 3 days; there is no
cancel call and no idempotency key, so a submit whose answer got lost must never be repeated blindly.
"""
from __future__ import annotations

import asyncio
import re
from pathlib import Path
from urllib.parse import urlparse

import httpx

from . import catalog
from .base import Account, Adapter, ProviderError, Submission, Submitted, TaskState

_STATUS = {"pending": "queued", "queued": "queued", "waiting": "queued", "running": "running", "processing": "running",
           "in_progress": "running", "success": "success", "succeeded": "success", "completed": "success", "done": "success",
           "failed": "failed", "error": "failed", "cancelled": "failed", "canceled": "failed"}


def _text(x) -> str:
    """Vendor messages may carry HTML tags and entities."""
    import html
    s = html.unescape(re.sub(r"<[^>]+>", "", str(x or ""))).strip()
    return re.sub(r"\s+", " ", s)[:400]


def _float(x) -> float | None:
    try:
        return round(float(x), 4)
    except (TypeError, ValueError):
        return None


class Aishow(Adapter):
    type = "aishow"
    label = "AIShow"
    unit = "积分"
    default_url = "https://www.aishow.uno"
    key_hint = "ask_ 开头"
    links = {"keys": "/pages/keys.php", "recharge": "/pages/money.php", "records": "/pages/records.php", "docs": "/pages/openapi.php"}
    can_cancel = False
    result_days = 3

    def __init__(self, base_url: str, key: str | None, proxy: str = "system"):
        self.base = (base_url or self.default_url).rstrip("/")
        host = (urlparse(self.base).hostname or "").lower()
        local = host in ("127.0.0.1", "localhost", "::1")
        self.host = host
        common = {"trust_env": proxy != "direct" and not local, "follow_redirects": False, "timeout": httpx.Timeout(30.0, connect=15.0)}
        head = {"Accept": "application/json", "User-Agent": "video-workbench"}
        self.http = httpx.AsyncClient(base_url=self.base, headers=head | ({"Authorization": f"Bearer {key}"} if key else {}), **common)
        self.web = httpx.AsyncClient(headers=head, **common)      # no key in here: for files on other hosts
        self.has_key = bool(key)

    async def close(self) -> None:
        await self.http.aclose()
        await self.web.aclose()

    # ---- one call ------------------------------------------------------------------------------------------------
    async def _call(self, method: str, path: str, *, json=None, params=None, timeout: httpx.Timeout | None = None, spends: bool = False) -> dict:
        """``spends``: this call may cost money, so an unclear outcome is reported as unclear (charged=None)."""
        if not self.has_key:
            raise ProviderError("no_key", "还没有填接口密钥", hint="在「设置 → 接口」里填入密钥")
        try:
            r = await self.http.request(method, path, json=json, params=params, timeout=timeout or httpx.USE_CLIENT_DEFAULT)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as e:
            raise ProviderError("network", "连不上接口", f"{e.__class__.__name__}", "检查这台电脑的网络或代理") from e
        except (httpx.WriteError, httpx.WriteTimeout) as e:
            raise ProviderError("network", "上传中断", f"{e.__class__.__name__}", "素材没有传完，供应商不会受理这次请求") from e
        except httpx.HTTPError as e:
            raise ProviderError("unknown" if spends else "network", "没有收到接口的回执", f"{e.__class__.__name__}",
                                charged=None if spends else False) from e
        try:
            data = r.json()
        except ValueError:
            data = None
        if r.is_success and isinstance(data, dict) and data.get("ok") is not False:
            return data
        raise self._error(r, data if isinstance(data, dict) else None, spends)

    @staticmethod
    def _error(r: httpx.Response, data: dict | None, spends: bool) -> ProviderError:
        code = str((data or {}).get("error") or "")
        msg = _text((data or {}).get("message") or (data or {}).get("msg") or code)
        http = r.status_code
        wait = _float(r.headers.get("retry-after"))
        if http == 401 or code in ("invalid_key", "login_required"):
            return ProviderError("auth", "接口密钥无效或已停用", msg, "到供应商后台核对密钥，再在「设置 → 接口」里更新", http=http)
        if http == 402 or code == "insufficient_credits":
            return ProviderError("insufficient", "余额不足", msg, "充值后请核对任务记录", http=http)
        if http == 429 or code == "rate_limited":
            return ProviderError("rate", "请求太频繁", msg, http=http, retry_after=wait or 20)
        if http == 404 or code == "not_found":
            return ProviderError("gone", "供应商那边找不到这个任务", msg, http=http)
        if http == 413:
            return ProviderError("invalid", "素材太大", msg or "请求体超过了供应商的上限", "减少或压缩参考素材", http=http)
        if http in (400, 422) or code == "invalid_params":
            return ProviderError("invalid", "参数被供应商拒绝", msg, "这次没有扣费，按提示改完再提交", http=http)
        if data is not None and http >= 500:         # their own JSON error: the docs say nothing was charged
            return ProviderError("unavailable", "供应商服务异常", msg, http=http, retry_after=wait or 30)
        # a gateway page (Cloudflare 502/504/52x …): the request may or may not have reached them
        return ProviderError("unknown" if spends else "unavailable", "供应商网关出错", msg or f"HTTP {http}",
                             charged=None if spends else False, http=http, retry_after=wait or 30)

    # ---- free calls ------------------------------------------------------------------------------------------------
    async def models(self) -> list[dict]:
        d = await self._call("GET", "/api/v1/models")
        groups = d.get("models") or {}
        items = groups.get("video") if isinstance(groups, dict) else None
        if not isinstance(items, list):
            raise ProviderError("unavailable", "模型列表的格式不对", "接口没有返回视频模型")
        out = []
        for i, it in enumerate(items):
            m = self.normalize(it, i)
            if m:
                out.append(m)
        return out

    @classmethod
    def normalize(cls, it: dict, position: int = 0) -> dict | None:
        code = str(it.get("model") or it.get("code") or "").strip()
        if not code:
            return None
        def ratios_of(obj):
            vals = obj.get("ratios") or obj.get("aspectRatios") or obj.get("aspect_ratios") or []
            if not isinstance(vals, list):
                vals = [vals]
            return list(dict.fromkeys(str(x) for x in vals if re.fullmatch(r"[1-9]\d*:[1-9]\d*", str(x))))

        sizes = catalog.resolution_list(it.get("resolutions") or it.get("resolution"))
        channels = it.get("channels") or [dict(default=True, prices=it.get("prices"), per_second=it.get("per_second"))]
        routes = []
        for c in channels:
            if not isinstance(c, dict):
                continue
            times = c.get("durations") or it.get("durations") or []
            durations = [int(x) for x in times if str(x).isdigit() and int(x) > 0]
            fixed = c.get("resolution")
            variants = catalog.resolution_list(c.get("resolutions") or (fixed if isinstance(fixed, list) else None))
            r = catalog.make_route(c.get("id"), str(c.get("name") or ""), None if variants else fixed,
                                   bool(c.get("default")), c.get("per_second"), c.get("prices") or {}, durations)
            if not r["prices"] and not r["per_second"]:
                continue
            if variants:
                r["resolution"] = variants[0] if len(variants) == 1 else None
            r["resolutions"] = variants or ([r["resolution"]] if r["resolution"] else sizes)
            if ratios := ratios_of(c):
                r["ratios"] = ratios
            for suffix in ("Images", "Videos", "Audios"):
                key = "max_" + suffix.lower()
                val = c.get("max"+suffix, c.get(key))
                if str(val).isdigit():
                    r[key] = int(val)
            routes.append(r)
        if not routes:
            return None                              # nothing on sale
        limits = None
        if any(it.get(k) is not None for k in ("maxImages", "maxVideos", "maxAudios")):
            limits = tuple(int(it.get(k) or 0) for k in ("maxImages", "maxVideos", "maxAudios"))
        intro = next((_text_keep(it[k]) for k in ("description", "intro", "desc", "summary") if it.get(k)), "")
        ratios = ratios_of(it)
        return catalog.make_model(cls.type, code, str(it.get("name") or code), routes, intro, limits, sizes, ratios, position)

    async def account(self) -> Account:
        d = await self._call("GET", "/api/v1/credits")
        return Account(balance=_float(d.get("credits")), user=str(d.get("user") or "") or None)

    # ---- a clip ----------------------------------------------------------------------------------------------------
    @staticmethod
    def body(s: Submission) -> dict:
        params: dict = {}
        if s.seconds:
            params["duration"] = int(s.seconds)
        if s.ratio:
            params["ratio"] = s.ratio
        if s.resolution:
            params["resolution"] = s.resolution
        for k, v in (("images", s.images), ("videos", s.videos), ("audios", s.audios)):
            if v:
                params[k] = v
        out: dict = {"kind": "video", "model": s.model, "prompt": s.prompt, "params": params}
        if s.channel:
            out["channel"] = int(s.channel) if str(s.channel).isdigit() else s.channel          # the exact route we quoted, not "whatever is default now"
        return out

    async def submit(self, s: Submission) -> Submitted:
        d = await self._call("POST", "/api/v1/generate", json=self.body(s), spends=True,
                             timeout=httpx.Timeout(300.0, connect=15.0, write=600.0, read=300.0))
        rid = str(d.get("task_id") or "").strip()
        if not rid:
            raise ProviderError("unknown", "供应商没有返回任务号", _text(d.get("message")), charged=None)
        return Submitted(remote_id=rid, status=_STATUS.get(str(d.get("status") or "pending").lower(), "queued"),
                         cost=_float(d.get("cost")), balance=_float(d.get("credits")))

    async def task(self, remote_id: str) -> TaskState:
        d = await self._call("GET", "/api/v1/task", params={"id": remote_id})
        t = d.get("task") or {}
        st = _STATUS.get(str(t.get("status") or "").lower())
        if not st:
            raise ProviderError("unavailable", "看不懂供应商返回的状态", str(t.get("status"))[:60])
        return TaskState(status=st, result_url=t.get("result_url") or t.get("download_url"), cost=_float(t.get("cost")),
                         refunded=bool(t.get("refunded")), error=_text(t.get("error")) or None)

    # ---- the file --------------------------------------------------------------------------------------------------
    async def download(self, remote_id: str, url: str | None, dest: Path) -> int:
        errors: list[str] = []
        if url and url.startswith("https://"):
            try:
                # the key goes to the vendor's own host only, never to a storage/CDN host named in the answer
                own = urlparse(url).netloc.lower()==urlparse(self.base).netloc.lower()
                return await self._fetch(url, dest, auth=own)
            except ProviderError as e:
                errors.append(e.message or e.title)
        try:
            return await self._fetch(f"{self.base}/v1/videos/{remote_id}/content", dest, auth=True)
        except ProviderError as e:
            errors.append(e.message or e.title)
            raise ProviderError(e.kind, "下载成片失败", "；".join(dict.fromkeys(errors)), e.hint, http=e.http) from e

    async def _fetch(self, url: str, dest: Path, auth: bool) -> int:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")
        size = 0
        try:
            async with (self.http if auth else self.web).stream("GET", url, headers={"Accept": "*/*"}, follow_redirects=not (auth and "X-API-Key" in self.http.headers),
                                                                timeout=httpx.Timeout(120.0, connect=20.0)) as r:
                if r.status_code == 410:
                    raise ProviderError("gone", "成片已过期", "服务商已清理文件", http=410)
                if not r.is_success:
                    raise ProviderError("gone" if r.status_code == 404 else "network", "下载失败", f"HTTP {r.status_code}", http=r.status_code)
                if "text/html" in r.headers.get("content-type", "") or "application/json" in r.headers.get("content-type", ""):
                    raise ProviderError("network", "下载到的不是视频", r.headers.get("content-type", ""))
                expect = r.headers.get("content-length")
                encoded = r.headers.get("content-encoding")
                with open(tmp, "wb") as f:
                    async for chunk in r.aiter_bytes(1 << 20):
                        size += len(chunk)
                        await asyncio.to_thread(f.write, chunk)
        except httpx.HTTPError as e:
            raise ProviderError("network", "下载中断", e.__class__.__name__) from e
        if size == 0 or (expect and expect.isdigit() and not encoded and int(expect) != size):
            tmp.unlink(missing_ok=True)
            raise ProviderError("network", "下载不完整", f"{size} / {expect or '?'} 字节")
        tmp.replace(dest)
        return size


def _text_keep(x) -> str:
    """Like _text but keeps line breaks (model introductions are read by people)."""
    import html
    s = html.unescape(re.sub(r"<br\s*/?>", "\n", str(x or "")))
    return re.sub(r"<[^>]+>", "", s).strip()[:2000]
