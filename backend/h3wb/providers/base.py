"""What the workbench needs from a video API. One vendor = one Adapter subclass in this package, registered in
``ADAPTERS`` (see service.py). Nothing outside this package knows a vendor's field names.

Money rule used everywhere: an error says whether the vendor certainly did NOT charge (``charged=False``) or
whether that cannot be known (``charged=None``, e.g. the connection died after the request was sent). Only the
first kind is ever retried automatically.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


class ProviderError(Exception):
    """kind: auth | insufficient | invalid | rate | unavailable | network | unknown | gone | no_key"""

    def __init__(self, kind: str, title: str, message: str = "", hint: str = "", charged: bool | None = False,
                 http: int | None = None, retry_after: float | None = None):
        super().__init__(f"{title}：{message}" if message else title)
        self.kind = kind
        self.title = title
        self.message = message
        self.hint = hint
        self.charged = charged
        self.http = http
        self.retry_after = retry_after

    def as_job_error(self) -> dict:
        return {"kind": self.kind, "title": self.title, "message": self.message, "hint": self.hint}


@dataclass
class Submission:
    """One clip, vendor-neutral. Media are data URIs (or public URLs) in the order the prompt refers to them."""
    model: str
    prompt: str
    channel: str | None = None
    seconds: int | None = None
    ratio: str | None = None
    resolution: str | None = None
    images: list[str] = field(default_factory=list)
    videos: list[str] = field(default_factory=list)
    audios: list[str] = field(default_factory=list)


@dataclass
class Submitted:
    remote_id: str
    status: str                       # queued | running
    cost: float | None
    balance: float | None


@dataclass
class TaskState:
    status: str                       # queued | running | success | failed
    result_url: str | None = None
    cost: float | None = None
    refunded: bool = False
    error: str | None = None


@dataclass
class Account:
    balance: float | None
    user: str | None = None


class Adapter:
    type = ""
    label = ""
    unit = "积分"                      # what prices are counted in
    default_url = ""
    key_hint = ""                      # what a key looks like, shown next to the input
    links: dict[str, str] = {}         # keys | recharge | records | docs (relative to the base URL)
    can_cancel = False                 # does the vendor let us cancel a submitted task?
    result_days: int | None = None     # how long the vendor keeps results

    async def models(self) -> list[dict]:
        """Every video model on sale, in the workbench's shape (catalog.normalize_* builds it)."""
        raise NotImplementedError

    async def account(self) -> Account:
        raise NotImplementedError

    async def submit(self, s: Submission) -> Submitted:
        raise NotImplementedError

    async def task(self, remote_id: str) -> TaskState:
        raise NotImplementedError

    async def download(self, remote_id: str, url: str | None, dest: Path) -> int:
        """Stream the finished video to ``dest`` (atomic). Returns its size."""
        raise NotImplementedError

    async def close(self) -> None:
        pass
