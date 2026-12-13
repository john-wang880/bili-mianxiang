"""一日一面相 · 软件启动器

  双击 start_app.bat，或：python app.py [--port 8765] [--host 127.0.0.1] [--no-browser]

启动后自动打开网页工作台：输入人物 → 开始制作 → 预览 → 一键投稿。
同一个服务也是 REST API（/docs 查看），GPT 可以通过它来操控整个工作流。
"""
import argparse
import json
import os
import socket
import sys
import threading
import urllib.request
import webbrowser

from dotenv import load_dotenv

from facecast.utils import ROOT, setup_logging

ENV_FILE = ROOT / ".env"


def already_running(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1.5) as r:
            return json.loads(r.read()).get("ok") is True
    except Exception:  # noqa: BLE001
        return False


def port_busy(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def main() -> int:
    load_dotenv(ENV_FILE, override=False)
    p = argparse.ArgumentParser(description="一日一面相 · 工作台 + API")
    p.add_argument("--host", default=os.getenv("APP_HOST", "127.0.0.1"),
                   help="本机监听地址（127.0.0.1 或 localhost）")
    p.add_argument("--port", type=int, default=int(os.getenv("APP_PORT", "8765")))
    p.add_argument("--no-browser", action="store_true")
    args = p.parse_args()

    if args.host not in ("127.0.0.1", "localhost"):
        p.error("工作台使用本机地址 127.0.0.1 或 localhost")
    setup_logging()
    local_url = f"http://127.0.0.1:{args.port}/"

    if already_running(args.port):
        print(f"工作台已经在运行，直接打开：{local_url}")
        if not args.no_browser:
            webbrowser.open(local_url)
        return 0
    if port_busy(args.port):
        print(f"端口 {args.port} 被其他程序占用，换一个：python app.py --port 8766")
        return 1

    print("=" * 60)
    print("  一日一面相 · 工作台已启动（关闭这个窗口即退出）")
    print(f"  工作台：{local_url}")
    print(f"  API 文档：{local_url}docs")
    print("=" * 60)
    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(local_url)).start()

    import uvicorn

    from facecast.server import app

    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
