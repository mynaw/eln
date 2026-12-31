# -*- coding: utf-8 -*-
"""桌面壳「在系统浏览器打开同源链接」的短时效访问票据。

pywebview 6.2 的 OPEN_EXTERNAL_LINKS_IN_BROWSER 默认为 True：
<a target="_blank"> / window.open 会把链接交给系统 Edge，而系统 Edge 并
没有 WebView2 profile 里的 HttpOnly 登录 cookie（eln_sid）→
/api/attachment/10 在外部浏览器里直接返回 401「未登录」。

已登录的前端先调 POST /api/view-tickets 为具体站内 GET 路径签发短时票据，
链接带上 ?ticket=... 后即可在系统浏览器正常打开。票据绑定「路径 + 当前账户
数据库 + 用户」，默认 5 分钟过期，不能用于其他路径或其他账户的数据。
"""
from __future__ import annotations

import secrets
import threading
import time

TTL = 300
_MAX = 500
_LOCK = threading.Lock()
_TICKETS: dict[str, dict] = {}

# 只允许这些只读/展示类前缀，避免给写接口或鉴权接口签票
ALLOW_PREFIXES = ("/api/attachment/", "/api/print/", "/print/", "/api/export/")


def allowed_path(path: str) -> bool:
    """校验待签票路径：必须是站内只读路径，禁止协议相对/目录穿越。"""
    if not path or not path.startswith("/") or path.startswith("//"):
        return False
    if ".." in path or "\\" in path or any(ord(c) < 32 for c in path):
        return False
    return path.startswith(ALLOW_PREFIXES)


def _prune(now: float) -> None:
    for key in [k for k, v in _TICKETS.items() if v["exp"] <= now]:
        _TICKETS.pop(key, None)


def issue(path: str, db: str, user: dict | None) -> tuple[str, int]:
    """签发票据，返回 (token, 有效期秒)。"""
    now = time.time()
    with _LOCK:
        _prune(now)
        token = secrets.token_urlsafe(24)
        _TICKETS[token] = {
            "path": path,
            "db": db,
            "user": dict(user) if user else None,
            "exp": now + TTL,
        }
        while len(_TICKETS) > _MAX:
            _TICKETS.pop(next(iter(_TICKETS)), None)
    return token, TTL


def verify(token: str, path: str) -> dict | None:
    """校验票据与当前请求路径完全一致，未过期则返回绑定信息。"""
    if not token:
        return None
    now = time.time()
    with _LOCK:
        rec = _TICKETS.get(token)
        if not rec:
            return None
        if rec["exp"] <= now:
            _TICKETS.pop(token, None)
            return None
        if rec["path"] != path:
            return None
        return dict(rec)


def with_ticket(path: str, token: str) -> str:
    sep = "&" if "?" in path else "?"
    return f"{path}{sep}ticket={token}"
