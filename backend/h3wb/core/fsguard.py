"""Write boundaries. Every file write or deletion in the workbench goes through here.

Allowed by default:
- the workbench data folder (database, cache, assets, exports)
- ComfyUI's input\\workbench and output\\workbench folders
- export targets the user picked (new files only)
Recycle-Bin moves are limited to ``trash_roots`` (default: ComfyUI output). Everything else,
including configured read-only roots, is read-only.
"""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Callable, TypeVar

T = TypeVar("T")


class BoundaryError(PermissionError):
    pass


def norm(p: str | os.PathLike) -> str:
    return os.path.normcase(os.path.realpath(os.path.abspath(str(p))))


def is_within(path: str | os.PathLike, root: str | os.PathLike) -> bool:
    p, r = norm(path), norm(root)
    return p == r or p.startswith(r.rstrip("\\/") + os.sep)


def retry(fn: Callable[[], T], attempts: int = 40, delay: float = 0.05) -> T:
    """Retry on Windows sharing violations (antivirus, indexer, a player holding the file)."""
    for i in range(attempts):
        try:
            return fn()
        except PermissionError:
            if i == attempts - 1:
                raise
            time.sleep(delay)
    raise RuntimeError("unreachable")


class FsGuard:
    def __init__(self, write_roots: list[Path], trash_roots: list[Path], readonly_roots: list[Path]):
        self.write_roots = [Path(p) for p in write_roots]
        self.trash_roots = [Path(p) for p in trash_roots]
        self.readonly_roots = [Path(p) for p in readonly_roots]
        self.extra_targets: list[Path] = []      # user-picked export folders (new files only)

    def _blocked(self, path: Path) -> bool:
        return any(is_within(path, r) for r in self.readonly_roots)

    def check_write(self, path: str | os.PathLike, new_only: bool = False) -> Path:
        p = Path(os.path.abspath(str(path)))
        if self._blocked(p):
            raise BoundaryError(f"不允许写入受保护的位置：{p}")
        if any(is_within(p, r) for r in self.write_roots):
            return p
        if any(is_within(p, r) for r in self.extra_targets):
            if p.exists():
                raise BoundaryError(f"目标文件已存在，不会覆盖：{p}")
            return p
        raise BoundaryError(f"不允许写入工作台以外的位置：{p}")

    def allow_export_target(self, folder: str | os.PathLike) -> Path:
        f = Path(os.path.abspath(str(folder)))
        if self._blocked(f) and not any(is_within(f, r) for r in self.write_roots):
            # The library is read-only, but an explicitly picked export folder there may receive NEW files
            pass
        self.extra_targets.append(f)
        return f

    def check_trash(self, path: str | os.PathLike) -> Path:
        p = Path(os.path.abspath(str(path)))
        if any(is_within(p, r) for r in self.trash_roots) or any(is_within(p, r) for r in self.write_roots):
            if self._blocked(p) and not any(is_within(p, r) for r in self.trash_roots):
                raise BoundaryError(f"这个位置的文件只读，不能删除：{p}")
            return p
        raise BoundaryError(f"这个位置的文件只读，不能从工作台删除：{p}")

    # ---- atomic writes ------------------------------------------------------------------------------
    def write_bytes(self, path: str | os.PathLike, data: bytes) -> Path:
        p = self.check_write(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
        tmp.write_bytes(data)
        retry(lambda: os.replace(tmp, p))
        return p

    def write_text(self, path: str | os.PathLike, text: str) -> Path:
        return self.write_bytes(path, text.encode("utf-8"))

    def remove(self, path: str | os.PathLike) -> None:
        p = self.check_write(path)
        if p.exists():
            retry(lambda: os.remove(p))
