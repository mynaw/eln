# -*- coding: utf-8 -*-
"""网页模式：起本地服务并用系统默认浏览器打开。

    python backend/web.py                  # 127.0.0.1:8765，自动开浏览器
    python backend/web.py --port 9000      # 指定端口（被占用会自动顺延）
    python backend/web.py --no-browser     # 只起服务，自己贴地址到浏览器
    python backend/web.py --auth           # 账户模式（多用户各自一个库）
    python backend/web.py --host 0.0.0.0   # 允许局域网访问（无鉴权时慎用）

和桌面模式的区别只有一点：界面跑在你自己的浏览器里，有地址栏，可以多开标签页。
"""
from __future__ import annotations

import argparse
import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def port_free(host: str, port: int) -> bool:
    with socket.socket() as s:
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def wait_and_open(url: str, timeout: float = 30.0) -> None:
    """等端口真的通了再开浏览器，否则会看到「无法访问此网站」。"""
    host, port = "127.0.0.1", int(url.rsplit(":", 1)[1])
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket() as s:
            s.settimeout(0.5)
            if s.connect_ex((host, port)) == 0:
                webbrowser.open(url)
                return
        time.sleep(0.25)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--db", help="eln.db 路径（默认 data/eln.db）")
    ap.add_argument("--auth", action="store_true", help="账户模式（登录 + 每账户独立库）")
    ap.add_argument("--reload", action="store_true", help="改代码自动重启（开发用）")
    ap.add_argument("--no-browser", action="store_true", help="不自动开浏览器")
    args = ap.parse_args()

    if args.db:
        os.environ["ELN_DB"] = args.db
    if args.auth:
        os.environ["ELN_AUTH"] = "1"

    _loop = {"127.0.0.1", "localhost", "::1"}
    if args.host not in _loop:
        if os.environ.get("ELN_ALLOW_LAN") != "1":
            print("拒绝监听非本机地址：局域网模式是明文 HTTP（密码与 Cookie 不加密）。\n"
                  "只建议在可信内网使用；确认要继续请先设置环境变量 ELN_ALLOW_LAN=1。\n"
                  "跨网络访问请改为在本机启动 + HTTPS 反向代理。")
            return 2
        print("警告：正在监听局域网地址（明文 HTTP）。请仅在可信内网使用，"
              "并确保已开启账户模式（--auth / ELN_AUTH=1）。")

    # 万一被 pythonw 启动：sys.stdout 是 None，uvicorn 的日志配置会直接崩
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = sys.stdout

    if not (HERE.parent / "frontend" / "dist" / "index.html").is_file():
        print("前端还没构建：先跑 start.bat，或 cd frontend && npm install && npm run build")
        return 1

    port = args.port
    if not port_free(args.host, port):
        for p in range(port + 1, port + 20):
            if port_free(args.host, p):
                print(f"端口 {port} 被占用，改用 {p}")
                port = p
                break
        else:
            print(f"端口 {port}–{port + 19} 都被占用，用 --port 指定一个空闲端口")
            return 1

    url = f"http://127.0.0.1:{port}"
    if not args.no_browser:
        threading.Thread(target=wait_and_open, args=(url,), daemon=True).start()

    print("=" * 56)
    print(f"ELN 2.0 网页模式：{url}")
    if args.host not in ("127.0.0.1", "localhost"):
        print(f"局域网：http://<本机IP>:{port}   （无鉴权时不要开给不可信网络）")
    if os.environ.get("ELN_AUTH") == "1":
        print("账户模式已开启：首次进入先注册一个账户")
    print("按 Ctrl+C 停止服务")
    print("=" * 56, flush=True)

    import uvicorn

    # 不信任 X-Forwarded-*：本机专用接口（注册/找回/单用户模式）靠 peer+Host 判定，
    # 默认 proxy_headers 会把同机反代转发来的远端请求伪装成回环 peer。
    uvicorn.run("app.main:app", host=args.host, port=port,
                reload=args.reload, log_level="info", proxy_headers=False)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\n已停止")
        raise SystemExit(0)
