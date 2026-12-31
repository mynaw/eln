# -*- coding: utf-8 -*-
"""账户接口：状态、首次建管理员、登录、登出、改自己的密码。

规则（与 22_ELN 一致）：
* 账户模式下只有第一个账户是管理员，之后**不允许自助注册**——
  子账号一律由管理员在「设置 → 账户」里创建。
* 单用户模式（未开账户）时这些接口基本是 400，只有 /status 有用。
"""
from __future__ import annotations

import hashlib
import threading
import time
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from . import auth
from .config import auth_on, auth_from_env, ensure_db, reset_db_override, set_db_override
from .net_guard import has_forwarded_headers, is_local_request
from .service import AttemptLimiter

router = APIRouter(prefix="/api/auth")

# 登录失败退避（2026-12-19）：同一 用户名+IP 连续失败 5 次 → 锁 60 秒
_FAIL_LOCK = threading.Lock()
_FAILS: dict[str, tuple[int, float]] = {}
_FAIL_MAX = 5
_FAIL_WINDOW = 60.0
_FAIL_KEYS_MAX = 2048          # 字典上限：防止随机用户名/多 IP 把内存撑大
# 按 IP 的总登录尝试上限：随机用户名会绕过「用户名+IP」计数，但不该绕过 IP 维度。
_IP_FAIL_MAX = 30
_IP_KEYS_MAX = 4096
_IP_FAILS: dict[str, tuple[int, float]] = {}
_USER_PW_LIMIT = AttemptLimiter(max_attempts=5, window=60.0)


def _prune_fails(now: float) -> None:
    """清掉过期失败记录；仍超上限就丢最早的一批（调用方持 _FAIL_LOCK）。"""
    expired = [k for k, (_c, ts) in _FAILS.items() if now - ts >= _FAIL_WINDOW]
    for k in expired:
        _FAILS.pop(k, None)
    if len(_FAILS) > _FAIL_KEYS_MAX:
        overflow = len(_FAILS) - _FAIL_KEYS_MAX
        oldest = sorted(_FAILS.items(), key=lambda kv: kv[1][1])[:overflow]
        for k, _ in oldest:
            _FAILS.pop(k, None)


def _fail_key(name: str, host: str) -> str:
    """限流表的固定长度 key：不把超长登录名原文留在内存/字典里。"""
    raw = ((name or "").strip().lower() + "|" + (host or "")).encode(
        "utf-8", "surrogatepass")
    return hashlib.sha256(raw).hexdigest()


def _prune_ip_fails(now: float) -> None:
    """清理过期的按 IP 计数（调用方持 _FAIL_LOCK）。"""
    expired = [k for k, (_c, ts) in _IP_FAILS.items() if now - ts >= _FAIL_WINDOW]
    for k in expired:
        _IP_FAILS.pop(k, None)
    if len(_IP_FAILS) > _IP_KEYS_MAX:
        oldest = sorted(_IP_FAILS.items(), key=lambda kv: kv[1][1])[:len(_IP_FAILS) - _IP_KEYS_MAX]
        for k, _ in oldest:
            _IP_FAILS.pop(k, None)


def _loopback_host_header(request: Request) -> bool:
    """Host 头是否指向本机（用于找回接口；与中间件白名单互为补充）。"""
    host = (request.headers.get("host") or "").strip()
    try:
        name = (urlsplit("//" + host).hostname or "").lower()
    except ValueError:
        return False
    return name in ("127.0.0.1", "localhost", "::1", "testserver")


def _secure_cookie(request: Request) -> bool:
    """Cookie 的 Secure 标志。

    我们已全局关闭 uvicorn 的 proxy_headers 信任（防 XFF 伪造本机），因此
    HTTPS 反代下 request.url.scheme 仍可能是 http；这里只把 X-Forwarded-Proto
    当作「是否应给 Cookie 加 Secure」的提示——伪造它最多让 Cookie 只走 HTTPS，
    不会泄露登录态。真实直连 HTTPS 仍按 request.url.scheme。
    """
    if request.url.scheme == "https":
        return True
    proto = (request.headers.get("x-forwarded-proto") or "").split(",", 1)[0].strip().lower()
    return proto == "https"


class Credentials(BaseModel):
    name: str
    password: str


class PasswordChange(BaseModel):
    old: str
    new: str


def _ensure_user_db(uid: str) -> None:
    token = set_db_override(auth.user_db(uid))
    try:
        ensure_db()
    finally:
        reset_db_override(token)


@router.get("/status")
def status(request: Request) -> dict:
    on = auth_on()
    me = auth.session_user(request.cookies.get(auth.COOKIE)) if on else None
    out = {
        "enabled": on,
        "me": None,
        "users": [],
        "can_register": on and not auth.has_users(),
        "admin": None,
        "env_locked": auth_from_env(),      # 环境变量写死时，设置里的开关不生效
    }
    # 未登录只给登录页必需的最小信息；账户列表 / 管理员只给已登录的管理员看
    if me:
        out["me"] = me
        if auth.is_admin(me):
            out["users"] = auth.list_users()
            out["admin"] = auth.admin_record()
    return out


