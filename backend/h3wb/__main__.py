"""Entry point: ``python -m h3wb [--demo] [--no-browser] [--port N] [--host H]``."""
from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

DEFAULT_PORT = 8787
DEMO_PORT = 8788


def _setup_logging(paths) -> None:
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    fh = logging.handlers.RotatingFileHandler(paths.logs / "workbench.log", maxBytes=2_000_000,
                                              backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    root.addHandler(fh)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    sh.setLevel(logging.WARNING)
    root.addHandler(sh)
    for noisy in ("httpx", "httpcore", "websockets", "uvicorn.access"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def pick_port(host: str, start: int, count: int = 30) -> int:
    for port in range(start, start + count):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
                return port
            except OSError:          # in use, or reserved by Windows (WinError 10013)
                continue
    raise SystemExit(f"找不到可用端口（{start} 起连续 30 个都被占用）")


def _open_when_ready(port: int) -> None:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    url = f"http://127.0.0.1:{port}/"
    for _ in range(120):
        try:
            with opener.open(url + "api/health", timeout=2) as r:
                if r.status == 200:
                    webbrowser.open(url)
                    return
        except Exception:
            time.sleep(0.5)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="h3wb", description="H3 本地视频工作台")
    ap.add_argument("--demo", action="store_true", help="演示模式：内置假 ComfyUI，绝不碰显卡")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--host", default="")
    ap.add_argument("--data", default="")
    args = ap.parse_args(argv)

    os.environ.setdefault("PYTHONUTF8", "1")
    from .config import ROOT, Paths, Settings
    from .core.win import single_instance

    data = Path(args.data) if args.data else ROOT / ("data-demo" if args.demo else "data")
    paths = Paths(data)
    paths.ensure()
    _setup_logging(paths)

    mutex = "Local\\H3WorkbenchAPI" + ("Demo" if args.demo else "") + ("_" + str(abs(hash(str(data)))) if args.data else "")
    if not single_instance(mutex):
        port = DEMO_PORT if args.demo else DEFAULT_PORT
        try:
            port = json.loads(paths.run_file.read_text(encoding="utf-8"))["port"]
        except (OSError, ValueError, KeyError):
            pass
        if not args.no_browser:
            webbrowser.open(f"http://127.0.0.1:{port}/")
        print("工作台已经在运行，已为你打开页面。")
        return

    # demo jobs never touch the GPU, so the resource guard is off there
    settings = Settings(paths.settings, {"guard": {"enabled": False}} if args.demo else None)
    lan = bool(settings.get("lan", "enabled", default=True)) and not args.demo
    host = args.host or ("0.0.0.0" if lan else "127.0.0.1")
    port = args.port or pick_port(host, DEMO_PORT if args.demo else DEFAULT_PORT)

    from .app import create_app
    from .context import Ctx

    ctx = Ctx(paths, settings, demo=args.demo)
    ctx.port = port
    paths.run_file.write_text(json.dumps({"port": port, "pid": os.getpid(), "boot_id": ctx.boot_id,
                                          "host": host}), encoding="utf-8")
    app = create_app(ctx)

    print(f"H3 工作台已启动：http://127.0.0.1:{port}/" + ("（演示模式）" if args.demo else ""))
    if host not in ("127.0.0.1", "localhost", "::1"):
        from .core.win import lan_ipv4
        for ip in lan_ipv4()[:3]:
            print(f"  局域网：http://{ip}:{port}/")
    if not args.no_browser:
        threading.Thread(target=_open_when_ready, args=(port,), daemon=True).start()

    import uvicorn
    config = uvicorn.Config(app, host=host, port=port, log_level="warning", ws="websockets-sansio",
                            lifespan="on", access_log=False, timeout_graceful_shutdown=5)
    uvicorn.Server(config).run()


if __name__ == "__main__":
    main()
