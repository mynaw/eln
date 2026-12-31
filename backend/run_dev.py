# -*- coding: utf-8 -*-
"""开发用启动器：python backend/run_dev.py [--db 路径] [--port 8765]"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", help="eln.db 路径（默认 data/eln.db）")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--reload", action="store_true", help="改代码自动重启")
    args = ap.parse_args()
    if args.db:
        os.environ["ELN_DB"] = args.db

    _loop = {"127.0.0.1", "localhost", "::1"}
    if args.host not in _loop:
        if os.environ.get("ELN_ALLOW_LAN") != "1":
            print("拒绝监听非本机地址：局域网模式是明文 HTTP（密码与 Cookie 不加密）。\n"
                  "只建议在可信内网使用；确认要继续请先设置环境变量 ELN_ALLOW_LAN=1。\n"
                  "跨网络访问请改为在本机启动 + HTTPS 反向代理。")
            return 2
        print("警告：正在监听局域网地址（明文 HTTP）。请仅在可信内网使用，"
              "并确保已开启账户模式（--auth / ELN_AUTH=1）。")

    import uvicorn

    # 与 web.py / shell.py / webapi.py 对齐：不信任 X-Forwarded-*。
    # 否则同机反代透传的转发头会改写 request.client.host，登录限流键与
    # 本机专用接口判定都会失真（net_guard 本身仍会拒绝带转发头的本机请求）。
    uvicorn.run("app.main:app", host=args.host, port=args.port,
                reload=args.reload, log_level="info", proxy_headers=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
