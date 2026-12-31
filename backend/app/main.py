# -*- coding: utf-8 -*-
"""FastAPI 入口：/api/* 走接口，/ketcher/* 是结构编辑器，其余交给前端 dist。

ELN_AUTH=1 时启用账户模式：/api 下除 /api/auth/* 外都要登录，并把该请求的
数据库指向当前账户的 `data/users/<id>/eln.db`。
"""
from __future__ import annotations

import ipaddress
import os
from sqlite3 import IntegrityError as _SqliteIntegrityError
from sqlite3 import OperationalError as _SqliteError
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import barcode_api, inventory_api, search_api
from . import auth
from .admin_api import router as admin_router
from .body_limit import BodyLimitMiddleware
from .logging_setup import install_excepthooks, logger
from .net_guard import is_local_request
from .api import router
from .auth_api import router as auth_router
from .backup_api import router as backup_router
from .cas_key_api import router as cas_key_router
from .config import (
    FRONTEND_DIST,
    KETCHER_DIST,
    auth_on,
    ensure_db,
    reset_db_override,
    set_db_override,
)
from .export_api import router as export_router
from .effects_api import router as effects_router
from .print_api import page_router as print_page_router
from .print_api import router as print_router
from .features_api import router as features_router
from .routes_api import router as routes_router
from .polarity_api import router as polarity_router
from .rfpred_api import router as rf_router
from .rtemplate_api import router as rtemplate_router
from .batchpdf_api import router as batchpdf_router
from .sign_api import router as sign_router
from .write_api import router as write_router
from .webapi import router as web_router

install_excepthooks()
log = logger()

try:
    if not auth_on():
        ensure_db()                  # 单用户模式：首启没有库就先建一个空库
except Exception as exc:             # noqa: BLE001
    print(f"[eln2] 初始化数据库失败：{exc}")

app = FastAPI(title="ELN 2.0 API", version="0.3.0",
              description="22_ELN 数据的读写接口 + 导出 + 可选账户")

app.add_middleware(BodyLimitMiddleware)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    import time as _time

    started = _time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        log.exception("请求异常 %s %s", request.method, request.url.path)
        raise
    cost = (_time.perf_counter() - started) * 1000
    if cost > 2000:
        log.warning("慢请求 %.0f ms  %s %s", cost, request.method, request.url.path)
    return response


# 2026-12-18 审查修复：开发期跨源白名单不再常开，只有显式 ELN_DEV_CORS=1 才启用
# （vite dev 已用 /api 代理，一般无需 CORS）
_DEV_ORIGINS = (["http://127.0.0.1:5173", "http://localhost:5173"]
                if os.environ.get("ELN_DEV_CORS") == "1" else [])
app.add_middleware(
    CORSMiddleware,
    allow_origins=_DEV_ORIGINS,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
    allow_credentials=True,
)


def _is_local(request: Request) -> bool:
    # peer 与 Host 头都必须是回环：挡住「同机反向代理到 127.0.0.1」与
    # 「带公网 Host 的本机请求」绕过单用户仅本机限制。
    return is_local_request(request)


def _hostname_of(host_header: str) -> str:
    try:
        return (urlsplit("//" + host_header.strip()).hostname or "").lower()
    except ValueError:
        return ""


def _host_allowed(request: Request) -> bool:
    """Host 头白名单（2026-12-19 审查修复，防 DNS rebinding）。

    只接受：本机名（localhost/testserver）、任意 IP 字面量（局域网用 IP 访问）、
    以及 ELN_ALLOWED_HOSTS 里显式配置的主机名（反向代理域名）。
    """
    name = _hostname_of(request.headers.get("host", ""))
    if not name:
        return False
    if name in ("localhost", "testserver"):
        return True
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        pass
    extra = {x.strip().lower() for x in os.environ.get("ELN_ALLOWED_HOSTS", "").split(",")
             if x.strip()}
    return name in extra


@app.middleware("http")
async def host_guard(request: Request, call_next):
    """第一道门：Host 白名单 + 写请求同源检查。"""
    if not _host_allowed(request):
        return JSONResponse({"detail": "Host 不在允许列表内（默认只接受 localhost / IP）"},
                            status_code=400)
    origin = request.headers.get("origin")
    method = request.method.upper()
    if origin and method not in ("GET", "HEAD", "OPTIONS"):
        host = request.headers.get("host", "").lower()
        netloc = urlsplit(origin).netloc.lower()
        ok = netloc == host
        if not ok and os.environ.get("ELN_DEV_CORS") == "1":
            ok = origin in _DEV_ORIGINS
        if not ok:
            return JSONResponse({"detail": "跨源写请求被拒绝"}, status_code=403)
    return await call_next(request)


