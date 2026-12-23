"""Turn ComfyUI errors into Chinese explanations with a fix hint."""
from __future__ import annotations

import re


def explain_execution_error(ev: dict) -> dict:
    """ev = execution_error payload (or history status message)."""
    etype = str(ev.get("exception_type") or "")
    msg = str(ev.get("exception_message") or "")
    node = ev.get("node_type") or ev.get("node_id") or ""
    low = (etype + " " + msg).lower()
    kind, title, hint = "error", "生成出错", ""
    if "out of memory" in low or "outofmemory" in low or "allocation on device" in low or "cuda error: out" in low:
        kind, title = "oom_vram", "显存不足"
        hint = "关掉占显存的程序（游戏、浏览器视频、壁纸），或把清晰度降到 0.4 MP、时长缩短到 10 秒以内再试。"
    elif "paging file" in low or "页面文件" in msg or "commit" in low and "memory" in low or "winerror 1455" in low:
        kind, title = "oom_commit", "内存（提交内存）不足"
        hint = "关掉一些桌面程序释放内存；也可以在系统里把页面文件调大。"
    elif "not in list" in low or "value not in list" in low or "filenotfound" in low or "no such file" in low:
        kind, title = "missing_file", "找不到模型或输入文件"
        hint = "检查模型文件和参考素材是否还在 ComfyUI 的目录里。"
    elif "interrupted" in low or "processing interrupted" in low:
        kind, title = "interrupted", "已中断"
    elif "cudnn" in low or "cublas" in low or "cuda" in low:
        kind, title = "cuda", "显卡运行出错"
        hint = "可能是显存紧张或驱动不稳定。重启 ComfyUI 后再试；仍然出错就重启电脑。"
    text = msg.strip().splitlines()[-1] if msg.strip() else etype
    return {"kind": kind, "title": title, "hint": hint, "node": node, "message": text[:500],
            "exception_type": etype}


def explain_rejection(data) -> dict:
    """400 from POST /prompt: {error:{type,message,details}, node_errors:{id:{errors:[...], class_type}}}."""
    if not isinstance(data, dict):
        return {"kind": "rejected", "title": "ComfyUI 拒绝了这个任务", "hint": "", "message": str(data)[:500]}
    err = data.get("error") or {}
    parts = []
    for nid, ne in (data.get("node_errors") or {}).items():
        ct = ne.get("class_type", nid)
        for e in ne.get("errors", [])[:3]:
            det = e.get("details") or e.get("message") or ""
            parts.append(f"{ct}：{det}")
    message = "；".join(parts) or err.get("message") or "未知原因"
    hint = ""
    if re.search(r"not in list|value_not_in_list", message, re.I):
        hint = "下拉选项或文件名在这台 ComfyUI 里不存在（模型、LoRA 或参考素材缺失）。"
    return {"kind": "rejected", "title": "ComfyUI 拒绝了这个任务", "hint": hint, "message": message[:800]}
