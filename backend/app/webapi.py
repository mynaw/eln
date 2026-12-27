# -*- coding: utf-8 -*-
"""设置里的「网页」开关：在当前进程内另起一个 HTTP 服务，供浏览器访问。

参考 22_ELN 的 helpwin「开启网页」：本机访问最安全；局域网访问需要账户模式
（有密码保护才开放 0.0.0.0）。桌面壳本身已有一个 127.0.0.1 的随机端口给
WebView2 用，这里起的是第二个端口，专门给外部浏览器 / 手机用。

    GET  /api/web/status   当前有没有在跑、地址、host
    POST /api/web/start    {lan: bool}  起服务，返回地址
    POST /api/web/stop     停服务
"""
from __future__ import annotations

import socket
import threading
import time

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .config import auth_on

router = APIRouter(prefix="/api/web")

_state: dict = {"server": None, "thread": None, "host": "", "port": 0}
_lock = threading.Lock()


def _free_port(host: str, start: int = 8765) -> int:
    """找一个真正能 bind 的端口。

    坑：Windows 上 SO_REUSEADDR 会让 bind 检测对已被监听的端口也返回成功，
    于是 8765 明明被占（PID xxx LISTENING），检测却说可用，uvicorn 真正 bind
    时失败 → server 永远起不来 → 前端 6 秒超时。这里必须用普通 bind 实测。
    """
    for port in range(start, start + 20):
        with socket.socket() as s:
            try:
                s.bind((host, port))
                return port
            except OSError:
                continue
    raise RuntimeError(f"{start}–{start + 19} 端口都被占用了")


def _lan_ip() -> str:
    """取本机在局域网里的 IPv4（走默认路由的那块网卡）。

    UDP connect 不会真的发包，只是让内核选出出口网卡，拿它的源地址。
    拿不到（无网络/异常）时退回 127.0.0.1，不抛错影响服务启动。
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 80))  # TEST-NET-1，仅用于选路由
            ip = s.getsockname()[0]
            return ip if ip and not ip.startswith("127.") else "127.0.0.1"
    except Exception:
        return "127.0.0.1"


def _url() -> str:
    host = _state["host"] or "127.0.0.1"
    if host == "0.0.0.0":
        # 局域网模式必须显示真实 IP，不能显示 127.0.0.1——
        # 手机上的 127.0.0.1 指向手机自己，照抄必然打不开。
        shown = _lan_ip()
    elif host in ("127.0.0.1", "localhost"):
        shown = "127.0.0.1"
    else:
        shown = host
    return f"http://{shown}:{_state['port']}"


LAN_HTTP_WARNING = ("局域网模式是明文 HTTP：登录密码与 Cookie 在网络上不加密，"
                    "只建议在可信内网使用；跨网络访问请用 HTTPS 反向代理，"
                    "或在路由器/防火墙层面限制来源。")


@router.get("/status")
def status() -> dict:
    srv = _state["server"]
    running = bool(srv and srv.started)
    host = _state["host"] if running else ""
    return {
        "running": running,
        "url": _url() if running else "",
        "host": host,
        "account_mode": auth_on(),
        "warning": LAN_HTTP_WARNING if running and host == "0.0.0.0" else "",
    }


class WebStart(BaseModel):
    lan: bool = False


@router.post("/start")
def start(p: WebStart, request: Request) -> dict:
    # 开了账户模式后，只有管理员能开关/启动网页服务（含局域网）
    if auth_on():
        from .admin_api import _require_admin
        _require_admin(request)
    with _lock:
        srv = _state["server"]
        if srv and srv.started:
            return {"ok": True, "url": _url(), "host": _state["host"]}

        # 局域网访问必须有账户保护，否则任何人都能读写整个库
        if p.lan and not auth_on():
            raise HTTPException(400, "开放局域网前请先到「账户」页开启账户模式并设置密码")

        import uvicorn
        from .main import app

        host = "0.0.0.0" if p.lan else "127.0.0.1"
        port = _free_port(host)
        # 显式关闭代理头信任；否则同机反代透传的 X-Forwarded-For 可把远端
        # 请求伪装成 127.0.0.1，绕过本机专用接口检查。
        config = uvicorn.Config(app, host=host, port=port, log_level="warning",
                                log_config=None, proxy_headers=False)
        server = uvicorn.Server(config)
        th = threading.Thread(target=server.run, name="webapi", daemon=True)
        th.start()

        # 等端口真正可用再返回，前端拿到地址就能直接打开
        for _ in range(120):
            if server.started:
                break
            time.sleep(0.05)
        else:
            server.should_exit = True
            raise HTTPException(500, "网页服务没能在 6 秒内启动")

        _state.update(server=server, thread=th, host=host, port=port)
        return {"ok": True, "url": _url(), "host": host,
                "warning": LAN_HTTP_WARNING if p.lan else ""}


def stop_server() -> dict:
    """内部停止入口（不带 HTTP 权限检查）；admin_api 关闭账户模式时调用。"""
    with _lock:
        srv = _state["server"]
        if srv and srv.started:
            srv.should_exit = True
            for _ in range(40):
                if not srv.started:
                    break
                time.sleep(0.05)
        _state.update(server=None, thread=None, host="", port=0)
        return {"ok": True}


@router.post("/stop")
def stop(request: Request) -> dict:
    if auth_on():
        from .admin_api import _require_admin
        _require_admin(request)
    return stop_server()
