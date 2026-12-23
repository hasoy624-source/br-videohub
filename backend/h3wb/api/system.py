"""System monitoring, alerts and health checks."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from fastapi import APIRouter, Request

from ..core.proc import tool_path
from .deps import ctx_of

router = APIRouter(prefix="/api")
GB = 1024 ** 3


@router.get("/sys/history")
def sys_history(request: Request, minutes: int = 5):
    ctx = ctx_of(request)
    if not ctx.sampler:
        return {"samples": []}
    minutes = max(1, min(60, minutes))
    return {"samples": ctx.sampler.history_since(minutes)}


@router.get("/sys/gpu-processes")
def gpu_processes(request: Request):
    ctx = ctx_of(request)
    return {"items": ctx.sampler.gpu_processes() if ctx.sampler else []}


@router.get("/sys/disks")
def disks(request: Request):
    out = []
    for d in ("C:", "D:", "E:", "F:"):
        try:
            u = shutil.disk_usage(d + "\\")
            out.append({"drive": d, "free": u.free, "total": u.total})
        except OSError:
            continue
    return {"items": out}


@router.get("/alerts")
def alerts(request: Request, limit: int = 50):
    ctx = ctx_of(request)
    return {"items": ctx.alerts.recent(limit) if getattr(ctx, "alerts", None) else []}


@router.post("/alerts/ack")
def alerts_ack(request: Request):
    ctx = ctx_of(request)
    ctx.db.x("UPDATE alerts SET acked=1 WHERE acked=0")
    return {"ok": True}


def _check(key: str, label: str, ok: bool | None, detail: str = "", fix: str = "") -> dict:
    return {"key": key, "label": label, "status": "ok" if ok else ("unknown" if ok is None else "bad"),
            "detail": detail, "fix": fix}


@router.get("/health/checks")
async def health_checks(request: Request):
    ctx = ctx_of(request)
    checks = []
    c = ctx.comfy
    online = bool(c and c.online)
    checks.append(_check("comfy_online", "ComfyUI 已连接", online,
                         c.url if c else "", "" if online else "在监控页点「启动 ComfyUI」，或运行 start-comfyui-h3.bat"))
    if c and online and not ctx.demo:
        info = c.proc_info or {}
        checks.append(_check("comfy_install", "运行的是秋叶整合包", info.get("install_ok"),
                             str(info.get("install") or "未知"),
                             "请勿同时启动多个 ComfyUI 实例（同一端口、同一张显卡）" if info.get("install_ok") is False else ""))
        miss = c.missing_flags()
        checks.append(_check("comfy_flags", "H3 启动参数齐全", not miss,
                             "缺少 " + " ".join(miss) if miss else "--disable-pinned-memory 等参数都在",
                             "用工作台的「重启 ComfyUI」或 start-comfyui-h3.bat 启动（绘世启动器用的是默认参数）" if miss else ""))
    oi = getattr(ctx, "objinfo", None)
    if oi and oi.data:
        s = oi.summary()
        need_unets = ["minimax_h3_ref2va_pruned_int8_convrot", "minimax_h3_fl2va_pruned_int8_convrot"]
        for u in need_unets:
            hit = any(x.startswith(u) for x in s["unets"])
            checks.append(_check(f"model_{u}", f"模型 {u}", hit, "已找到" if hit else "ComfyUI 里没有这个文件"))
        lora_r = any("ref2v_turbo_4step" in x for x in s["loras"])
        lora_f = any("fl2v_turbo_8step" in x for x in s["loras"])
        checks.append(_check("lora_ref2v", "Turbo LoRA（参考生 4 步）", lora_r, "已找到" if lora_r else "没有，Turbo 开关会隐藏"))
        checks.append(_check("lora_fl2v", "Turbo LoRA（文生/图生 8 步）", lora_f, "已找到" if lora_f else "没有，Turbo 开关会隐藏"))
        int8 = "comfy kitchen attention" in s["attention"]
        checks.append(_check("int8", "INT8 注意力可用", int8, "comfy kitchen attention" if int8 else "当前 ComfyUI 不支持，INT8 会自动关闭"))
    for tool in ("ffmpeg", "ffprobe"):
        p = tool_path(tool)
        ok = bool(shutil.which(p) or Path(p).exists())
        checks.append(_check(tool, tool, ok, p if ok else "没找到", "" if ok else "winget install Gyan.FFmpeg"))
    nv = ctx.sampler.nvml if ctx.sampler else None
    checks.append(_check("nvml", "显卡监控（NVML）", bool(nv and nv.ok), nv.name if nv and nv.ok else (nv.error if nv else "")))
    try:
        u = shutil.disk_usage(str(ctx.paths.data))
        checks.append(_check("disk_data", "数据盘剩余空间", u.free > 20 * GB, f"{u.free / GB:.0f} GB 可用"))
    except OSError:
        pass
    out_root = Path(ctx.settings.get("library", "roots", default=[""])[0] or ".")
    if not ctx.demo:
        checks.append(_check("output_root", "ComfyUI 输出目录", out_root.exists(), str(out_root)))
    if ctx.settings.get("lan", "enabled") and not ctx.demo:
        checks.append(_check("lan_code", "局域网访问码已设置", ctx.security.code_set(),
                             "" if ctx.security.code_set() else "手机访问前需要先设置", "设置 → 局域网"))
    return {"items": checks}