@app.middleware("http")
async def auth_guard(request: Request, call_next):
    path = request.url.path
    # 账户模式是运行时可切的（设置 → 账户），所以这里每次读，不能用模块常量
    if not auth_on():
        # 2026-12-18 审查修复：单用户模式（无账户）只允许本机访问；
        # 即便 LAN 服务器误开着，外部 IP 也拿不到数据。
        if not _host_allowed(request):
            return await call_next(request)   # 交给 host_guard 返回 400
        if not _is_local(request):
            return JSONResponse({"detail": "未开启账户模式，仅允许本机访问"}, status_code=403)
        return await call_next(request)

    protected = (path.startswith("/api") or path.startswith("/print/")
                 or path in ("/openapi.json", "/docs", "/redoc", "/docs/oauth2-redirect"))
    # 登录页需要在未登录状态下更新 CAS Key（仅写本机 DPAPI 密文，不含实验数据）
    if not protected or path.startswith(("/api/auth/", "/api/cas-key")):
        return await call_next(request)

    # 桌面壳 <a target="_blank"> 会交给系统浏览器打开，不共享 WebView2 的登录
    # cookie；已登录前端预先签发的短时票据可让同源 GET 在系统浏览器正常访问。
    # 票据仅限本机发起、路径与绑定数据库完全一致，5 分钟过期。
    if request.method in ("GET", "HEAD") and _is_local(request):
        ticket = request.query_params.get("ticket")
        if ticket:
            from . import view_ticket

            qs = request.url.query
            parts = [kv for kv in qs.split("&") if kv and not kv.startswith("ticket=")]
            matched_path = request.url.path + ("?" + "&".join(parts) if parts else "")
            rec = view_ticket.verify(ticket, matched_path)
            if rec:
                db_token = set_db_override(rec["db"])
                user_token = auth.set_current(rec["user"])
                try:
                    ensure_db()
                    return await call_next(request)
                finally:
                    auth.reset_current(user_token)
                    reset_db_override(db_token)

    user = auth.session_user(request.cookies.get(auth.COOKIE))
    if not user:
        return JSONResponse({"detail": "未登录"}, status_code=401)

    db_token = set_db_override(auth.user_db(user["id"]))
    user_token = auth.set_current(user)
    try:
        ensure_db()
        return await call_next(request)
    finally:
        auth.reset_current(user_token)
        reset_db_override(db_token)


@app.exception_handler(_SqliteError)
async def sqlite_error(request: Request, exc: _SqliteError):
    """把「库被锁住」翻成 503，别让前端看到一个没法解释的 500。"""
    msg = str(exc)
    if "locked" in msg or "busy" in msg:
        log.warning("数据库忙（%s）：%s %s", msg, request.method, request.url.path)
        return JSONResponse({"detail": "数据库正忙，请稍后重试"}, status_code=503)
    log.error("数据库错误：%s %s → %s", request.method, request.url.path, msg)
    return JSONResponse({"detail": f"数据库错误：{msg}"}, status_code=500)


@app.exception_handler(_SqliteIntegrityError)
async def sqlite_integrity_error(request: Request, exc: _SqliteIntegrityError):
    """外键/唯一/非空约束失败 → 400（由调用方检查遗漏时兜底，不再 500）。"""
    log.warning("数据约束失败：%s %s → %s", request.method, request.url.path, exc)
    return JSONResponse(
        {"detail": "数据引用不存在或不满足约束，请检查所属集合/关联记录"},
        status_code=400,
    )


@app.exception_handler(OverflowError)
async def numeric_overflow_error(request: Request, exc: OverflowError):
    """超大整数绑定 SQLite / 数值溢出 → 422，而不是 500。"""
    log.warning("数值溢出：%s %s → %s", request.method, request.url.path, exc)
    return JSONResponse(
        {"detail": "数值超出可处理范围，请检查记录编号或数值字段"},
        status_code=422,
    )


app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(router)
app.include_router(write_router)
app.include_router(export_router)
app.include_router(features_router)
app.include_router(routes_router)
app.include_router(polarity_router)
app.include_router(rf_router)
app.include_router(rtemplate_router)
app.include_router(batchpdf_router)
app.include_router(sign_router)
app.include_router(effects_router)
app.include_router(print_router)
app.include_router(print_page_router)
app.include_router(barcode_api.router)
app.include_router(inventory_api.router)
app.include_router(search_api.router)
app.include_router(web_router)
app.include_router(backup_router)
app.include_router(cas_key_router)

if KETCHER_DIST.is_dir():
    app.mount("/ketcher", StaticFiles(directory=KETCHER_DIST, html=True), name="ketcher")

if (FRONTEND_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    if path.startswith(("api/", "ketcher/")):
        raise HTTPException(404, "接口不存在")
    index = FRONTEND_DIST / "index.html"
    if index.is_file():
        return FileResponse(index)
    return HTMLResponse(
        "<meta charset='utf-8'><h2>前端还没构建</h2>"
        "<p>在 frontend/ 下执行 <code>npm install && npm run build</code>，"
        "或开发时用 <code>npm run dev</code> 访问 5173 端口。</p>",
        status_code=200,
    )