@router.post("/recover")
def recover(request: Request) -> dict:
    """本机找回管理员密码（仅本机回环，POST；子账号不可找回）。

    安全约束（2026-12-18 / 2026-12-19 审查修复）：
    * 禁止 GET / 非本机调用——开了局域网时外部请求拿不到明文密码；
    * 必须同时满足：回环客户端 + Host 头是本机 + 自定义头 X-ELN-Recover: 1
      （跨站页面/DNS rebinding 无法伪造自定义头，Host 白名单也挡住伪造域名）；
    * recovery 文件用「当前 Windows 用户级 DPAPI」保护，同机其他 Windows 用户
      解不开；不需要找回时可删除 data/recovery/ 下的文件。
    * 也可不走 HTTP：`python 密码找回\recover_admin.py [管理员名]` 在本机终端查看
      （说明见 密码找回/README.md）。
    """
    if has_forwarded_headers(request):
        raise HTTPException(403, "本机找回接口不接受代理转发请求")
    host = (request.client.host if request.client else "") or ""
    if host not in ("127.0.0.1", "::1", "localhost", "testclient"):
        raise HTTPException(403, "只允许在本机找回管理员密码")
    if not _loopback_host_header(request):
        raise HTTPException(403, "找回接口只接受本机 Host")
    if request.headers.get("x-eln-recover") != "1":
        raise HTTPException(403, "缺少本机找回校验头")
    try:
        found = auth.recover_admin()
    except auth.AuthError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True, "accounts": found}


@router.post("/register")
def register(p: Credentials, response: Response, request: Request) -> dict:
    if not auth_on():
        raise HTTPException(400, "当前是单用户模式，没有开启账户")
    if auth.has_users():
        raise HTTPException(403, "已经存在管理员，新账号请在「设置 → 账户」里由管理员创建")
    if not is_local_request(request):
        raise HTTPException(403, "首个管理员只能在本机创建（请在本机浏览器/桌面端初始化账户）")
    try:
        # 账号“是否已有管理员”的检查与创建必须在同一把账户锁内完成：
        # 只做上面的 has_users() 预检时，两个并发 register 都会通过。
        user = auth.create_first_admin(p.name, p.password)
    except auth.AuthConflict as exc:
        raise HTTPException(403, str(exc))
    except auth.AuthError as exc:
        raise HTTPException(400, str(exc))
    _ensure_user_db(user["id"])
    # 复用 login_ex：不再对刚创建的账户做第二次 PBKDF2 校验
    token, _me = auth.login_ex(p.name, p.password)
    if token:
        response.set_cookie(auth.COOKIE, token, httponly=True, samesite="lax",
                            secure=_secure_cookie(request),
                            max_age=auth.SESSION_DAYS * 86400)
    return {"ok": True, "me": user}


@router.post("/login")
def login(p: Credentials, response: Response, request: Request) -> dict:
    if not auth_on():
        raise HTTPException(400, "当前是单用户模式，没有开启账户")
    host = request.client.host if request.client else ""
    key = _fail_key(p.name, host)
    now = time.time()
    with _FAIL_LOCK:
        _prune_fails(now)
        _prune_ip_fails(now)
        ip_cnt, ip_ts = _IP_FAILS.get(host, (0, 0.0))
        if ip_cnt >= _IP_FAIL_MAX and now - ip_ts < _FAIL_WINDOW:
            wait = int(_FAIL_WINDOW - (now - ip_ts)) + 1
            raise HTTPException(429, f"登录尝试过于频繁，请 {wait} 秒后再试")
        _IP_FAILS[host] = (ip_cnt + 1 if now - ip_ts < _FAIL_WINDOW else 1, now)
        cnt, ts = _FAILS.get(key, (0, 0.0))
        if cnt >= _FAIL_MAX and now - ts < _FAIL_WINDOW:
            wait = int(_FAIL_WINDOW - (now - ts)) + 1
            raise HTTPException(429, f"密码错误次数过多，请 {wait} 秒后再试")
        # 校验前先原子占位：「检查→PBKDF2→失败计数」分三步时，并发请求都能
        # 通过检查再逐个失败，5 次/60 秒限流会被绕过。
        _FAILS[key] = (cnt + 1 if now - ts < _FAIL_WINDOW else 1, now)
    token, me = auth.login_ex(p.name, p.password)
    if not token or me is None:
        raise HTTPException(401, "账户或密码不对")
    with _FAIL_LOCK:
        _FAILS.pop(key, None)
        # 不清 IP 计数：成功登录不能把同一 IP 刚累积的随机用户名失败归零，
        # 否则低权限账号可交替登录绕过 IP 维度限流（2026-12-30 复审 R6）。
    _ensure_user_db(me["id"])
    response.set_cookie(auth.COOKIE, token, httponly=True, samesite="lax",
                        secure=_secure_cookie(request),
                        max_age=auth.SESSION_DAYS * 86400)
    return {"ok": True, "me": me}


@router.post("/logout")
def logout(request: Request, response: Response) -> dict:
    auth.logout(request.cookies.get(auth.COOKIE))
    response.delete_cookie(auth.COOKIE)
    return {"ok": True}


@router.post("/password")
def change_password(p: PasswordChange, request: Request) -> dict:
    """改自己的密码：要验原密码。管理员重置别人走 /api/admin/users。"""
    if not auth_on():
        raise HTTPException(400, "单用户模式没有密码")
    me = auth.session_user(request.cookies.get(auth.COOKIE))
    if not me:
        raise HTTPException(401, "未登录")
    key = f"user-pw|{me['id']}"
    wait = _USER_PW_LIMIT.guard(key)
    if wait:
        raise HTTPException(429, f"密码尝试次数过多，请 {wait} 秒后再试")
    try:
        auth.change_own_password(me["name"], p.old, p.new)
    except auth.AuthError as exc:
        raise HTTPException(400, str(exc))
    _USER_PW_LIMIT.clear(key)
    return {"ok": True}
