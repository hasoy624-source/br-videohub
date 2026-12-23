"""Provider presets. A provider only supplies defaults and hints: every cloud backend is reached the same
way (SSH key + tunnel to a ComfyUI listening on 127.0.0.1 inside the machine). Adding a provider = adding
an entry here."""
from __future__ import annotations

PROVIDERS: dict[str, dict] = {
    "bitahub": {
        "label": "BitaHub 彼塔云",
        "console": "https://www.bitahub.com/",
        "user": "root",
        "root": "/mnt/h3",
        "price": 1.68,                     # RTX40系 24GB, ¥/hour, public list price 2026-11
        "speed": 2.0,                      # first guess vs. this PC until real runs are measured
        "port_changes": True,              # the SSH port is assigned when the dev machine starts
        "system_disk_ok": False,           # the 30 GB system disk is wiped at shutdown: setup refuses it
        "hints": {
            "command": "开发机「运行中」后，在 任务详情 → 运行概览 → 环境配置 → SSH 连接 里复制「连接命令」",
            "key": "在 BitaHub 的「密钥配置」页下载这台开发机所用密钥对的私钥文件",
            "storage": "创建开发环境时把「文件存储」挂到下面的云端目录；没挂存储的话，关机后装的东西都会清空",
            "shutdown": "用完记得在 BitaHub 控制台点「关机」，或创建时设好「运行时长」",
        },
    },
    "ssh": {
        "label": "其他（SSH）",
        "console": "",
        "user": "root",
        "root": "/root/h3",
        "price": 0.0,
        "speed": 1.5,
        "port_changes": False,
        "system_disk_ok": True,            # plain servers usually keep their disk; setup only warns
        "hints": {
            "command": "粘贴供应商给的 SSH 连接命令，例如 ssh -p 端口 root@地址",
            "key": "选择能登录这台机器的私钥文件",
            "storage": "云端目录要放在关机后还会保留的磁盘上",
            "shutdown": "用完记得去供应商后台关机",
        },
    },
}


def preset(provider: str) -> dict:
    return PROVIDERS.get(provider) or PROVIDERS["ssh"]
